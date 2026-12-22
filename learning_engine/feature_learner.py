"""
feature_learner.py - Meta-modelo ML multivariable (Regresión Logística L2 regularizada)
que reentrena pesos por deporte/mercado en ventana walk-forward cronológica y solo se activa
cuando supera al modelo crudo y al Platt 1D en Brier OOS.
"""
import os
import sys
import json
import glob
import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from scipy.optimize import minimize

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
os.makedirs(DATA_DIR, exist_ok=True)

FEATURE_MODELS_FILE = os.path.join(DATA_DIR, "learned_feature_models.json")
LEDGER_FILE = os.path.join(DATA_DIR, "predictions_ledger.jsonl")
GRADES_FILE = os.path.join(DATA_DIR, "grades_ledger.jsonl")
REPORT_FILE = os.path.join(DATA_DIR, "learning_report.json")

SPORT_FEATURES: Dict[str, List[str]] = {
    "soccer": ["rest_diff", "lam_diff_abs", "lam_tot_c", "mkt_edge"],
    "nba": ["spread_abs", "ou_dev", "any_b2b", "out_ppg_norm"],
    "nfl": ["spread_abs", "ou_dev", "is_dome", "high_wind"],
}

_FM_CACHE: Dict[str, Any] = {"mtime": None, "data": None}


def _logit(p: float) -> float:
    p = min(0.995, max(0.005, float(p)))
    return math.log(p / (1.0 - p))


def _sigmoid(z: float) -> float:
    z = min(30.0, max(-30.0, float(z)))
    return 1.0 / (1.0 + math.exp(-z))


def load_feature_models() -> Dict[str, Any]:
    if not os.path.exists(FEATURE_MODELS_FILE):
        return {"updated_at_utc": None, "markets": {}}
    try:
        mt = os.path.getmtime(FEATURE_MODELS_FILE)
        if _FM_CACHE["data"] is not None and _FM_CACHE["mtime"] == mt:
            return _FM_CACHE["data"]
        with open(FEATURE_MODELS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        _FM_CACHE["mtime"] = mt
        _FM_CACHE["data"] = data
        return data
    except Exception:
        return {"updated_at_utc": None, "markets": {}}


def apply_feature_model(
    sport: str,
    market_key: str,
    raw_prob: float,
    features: Optional[Dict[str, float]] = None,
) -> Optional[float]:
    """
    Aplica el meta-modelo ML multivariable SOLO si está activo (`active == True`).
    Devuelve None si está inactivo para hacer fallback transparente al calibrador 1D.
    """
    if os.environ.get("_ALFRA_SKIP_CAL") == "1":
        return None
    sp = str(sport).lower().strip()
    key = f"{sp}:{str(market_key).strip()}"
    fm = load_feature_models()
    m = (fm.get("markets") or {}).get(key)
    if not m or not m.get("active"):
        return None

    is_pct = float(raw_prob) > 1.0
    p = float(raw_prob) / 100.0 if is_pct else float(raw_prob)
    p = min(0.96, max(0.03, p))

    a = float(m.get("a", 1.0))
    b = float(m.get("b", 0.0))
    weights = m.get("weights") or {}
    feats = features or {}

    z = a * _logit(p) + b
    for fn, w in weights.items():
        v = float(feats.get(fn, 0.0) or 0.0)
        v = max(-3.0, min(3.0, v))
        z += float(w) * v

    p_ml = min(0.96, max(0.03, _sigmoid(z)))
    return round(p_ml * 100.0, 1) if is_pct else p_ml


def fit_multivariate_logistic(
    logits: np.ndarray,
    feat_mat: np.ndarray,
    ys: np.ndarray,
    l2_a: float = 12.0,
    l2_w: float = 25.0,
) -> Tuple[float, float, np.ndarray]:
    """Ajusta z = a*logit(p) + b + X@w minimizando log-loss + L2 fuerte."""
    n, k = feat_mat.shape
    if n < 25 or len(np.unique(ys)) < 2:
        return 1.0, 0.0, np.zeros(k, dtype=float)

    x0 = np.zeros(2 + k, dtype=float)
    x0[0] = 1.0
    bounds = [(0.35, 1.80), (-1.20, 1.20)] + [(-1.0, 1.0)] * k

    def obj(params):
        a = params[0]
        b = params[1]
        w = params[2:]
        z = np.clip(a * logits + b + feat_mat @ w, -20.0, 20.0)
        pc = np.clip(1.0 / (1.0 + np.exp(-z)), 1e-6, 1.0 - 1e-6)
        nll = -np.mean(ys * np.log(pc) + (1.0 - ys) * np.log(1.0 - pc))
        reg = (l2_a / n) * ((a - 1.0) ** 2) + (8.0 / n) * (b ** 2) + (l2_w / n) * float(np.sum(w ** 2))
        return float(nll + reg)

    res = minimize(obj, x0=x0, method="L-BFGS-B", bounds=bounds)
    if not res.success:
        return 1.0, 0.0, np.zeros(k, dtype=float)
    return round(float(res.x[0]), 4), round(float(res.x[1]), 4), np.round(res.x[2:], 4)


def _walkforward_ml_eval(sport: str, rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    from .calibrator import fit_platt_regularized

    feat_names = SPORT_FEATURES.get(sport, [])
    if not rows or not feat_names:
        return {"n": len(rows), "n_oos": 0, "active": False}

    rows_sorted = sorted(rows, key=lambda r: str(r["date"]))
    by_date: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows_sorted:
        by_date.setdefault(str(r["date"]), []).append(r)

    hist_p: List[float] = []
    hist_f: List[List[float]] = []
    hist_y: List[float] = []

    oos_raw, oos_platt, oos_ml, oos_y = [], [], [], []

    for dt in sorted(by_date.keys()):
        day_rows = by_date[dt]
        if len(hist_y) >= 40:
            hp_arr = np.clip(np.array(hist_p, dtype=float), 0.01, 0.99)
            h_logits = np.log(hp_arr / (1.0 - hp_arr))
            hf_mat = np.array(hist_f, dtype=float)
            hy_arr = np.array(hist_y, dtype=float)

            a_p, b_p = fit_platt_regularized(hp_arr, hy_arr)
            a_m, b_m, w_m = fit_multivariate_logistic(h_logits, hf_mat, hy_arr)

            for r in day_rows:
                pr = min(0.96, max(0.03, float(r["raw_prob"])))
                lg = _logit(pr)
                fv = np.array([max(-3.0, min(3.0, float((r.get("features") or {}).get(fn, 0.0)))) for fn in feat_names], dtype=float)
                pp = min(0.96, max(0.03, _sigmoid(a_p * lg + b_p)))
                pm = min(0.96, max(0.03, _sigmoid(a_m * lg + b_m + float(fv @ w_m))))
                oos_raw.append(pr)
                oos_platt.append(pp)
                oos_ml.append(pm)
                oos_y.append(float(r["y"]))

        for r in day_rows:
            hist_p.append(min(0.96, max(0.03, float(r["raw_prob"]))))
            hist_f.append([max(-3.0, min(3.0, float((r.get("features") or {}).get(fn, 0.0)))) for fn in feat_names])
            hist_y.append(float(r["y"]))

    if len(oos_y) < 40:
        return {"n": len(rows_sorted), "n_oos": len(oos_y), "active": False}

    arr_raw = np.array(oos_raw, dtype=float)
    arr_platt = np.array(oos_platt, dtype=float)
    arr_ml = np.array(oos_ml, dtype=float)
    arr_y = np.array(oos_y, dtype=float)

    b_raw = round(float(np.mean((arr_raw - arr_y) ** 2)), 4)
    b_platt = round(float(np.mean((arr_platt - arr_y) ** 2)), 4)
    b_ml = round(float(np.mean((arr_ml - arr_y) ** 2)), 4)

    active = bool(b_ml < min(b_raw, b_platt) - 0.0005)
    if active:
        all_p = np.clip(np.array([float(r["raw_prob"]) for r in rows_sorted], dtype=float), 0.01, 0.99)
        all_lg = np.log(all_p / (1.0 - all_p))
        all_f = np.array([[max(-3.0, min(3.0, float((r.get("features") or {}).get(fn, 0.0)))) for fn in feat_names] for r in rows_sorted], dtype=float)
        all_y = np.array([float(r["y"]) for r in rows_sorted], dtype=float)
        a_f, b_f, w_f = fit_multivariate_logistic(all_lg, all_f, all_y)
        weights_dict = {fn: round(float(wv), 4) for fn, wv in zip(feat_names, w_f)}
    else:
        a_f, b_f = 1.0, 0.0
        weights_dict = {fn: 0.0 for fn in feat_names}

    return {
        "n": len(rows_sorted),
        "n_oos": len(oos_y),
        "brier_raw": b_raw,
        "brier_platt": b_platt,
        "brier_ml": b_ml,
        "a": a_f,
        "b": b_f,
        "weights": weights_dict,
        "active": active,
    }


def _collect_soccer_ml_rows() -> Dict[str, List[Dict[str, Any]]]:
    sa_dir = os.path.join(ROOT_DIR, "sports_analyzer")
    if sa_dir not in sys.path:
        sys.path.insert(0, sa_dir)
    import soccer_quant_model as sqm

    out: Dict[str, List[Dict[str, Any]]] = {}
    for cid in sqm.CSV_MAP.values():
        df = sqm.load_league(cid)
        if df.empty or len(df) < 60:
            continue
        sub = df[(df["season"] == "2627") & (df["date"] >= "2026-10-01")].dropna(subset=["hg", "ag"])
        for dt_val, grp in sub.groupby("date"):
            dt_str = dt_val.strftime("%Y%m%d")
            for _, r in grp.iterrows():
                h, a = r["home"], r["away"]
                p = sqm.predict_csv_tier(cid, h, a, as_of=dt_val, odds=None)
                if not p.get("available"):
                    continue
                rd = p.get("rest_days") or {}
                rh = rd.get("home")
                ra = rd.get("away")
                rest_diff = max(-4.0, min(4.0, float(rh - ra))) / 4.0 if (rh is not None and ra is not None) else 0.0
                lh, la = float(p["lam_home"]), float(p["lam_away"])
                lam_diff_abs = abs(lh - la) / 2.0
                lam_tot_c = (lh + la - 2.65) / 1.0

                oh = float(r["odds_h"]) if not np.isnan(r.get("odds_h", np.nan)) else None
                od = float(r["odds_d"]) if not np.isnan(r.get("odds_d", np.nan)) else None
                oa = float(r["odds_a"]) if not np.isnan(r.get("odds_a", np.nan)) else None
                oo25 = float(r["odds_o25"]) if not np.isnan(r.get("odds_o25", np.nan)) else None
                ou25 = float(r["odds_u25"]) if not np.isnan(r.get("odds_u25", np.nan)) else None

                M = sqm.score_matrix(lh, la, p["rho"])
                I, J = np.indices(M.shape)
                tot_g = I + J
                pH = float(M[I > J].sum())
                pD = float(M[I == J].sum())
                pA = float(M[I < J].sum())
                pO25 = float(M[tot_g > 2.5].sum())
                pU25 = float(M[tot_g < 2.5].sum())
                hg, ag = int(r["hg"]), int(r["ag"])

                # Mercado implícito libre de vig para features cuando existe
                mkt_p_hda = None
                if oh and od and oa and min(oh, od, oa) > 1.01:
                    s_inv = (1.0 / oh) + (1.0 / od) + (1.0 / oa)
                    mkt_p_hda = {"home_win": (1.0 / oh) / s_inv, "draw": (1.0 / od) / s_inv, "away_win": (1.0 / oa) / s_inv}
                mkt_p_ou = None
                if oo25 and ou25 and min(oo25, ou25) > 1.01:
                    s_ou = (1.0 / oo25) + (1.0 / ou25)
                    mkt_p_ou = {"over_25": (1.0 / oo25) / s_ou, "under_25": (1.0 / ou25) / s_ou}

                items = [
                    ("home_win", pH, 1 if hg > ag else 0, mkt_p_hda["home_win"] if mkt_p_hda else None),
                    ("draw", pD, 1 if hg == ag else 0, mkt_p_hda["draw"] if mkt_p_hda else None),
                    ("away_win", pA, 1 if hg < ag else 0, mkt_p_hda["away_win"] if mkt_p_hda else None),
                    ("dc_1x", pH + pD, 1 if hg >= ag else 0, (mkt_p_hda["home_win"] + mkt_p_hda["draw"]) if mkt_p_hda else None),
                    ("dc_x2", pA + pD, 1 if ag >= hg else 0, (mkt_p_hda["away_win"] + mkt_p_hda["draw"]) if mkt_p_hda else None),
                    ("over_15", float(M[tot_g > 1.5].sum()), 1 if (hg + ag) >= 2 else 0, None),
                    ("over_25", pO25, 1 if (hg + ag) >= 3 else 0, mkt_p_ou["over_25"] if mkt_p_ou else None),
                    ("under_25", pU25, 1 if (hg + ag) <= 2 else 0, mkt_p_ou["under_25"] if mkt_p_ou else None),
                    ("under_35", float(M[tot_g < 3.5].sum()), 1 if (hg + ag) <= 3 else 0, None),
                    ("btts_yes", float(M[(I > 0) & (J > 0)].sum()), 1 if (hg > 0 and ag > 0) else 0, None),
                    ("btts_no", 1.0 - float(M[(I > 0) & (J > 0)].sum()), 1 if (hg == 0 or ag == 0) else 0, None),
                ]
                cnts = p.get("counts") or {}
                if "corners" in cnts and not np.isnan(r.get("hc", np.nan)) and not np.isnan(r.get("ac", np.nan)):
                    dc = sqm.count_dist(cnts["corners"]["home"] + cnts["corners"]["away"], cnts["corners"]["disp"])
                    items.append(("corners_over85", sqm._over(dc, 8.5), 1 if float(r["hc"] + r["ac"]) > 8.5 else 0, None))
                if "cards" in cnts and not np.isnan(r.get("hcards", np.nan)) and not np.isnan(r.get("acards", np.nan)):
                    dk = sqm.count_dist(cnts["cards"]["home"] + cnts["cards"]["away"], cnts["cards"]["disp"])
                    items.append(("cards_over35", sqm._over(dk, 3.5), 1 if float(r["hcards"] + r["acards"]) > 3.5 else 0, None))

                for mk, pr, yv, mp in items:
                    mkt_edge = (_logit(mp) - _logit(pr)) if mp is not None else 0.0
                    feats = {"rest_diff": rest_diff, "lam_diff_abs": lam_diff_abs, "lam_tot_c": lam_tot_c, "mkt_edge": mkt_edge}
                    out.setdefault(f"soccer:{mk}", []).append({"date": dt_str, "raw_prob": pr, "y": yv, "features": feats})
    return out


def _collect_nba_nfl_ml_rows(sport: str) -> Dict[str, List[Dict[str, Any]]]:
    is_nba = (sport == "nba")
    sub_dir = os.path.join(ROOT_DIR, "nba_analyzer" if is_nba else "nfl_analyzer")
    if sub_dir not in sys.path:
        sys.path.insert(0, sub_dir)

    if is_nba:
        from nba_math_models_engine import compute_full_nba_game_data_engineering as _eng_fn, _extract_home_spread
        files = sorted(glob.glob(os.path.join(sub_dir, "data", "bball_schedule_2026*.json")))
    else:
        from nfl_math_models_engine import compute_full_nfl_game_data_engineering as _eng_fn, _extract_home_spread
        files = sorted(glob.glob(os.path.join(sub_dir, "data", "football_schedule_2026*.json")))

    out: Dict[str, List[Dict[str, Any]]] = {}
    for fp in files:
        dt_str = os.path.basename(fp).split("_")[-1].split(".")[0]
        try:
            games = json.load(open(fp, "r", encoding="utf-8"))
        except Exception:
            continue
        for g in games:
            if g.get("status") != "FINALIZADO":
                continue
            _g_clean = dict(g)
            _g_clean["stars"] = [s for s in (g.get("stars") or []) if s.get("gp") and not str(s.get("role", "")).startswith(("Rotación ", "QB ", "RB ", "WR/TE "))]
            eng = _eng_fn(_g_clean)
            home, away = g.get("home", ""), g.get("away", "")
            lg = g.get("league", "NBA" if is_nba else "NFL")
            ou = float(g.get("over_under", 226.5 if lg == "NBA" else (145.5 if lg == "NCAAB" else (46.5 if lg == "NFL" else 54.5))))
            sp = _extract_home_spread(g.get("spread_str", ""), home, away)

            if is_nba:
                base_ou = 226.5 if lg == "NBA" else 145.5
                feats = {
                    "spread_abs": abs(sp) / 12.0,
                    "ou_dev": (ou - base_ou) / 15.0,
                    "any_b2b": 1.0 if (g.get("home_b2b") or g.get("away_b2b")) else 0.0,
                    "out_ppg_norm": (float(g.get("home_out_ppg", 0.0)) + float(g.get("away_out_ppg", 0.0))) / 30.0,
                }
            else:
                base_ou = 46.5 if lg == "NFL" else 54.5
                w = g.get("weather") or {}
                feats = {
                    "spread_abs": abs(sp) / 10.0,
                    "ou_dev": (ou - base_ou) / 8.0,
                    "is_dome": 1.0 if g.get("is_dome") else 0.0,
                    "high_wind": 1.0 if float(w.get("wind_kph", 0.0) or 0.0) >= 24.0 else 0.0,
                }

            hs, as_ = float(g.get("home_score", 0)), float(g.get("away_score", 0))
            tot = hs + as_
            h1h = g.get("total_1h_points")
            box = {k.lower(): v for k, v in (g.get("boxscore_athletes") or {}).items()}
            for c in eng.get("categories", []):
                for opt in c.get("options", []):
                    st = opt.get("stat_type", "")
                    thr = float(opt.get("threshold", 0))
                    direc = opt.get("direction", "OVER")
                    pr = float(opt.get("raw_prob_num", opt.get("prob_num", 50.0))) / 100.0
                    pl = str(opt.get("player", "") or "").lower().strip()
                    y = None
                    if st == "total_points" and tot != thr: y = 1 if ((tot > thr) if direc == "OVER" else (tot < thr)) else 0
                    elif st == "home_points" and hs != thr: y = 1 if ((hs > thr) if direc == "OVER" else (hs < thr)) else 0
                    elif st == "away_points" and as_ != thr: y = 1 if ((as_ > thr) if direc == "OVER" else (as_ < thr)) else 0
                    elif st == "half_points" and h1h is not None and h1h != thr: y = 1 if ((h1h > thr) if direc == "OVER" else (h1h < thr)) else 0
                    elif st == "moneyline_home" and hs != as_: y = 1 if hs > as_ else 0
                    elif st == "moneyline_away" and hs != as_: y = 1 if as_ > hs else 0
                    elif st == "spread_home" and (hs + thr) != as_: y = 1 if (hs + thr) > as_ else 0
                    elif st == "spread_away" and (as_ + thr) != hs: y = 1 if (as_ + thr) > hs else 0
                    elif pl and pl in box:
                        b = box[pl]
                        if b.get("dnp"): continue
                        if is_nba:
                            if st == "player_pts": y = 1 if b.get("pts", 0) > thr else 0
                            elif st == "player_reb": y = 1 if b.get("reb", 0) > thr else 0
                            elif st == "player_ast": y = 1 if b.get("ast", 0) > thr else 0
                            elif st == "player_threes": y = 1 if b.get("threes", 0) > thr else 0
                            elif st == "player_pra": y = 1 if b.get("pra", 0) > thr else 0
                            elif st == "player_pr": y = 1 if (b.get("pts", 0) + b.get("reb", 0)) > thr else 0
                            elif st == "player_pa": y = 1 if (b.get("pts", 0) + b.get("ast", 0)) > thr else 0
                            elif st == "player_stocks": y = 1 if (b.get("stl", 0) + b.get("blk", 0)) > thr else 0
                        else:
                            if st == "qb_pass_yds": y = 1 if b.get("pass_yds", 0) > thr else 0
                            elif st == "qb_pass_tds": y = 1 if b.get("pass_tds", 0) > thr else 0
                            elif st == "rb_rush_yds": y = 1 if b.get("rush_yds", 0) > thr else 0
                            elif st == "wr_rec_yds": y = 1 if b.get("rec_yds", 0) > thr else 0
                            elif st == "wr_receptions": y = 1 if b.get("receptions", 0) > thr else 0
                            elif st == "scrimmage_yds": y = 1 if b.get("scrimmage_yds", 0) > thr else 0
                    if y is not None:
                        out.setdefault(f"{sport}:{st}", []).append({"date": dt_str, "raw_prob": pr, "y": y, "features": feats})
    return out


def train_feature_models() -> Dict[str, Any]:
    """Entrena meta-modelos ML por mercado evaluando walk-forward OOS."""
    from .calibrator import _read_jsonl

    preds = _read_jsonl(LEDGER_FILE)
    grades = {g["pred_id"]: g for g in _read_jsonl(GRADES_FILE) if "pred_id" in g}
    live_by_key: Dict[str, List[Dict[str, Any]]] = {}
    for p in preds:
        g = grades.get(p.get("pred_id"))
        if not g or g.get("outcome") not in ("WIN", "LOSS") or not p.get("features"):
            continue
        k = f"{str(p.get('sport', '')).lower()}:{p.get('market_key', '')}"
        live_by_key.setdefault(k, []).append({
            "date": str(p.get("date", "")),
            "raw_prob": float(p.get("raw_prob", 0.5)),
            "y": 1 if g["outcome"] == "WIN" else 0,
            "features": p.get("features") or {},
        })

    wf_by_key: Dict[str, List[Dict[str, Any]]] = {}
    prev_skip = os.environ.get("_ALFRA_SKIP_CAL")
    os.environ["_ALFRA_SKIP_CAL"] = "1"
    try:
        wf_by_key.update(_collect_soccer_ml_rows())
        wf_by_key.update(_collect_nba_nfl_ml_rows("nba"))
        wf_by_key.update(_collect_nba_nfl_ml_rows("nfl"))
    finally:
        if prev_skip is None:
            os.environ.pop("_ALFRA_SKIP_CAL", None)
        else:
            os.environ["_ALFRA_SKIP_CAL"] = prev_skip

    markets_out: Dict[str, Any] = {}
    summary_list: List[Dict[str, Any]] = []
    for k in sorted(set(live_by_key.keys()) | set(wf_by_key.keys())):
        sp, mk = k.split(":", 1)
        lr = live_by_key.get(k, [])
        wr = wf_by_key.get(k, [])
        src_rows = lr if len(lr) >= 40 else (wr + lr)
        res = _walkforward_ml_eval(sp, src_rows)
        res["source"] = "live_frozen" if len(lr) >= 45 else "walkforward_oos"
        markets_out[k] = res
        if res.get("n_oos", 0) >= 40:
            summary_list.append({"sport": sp, "market": mk, **res})

    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    payload = {"updated_at_utc": now_utc, "markets": markets_out}
    with open(FEATURE_MODELS_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    _FM_CACHE["mtime"] = os.path.getmtime(FEATURE_MODELS_FILE)
    _FM_CACHE["data"] = payload

    # Anexar resumen ML a learning_report.json si existe
    if os.path.exists(REPORT_FILE):
        try:
            with open(REPORT_FILE, "r", encoding="utf-8") as f:
                rep = json.load(f)
            rep["feature_models_summary"] = sorted(summary_list, key=lambda x: (not x.get("active", False), x["sport"], -x["n_oos"]))
            with open(REPORT_FILE, "w", encoding="utf-8") as f:
                json.dump(rep, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    return {"total_markets": len(markets_out), "active_ml": sum(1 for v in markets_out.values() if v.get("active")), "summary": summary_list}
