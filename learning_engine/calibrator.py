"""
calibrator.py - Calibración probabilística Platt regularizada + auditoría Walk-Forward OOS.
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

CALIBRATION_FILE = os.path.join(DATA_DIR, "learned_calibration.json")
REPORT_FILE = os.path.join(DATA_DIR, "learning_report.json")
LEDGER_FILE = os.path.join(DATA_DIR, "predictions_ledger.jsonl")
GRADES_FILE = os.path.join(DATA_DIR, "grades_ledger.jsonl")

_CAL_CACHE: Dict[str, Any] = {"mtime": None, "data": None}


def _logit(p: float) -> float:
    p = min(0.995, max(0.005, float(p)))
    return math.log(p / (1.0 - p))


def _sigmoid(z: float) -> float:
    z = min(30.0, max(-30.0, float(z)))
    return 1.0 / (1.0 + math.exp(-z))


def load_learned_calibration() -> Dict[str, Any]:
    """Carga parámetros calibrados con caché por mtime."""
    if not os.path.exists(CALIBRATION_FILE):
        return {"updated_at_utc": None, "markets": {}}
    try:
        mt = os.path.getmtime(CALIBRATION_FILE)
        if _CAL_CACHE["data"] is not None and _CAL_CACHE["mtime"] == mt:
            return _CAL_CACHE["data"]
        with open(CALIBRATION_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        _CAL_CACHE["mtime"] = mt
        _CAL_CACHE["data"] = data
        return data
    except Exception:
        return {"updated_at_utc": None, "markets": {}}


def apply_learned_calibration(sport: str, market_key: str, raw_prob: float) -> float:
    """
    Aplica calibración Platt regularizada al porcentaje o probabilidad [0.01, 0.99].
    Si raw_prob > 1.0 lo trata como porcentaje [0-100] y devuelve porcentaje.
    """
    is_pct = float(raw_prob) > 1.0
    p = float(raw_prob) / 100.0 if is_pct else float(raw_prob)
    p = min(0.96, max(0.03, p))

    if os.environ.get("_ALFRA_SKIP_CAL") == "1":
        return round(p * 100.0, 1) if is_pct else p

    cal = load_learned_calibration()
    key = f"{str(sport).lower().strip()}:{str(market_key).strip()}"
    m = (cal.get("markets") or {}).get(key)
    if not m or int(m.get("n", 0)) < 25:
        return round(p * 100.0, 1) if is_pct else p

    a = float(m.get("a", 1.0))
    b = float(m.get("b", 0.0))
    p_cal = min(0.96, max(0.03, _sigmoid(a * _logit(p) + b)))
    return round(p_cal * 100.0, 1) if is_pct else p_cal


def get_market_status(sport: str, market_key: str) -> Dict[str, Any]:
    """Devuelve estado del mercado (activo/apagado, peso, Brier OOS y ROI real)."""
    cal = load_learned_calibration()
    key = f"{str(sport).lower().strip()}:{str(market_key).strip()}"
    m = (cal.get("markets") or {}).get(key)
    if not m:
        return {"enabled": True, "weight": 1.0, "n": 0, "brier_cal": None, "real_odds_roi": None}
    return {
        "enabled": bool(m.get("enabled", True)),
        "weight": float(m.get("weight", 1.0)),
        "n": int(m.get("n", 0)),
        "brier_cal": m.get("brier_cal"),
        "real_odds_roi": m.get("real_odds_roi"),
    }


def fit_platt_regularized(
    probs: np.ndarray,
    ys: np.ndarray,
    l2_a: float = 12.0,
    l2_b: float = 8.0,
) -> Tuple[float, float]:
    """
    Ajusta z = a*logit(p) + b minimizando log-loss binario + penalización L2 hacia (a=1, b=0).
    """
    p_arr = np.clip(np.asarray(probs, dtype=float), 0.01, 0.99)
    y_arr = np.asarray(ys, dtype=float)
    n = len(p_arr)
    if n < 15 or len(np.unique(y_arr)) < 2:
        return 1.0, 0.0
    logits = np.log(p_arr / (1.0 - p_arr))

    def obj(params):
        a, b = params
        z = np.clip(a * logits + b, -20.0, 20.0)
        p_c = 1.0 / (1.0 + np.exp(-z))
        p_c = np.clip(p_c, 1e-6, 1.0 - 1e-6)
        nll = -np.mean(y_arr * np.log(p_c) + (1.0 - y_arr) * np.log(1.0 - p_c))
        reg = (l2_a / n) * ((a - 1.0) ** 2) + (l2_b / n) * (b ** 2)
        return float(nll + reg)

    res = minimize(obj, x0=[1.0, 0.0], method="L-BFGS-B", bounds=[(0.35, 1.80), (-1.20, 1.20)])
    if not res.success:
        return 1.0, 0.0
    return round(float(res.x[0]), 4), round(float(res.x[1]), 4)


def _ece(probs: np.ndarray, ys: np.ndarray, n_bins: int = 8) -> float:
    if len(probs) == 0:
        return 0.0
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    ece_val = 0.0
    for i in range(n_bins):
        mask = (probs >= edges[i]) & (probs <= edges[i + 1] if i == n_bins - 1 else probs < edges[i + 1])
        if mask.any():
            ece_val += (mask.sum() / len(probs)) * abs(float(ys[mask].mean()) - float(probs[mask].mean()))
    return round(float(ece_val), 4)


def _walkforward_eval_market(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Evaluación estrictamente Walk-Forward cronológica por fecha:
    Para cada fecha t (una vez acumulado n >= 25), entrena Platt en < t y evalúa en t.
    """
    if not rows:
        return {"n": 0, "a": 1.0, "b": 0.0, "enabled": True, "weight": 1.0}

    rows_sorted = sorted(rows, key=lambda r: str(r["date"]))
    by_date: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows_sorted:
        by_date.setdefault(str(r["date"]), []).append(r)

    oos_p_raw: List[float] = []
    oos_p_cal: List[float] = []
    oos_y: List[float] = []
    oos_odds: List[Optional[float]] = []

    hist_p: List[float] = []
    hist_y: List[float] = []

    for dt in sorted(by_date.keys()):
        day_rows = by_date[dt]
        if len(hist_p) >= 25:
            a_t, b_t = fit_platt_regularized(np.array(hist_p), np.array(hist_y))
            for r in day_rows:
                pr = min(0.96, max(0.03, float(r["raw_prob"])))
                pc = min(0.96, max(0.03, _sigmoid(a_t * _logit(pr) + b_t)))
                oos_p_raw.append(pr)
                oos_p_cal.append(pc)
                oos_y.append(float(r["y"]))
                oos_odds.append(r.get("market_odds"))
        for r in day_rows:
            hist_p.append(min(0.96, max(0.03, float(r["raw_prob"]))))
            hist_y.append(float(r["y"]))

    all_p = np.array([min(0.96, max(0.03, float(r["raw_prob"]))) for r in rows_sorted], dtype=float)
    all_y = np.array([float(r["y"]) for r in rows_sorted], dtype=float)
    n_total = len(rows_sorted)

    if len(oos_y) >= 20:
        arr_raw = np.array(oos_p_raw, dtype=float)
        arr_cal = np.array(oos_p_cal, dtype=float)
        arr_y = np.array(oos_y, dtype=float)
        eval_odds = oos_odds
        n_eval = len(oos_y)
    else:
        arr_raw = all_p
        arr_cal = all_p
        arr_y = all_y
        eval_odds = [r.get("market_odds") for r in rows_sorted]
        n_eval = n_total

    brier_raw = round(float(np.mean((arr_raw - arr_y) ** 2)), 4)
    brier_cal = round(float(np.mean((arr_cal - arr_y) ** 2)), 4)
    ece_raw = _ece(arr_raw, arr_y)
    ece_cal = _ece(arr_cal, arr_y)

    # Guardia anti-sobreajuste: si Platt empeora Brier OOS, revertir a identidad (a=1.0, b=0.0)
    if brier_cal >= brier_raw or n_total < 25:
        a_final, b_final = 1.0, 0.0
        brier_cal = brier_raw
        ece_cal = ece_raw
        arr_cal_use = arr_raw
    else:
        a_final, b_final = fit_platt_regularized(all_p, all_y)
        arr_cal_use = arr_cal

    # ROI real exclusivamente cuando existen cuotas reales de mercado (market_odds != None)
    real_pnl = 0.0
    real_n = 0
    for pc, yv, od in zip(arr_cal_use, arr_y, eval_odds):
        if od is not None and float(od) > 1.02 and pc >= 0.55:
            real_n += 1
            real_pnl += (float(od) - 1.0) if yv >= 0.5 else -1.0
    real_roi = round((real_pnl / real_n) * 100.0, 2) if real_n > 0 else None

    enabled = True
    weight = 1.0
    if n_eval >= 40 and (brier_cal > 0.245 or (real_n >= 40 and real_roi is not None and real_roi < -6.0)):
        enabled = False
        weight = 0.50
    elif brier_cal < brier_raw:
        weight = round(min(1.15, 1.0 + (brier_raw - brier_cal) * 4.0), 3)

    return {
        "a": a_final,
        "b": b_final,
        "n": int(n_total),
        "n_oos": int(n_eval),
        "brier_raw": brier_raw,
        "brier_cal": brier_cal,
        "ece_raw": ece_raw,
        "ece_cal": ece_cal,
        "hit_rate": round(float(arr_y.mean()) * 100.0, 2),
        "avg_pred": round(float(arr_cal_use.mean()) * 100.0, 2),
        "real_odds_n": int(real_n),
        "real_odds_roi": real_roi,
        "enabled": enabled,
        "weight": weight,
    }


def _bootstrap_soccer_walkforward() -> Dict[str, List[Dict[str, Any]]]:
    """Walk-forward estricto sobre los 16 CSV oficiales (cuotas reales AvgCH/AvgC>2.5)."""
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
        if sub.empty:
            continue
        for dt_val, grp in sub.groupby("date"):
            dt_str = dt_val.strftime("%Y%m%d")
            for _, r in grp.iterrows():
                h, a = r["home"], r["away"]
                p = sqm.predict_csv_tier(cid, h, a, as_of=dt_val, odds=None)
                if not p.get("available"):
                    continue
                M = sqm.score_matrix(p["lam_home"], p["lam_away"], p["rho"])
                I, J = np.indices(M.shape)
                tot_g = I + J
                pH = float(M[I > J].sum())
                pD = float(M[I == J].sum())
                pA = float(M[I < J].sum())
                hg, ag = int(r["hg"]), int(r["ag"])

                oh = float(r["odds_h"]) if not np.isnan(r.get("odds_h", np.nan)) else None
                od = float(r["odds_d"]) if not np.isnan(r.get("odds_d", np.nan)) else None
                oa = float(r["odds_a"]) if not np.isnan(r.get("odds_a", np.nan)) else None
                oo25 = float(r["odds_o25"]) if not np.isnan(r.get("odds_o25", np.nan)) else None
                ou25 = float(r["odds_u25"]) if not np.isnan(r.get("odds_u25", np.nan)) else None

                items = [
                    ("home_win", pH, 1 if hg > ag else 0, oh),
                    ("draw", pD, 1 if hg == ag else 0, od),
                    ("away_win", pA, 1 if hg < ag else 0, oa),
                    ("dc_1x", pH + pD, 1 if hg >= ag else 0, None),
                    ("dc_x2", pA + pD, 1 if ag >= hg else 0, None),
                    ("over_15", float(M[tot_g > 1.5].sum()), 1 if (hg + ag) >= 2 else 0, None),
                    ("over_25", float(M[tot_g > 2.5].sum()), 1 if (hg + ag) >= 3 else 0, oo25),
                    ("under_25", float(M[tot_g < 2.5].sum()), 1 if (hg + ag) <= 2 else 0, ou25),
                    ("under_35", float(M[tot_g < 3.5].sum()), 1 if (hg + ag) <= 3 else 0, None),
                    ("btts_yes", float(M[(I > 0) & (J > 0)].sum()), 1 if (hg > 0 and ag > 0) else 0, None),
                    ("btts_no", 1.0 - float(M[(I > 0) & (J > 0)].sum()), 1 if (hg == 0 or ag == 0) else 0, None),
                ]
                cnts = p.get("counts") or {}
                if "corners" in cnts and not np.isnan(r.get("hc", np.nan)) and not np.isnan(r.get("ac", np.nan)):
                    c_mean = cnts["corners"]["home"] + cnts["corners"]["away"]
                    dc = sqm.count_dist(c_mean, cnts["corners"]["disp"])
                    tot_c = float(r["hc"] + r["ac"])
                    items.append(("corners_over85", sqm._over(dc, 8.5), 1 if tot_c > 8.5 else 0, None))
                    items.append(("corners_over95", sqm._over(dc, 9.5), 1 if tot_c > 9.5 else 0, None))
                if "cards" in cnts and not np.isnan(r.get("hcards", np.nan)) and not np.isnan(r.get("acards", np.nan)):
                    k_mean = cnts["cards"]["home"] + cnts["cards"]["away"]
                    dk = sqm.count_dist(k_mean, cnts["cards"]["disp"])
                    tot_k = float(r["hcards"] + r["acards"])
                    items.append(("cards_over35", sqm._over(dk, 3.5), 1 if tot_k > 3.5 else 0, None))
                if "sot" in cnts and not np.isnan(r.get("hst", np.nan)) and not np.isnan(r.get("ast", np.nan)):
                    s_mean = cnts["sot"]["home"] + cnts["sot"]["away"]
                    ds = sqm.count_dist(s_mean, cnts["sot"]["disp"])
                    tot_s = float(r["hst"] + r["ast"])
                    items.append(("sot_over75", sqm._over(ds, 7.5), 1 if tot_s > 7.5 else 0, None))
                if "shots" in cnts and not np.isnan(r.get("hs", np.nan)) and not np.isnan(r.get("as_", np.nan)):
                    sh_mean = cnts["shots"]["home"] + cnts["shots"]["away"]
                    dsh = sqm.count_dist(sh_mean, cnts["shots"]["disp"])
                    tot_sh = float(r["hs"] + r["as_"])
                    items.append(("shots_over225", sqm._over(dsh, 22.5), 1 if tot_sh > 22.5 else 0, None))

                for mk, pr, yv, mod in items:
                    out.setdefault(f"soccer:{mk}", []).append({"date": dt_str, "raw_prob": pr, "y": yv, "market_odds": mod})
    return out


def _bootstrap_nba_walkforward() -> Dict[str, List[Dict[str, Any]]]:
    """Walk-forward sobre partidos FINALIZADOS de NBA/NCAAB (sin cuotas inventadas)."""
    nba_dir = os.path.join(ROOT_DIR, "nba_analyzer")
    if nba_dir not in sys.path:
        sys.path.insert(0, nba_dir)
    from nba_math_models_engine import compute_full_nba_game_data_engineering

    out: Dict[str, List[Dict[str, Any]]] = {}
    files = sorted(glob.glob(os.path.join(nba_dir, "data", "bball_schedule_2026*.json")))
    for fp in files:
        dt_str = os.path.basename(fp).split("_")[-1].split(".")[0]
        try:
            with open(fp, "r", encoding="utf-8") as f:
                games = json.load(f)
        except Exception:
            continue
        for g in games:
            if g.get("status") != "FINALIZADO":
                continue
            _g_clean = dict(g)
            _g_clean["stars"] = [s for s in (g.get("stars") or []) if s.get("gp") and not str(s.get("role", "")).startswith("Rotación ")]
            eng = compute_full_nba_game_data_engineering(_g_clean)
            hs = float(g.get("home_score", 0))
            as_ = float(g.get("away_score", 0))
            tot = hs + as_
            h1h = g.get("total_1h_points")
            h1_h = g.get("home_1h_score")
            h1_a = g.get("away_1h_score")
            box = {k.lower(): v for k, v in (g.get("boxscore_athletes") or {}).items()}
            for c in eng.get("categories", []):
                for opt in c.get("options", []):
                    st = opt.get("stat_type", "")
                    thr = float(opt.get("threshold", 0))
                    direc = opt.get("direction", "OVER")
                    pr = float(opt.get("raw_prob_num", opt.get("prob_num", 50.0))) / 100.0
                    pl = str(opt.get("player", "") or "").lower().strip()
                    y = None
                    if st == "total_points":
                        if tot != thr: y = 1 if ((tot > thr) if direc == "OVER" else (tot < thr)) else 0
                    elif st == "home_points":
                        if hs != thr: y = 1 if ((hs > thr) if direc == "OVER" else (hs < thr)) else 0
                    elif st == "away_points":
                        if as_ != thr: y = 1 if ((as_ > thr) if direc == "OVER" else (as_ < thr)) else 0
                    elif st == "half_points" and h1h is not None:
                        if h1h != thr: y = 1 if ((h1h > thr) if direc == "OVER" else (h1h < thr)) else 0
                    elif st == "home_half_points" and h1_h is not None:
                        if h1_h != thr: y = 1 if (h1_h > thr) else 0
                    elif st == "away_half_points" and h1_a is not None:
                        if h1_a != thr: y = 1 if (h1_a > thr) else 0
                    elif st in ("moneyline_home", "home_win") and hs != as_:
                        y = 1 if hs > as_ else 0
                    elif st in ("moneyline_away", "away_win") and hs != as_:
                        y = 1 if as_ > hs else 0
                    elif st in ("spread_home", "home_spread") and (hs + thr) != as_:
                        y = 1 if (hs + thr) > as_ else 0
                    elif st in ("spread_away", "away_spread") and (as_ + thr) != hs:
                        y = 1 if (as_ + thr) > hs else 0
                    elif pl and pl in box:
                        b = box[pl]
                        if b.get("dnp"):
                            continue
                        if st == "player_pts": y = 1 if b.get("pts", 0) > thr else 0
                        elif st == "player_reb": y = 1 if b.get("reb", 0) > thr else 0
                        elif st == "player_ast": y = 1 if b.get("ast", 0) > thr else 0
                        elif st == "player_threes": y = 1 if b.get("threes", 0) > thr else 0
                        elif st == "player_pra": y = 1 if b.get("pra", 0) > thr else 0
                        elif st == "player_pr": y = 1 if (b.get("pts", 0) + b.get("reb", 0)) > thr else 0
                        elif st == "player_pa": y = 1 if (b.get("pts", 0) + b.get("ast", 0)) > thr else 0
                        elif st == "player_stocks": y = 1 if (b.get("stl", 0) + b.get("blk", 0)) > thr else 0
                        elif st == "player_dd":
                            dbls = sum(1 for k in ("pts", "reb", "ast") if float(b.get(k, 0)) >= 10.0)
                            y = 1 if dbls >= 2 else 0
                    if y is not None:
                        out.setdefault(f"nba:{st}", []).append({"date": dt_str, "raw_prob": pr, "y": y, "market_odds": None})
    return out


def _bootstrap_nfl_walkforward() -> Dict[str, List[Dict[str, Any]]]:
    """Walk-forward sobre partidos FINALIZADOS de NFL/NCAAF (sin cuotas inventadas)."""
    nfl_dir = os.path.join(ROOT_DIR, "nfl_analyzer")
    if nfl_dir not in sys.path:
        sys.path.insert(0, nfl_dir)
    from nfl_math_models_engine import compute_full_nfl_game_data_engineering

    out: Dict[str, List[Dict[str, Any]]] = {}
    files = sorted(glob.glob(os.path.join(nfl_dir, "data", "football_schedule_2026*.json")))
    for fp in files:
        dt_str = os.path.basename(fp).split("_")[-1].split(".")[0]
        try:
            with open(fp, "r", encoding="utf-8") as f:
                games = json.load(f)
        except Exception:
            continue
        for g in games:
            if g.get("status") != "FINALIZADO":
                continue
            _g_clean = dict(g)
            _g_clean["stars"] = [s for s in (g.get("stars") or []) if s.get("gp") and not str(s.get("role", "")).startswith(("QB ", "RB ", "WR/TE "))]
            eng = compute_full_nfl_game_data_engineering(_g_clean)
            hs = float(g.get("home_score", 0))
            as_ = float(g.get("away_score", 0))
            tot = hs + as_
            h1h = g.get("total_1h_points")
            h1_h = g.get("home_1h_score")
            h1_a = g.get("away_1h_score")
            box = {k.lower(): v for k, v in (g.get("boxscore_athletes") or {}).items()}
            for c in eng.get("categories", []):
                for opt in c.get("options", []):
                    st = opt.get("stat_type", "")
                    thr = float(opt.get("threshold", 0))
                    direc = opt.get("direction", "OVER")
                    pr = float(opt.get("raw_prob_num", opt.get("prob_num", 50.0))) / 100.0
                    pl = str(opt.get("player", "") or "").lower().strip()
                    y = None
                    if st == "total_points":
                        if tot != thr: y = 1 if ((tot > thr) if direc == "OVER" else (tot < thr)) else 0
                    elif st == "home_points":
                        if hs != thr: y = 1 if ((hs > thr) if direc == "OVER" else (hs < thr)) else 0
                    elif st == "away_points":
                        if as_ != thr: y = 1 if ((as_ > thr) if direc == "OVER" else (as_ < thr)) else 0
                    elif st == "half_points" and h1h is not None:
                        if h1h != thr: y = 1 if ((h1h > thr) if direc == "OVER" else (h1h < thr)) else 0
                    elif st == "home_half_points" and h1_h is not None:
                        if h1_h != thr: y = 1 if (h1_h > thr) else 0
                    elif st == "away_half_points" and h1_a is not None:
                        if h1_a != thr: y = 1 if (h1_a > thr) else 0
                    elif st in ("moneyline_home", "home_win") and hs != as_:
                        y = 1 if hs > as_ else 0
                    elif st in ("moneyline_away", "away_win") and hs != as_:
                        y = 1 if as_ > hs else 0
                    elif st in ("spread_home", "home_spread") and (hs + thr) != as_:
                        y = 1 if (hs + thr) > as_ else 0
                    elif st in ("spread_away", "away_spread") and (as_ + thr) != hs:
                        y = 1 if (as_ + thr) > hs else 0
                    elif pl and pl in box:
                        b = box[pl]
                        if st == "qb_pass_yds": y = 1 if b.get("pass_yds", 0) > thr else 0
                        elif st == "qb_pass_tds": y = 1 if b.get("pass_tds", 0) > thr else 0
                        elif st == "rb_rush_yds": y = 1 if b.get("rush_yds", 0) > thr else 0
                        elif st == "wr_rec_yds": y = 1 if b.get("rec_yds", 0) > thr else 0
                        elif st == "wr_receptions": y = 1 if b.get("receptions", 0) > thr else 0
                        elif st == "scrimmage_yds": y = 1 if b.get("scrimmage_yds", 0) > thr else 0
                        elif st == "anytime_td": y = 1 if b.get("anytime_td", 0) >= 1 else 0
                    if y is not None:
                        out.setdefault(f"nfl:{st}", []).append({"date": dt_str, "raw_prob": pr, "y": y, "market_odds": None})
    return out


def _read_jsonl(path: str) -> List[Dict[str, Any]]:
    if not os.path.exists(path):
        return []
    rows = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                pass
    return rows


def recalibrate_all(
    ledger_path: str = LEDGER_FILE,
    grades_path: str = GRADES_FILE,
    bootstrap_oos: bool = True,
) -> Dict[str, Any]:
    """
    Recalcula calibración Platt regularizada walk-forward y genera learning_report.json.
    Mantiene las predicciones congeladas en vivo (`live_frozen`) separadas del histórico.
    """
    preds = _read_jsonl(ledger_path)
    grades = {g["pred_id"]: g for g in _read_jsonl(grades_path) if "pred_id" in g}

    live_rows_by_key: Dict[str, List[Dict[str, Any]]] = {}
    live_graded_list: List[Dict[str, Any]] = []
    live_pending_count = 0
    live_void_count = 0

    for p in preds:
        pid = p.get("pred_id")
        g = grades.get(pid)
        if not g:
            live_pending_count += 1
            continue
        if g.get("outcome") not in ("WIN", "LOSS"):
            live_void_count += 1
            continue
        yv = 1 if g["outcome"] == "WIN" else 0
        key = f"{str(p.get('sport', '')).lower()}:{p.get('market_key', '')}"
        row = {
            "date": str(p.get("date", "")),
            "raw_prob": float(p.get("raw_prob", 0.5)),
            "cal_prob": float(p.get("cal_prob", p.get("raw_prob", 0.5))),
            "y": yv,
            "market_odds": p.get("market_odds"),
            "pnl_real_odds": g.get("pnl_real_odds"),
        }
        live_rows_by_key.setdefault(key, []).append(row)
        live_graded_list.append({**p, **g})

    wf_rows_by_key: Dict[str, List[Dict[str, Any]]] = {}
    if bootstrap_oos:
        prev_skip = os.environ.get("_ALFRA_SKIP_CAL")
        os.environ["_ALFRA_SKIP_CAL"] = "1"
        try:
            wf_rows_by_key.update(_bootstrap_soccer_walkforward())
            wf_rows_by_key.update(_bootstrap_nba_walkforward())
            wf_rows_by_key.update(_bootstrap_nfl_walkforward())
        finally:
            if prev_skip is None:
                os.environ.pop("_ALFRA_SKIP_CAL", None)
            else:
                os.environ["_ALFRA_SKIP_CAL"] = prev_skip

    all_keys = sorted(set(live_rows_by_key.keys()) | set(wf_rows_by_key.keys()))
    markets_cal: Dict[str, Any] = {}
    wf_summary: List[Dict[str, Any]] = []

    for k in all_keys:
        sport, mk = k.split(":", 1)
        live_r = live_rows_by_key.get(k, [])
        wf_r = wf_rows_by_key.get(k, [])
        if len(live_r) >= 25:
            src_rows = live_r
            src_tag = "live_frozen"
        else:
            src_rows = wf_r + live_r
            src_tag = "walkforward_oos"
        stats = _walkforward_eval_market(src_rows)
        stats["source"] = src_tag
        markets_cal[k] = stats
        wf_summary.append({"sport": sport, "market": mk, **stats})

    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    cal_payload = {"updated_at_utc": now_utc, "markets": markets_cal}
    with open(CALIBRATION_FILE, "w", encoding="utf-8") as f:
        json.dump(cal_payload, f, ensure_ascii=False, indent=2)
    _CAL_CACHE["mtime"] = os.path.getmtime(CALIBRATION_FILE)
    _CAL_CACHE["data"] = cal_payload

    if live_graded_list:
        lp_raw = np.array([float(x.get("raw_prob", 0.5)) for x in live_graded_list], dtype=float)
        lp_cal = np.array([float(x.get("cal_prob", x.get("raw_prob", 0.5))) for x in live_graded_list], dtype=float)
        ly = np.array([1.0 if x.get("outcome") == "WIN" else 0.0 for x in live_graded_list], dtype=float)
        real_pnls = [float(x["pnl_real_odds"]) for x in live_graded_list if x.get("pnl_real_odds") is not None]
        live_summary = {
            "total_frozen": len(preds),
            "pending": live_pending_count,
            "graded": len(live_graded_list),
            "void": live_void_count,
            "hit_rate": round(float(ly.mean()) * 100.0, 2),
            "brier_raw": round(float(np.mean((lp_raw - ly) ** 2)), 4),
            "brier_cal": round(float(np.mean((lp_cal - ly) ** 2)), 4),
            "real_odds_bets": len(real_pnls),
            "real_odds_pnl_units": round(sum(real_pnls), 2),
            "real_odds_roi": round((sum(real_pnls) / len(real_pnls)) * 100.0, 2) if real_pnls else None,
        }
    else:
        live_summary = {
            "total_frozen": len(preds),
            "pending": live_pending_count,
            "graded": 0,
            "void": live_void_count,
            "hit_rate": None,
            "brier_raw": None,
            "brier_cal": None,
            "real_odds_bets": 0,
            "real_odds_pnl_units": 0.0,
            "real_odds_roi": None,
        }

    recent_live = []
    for p in preds[-60:]:
        g = grades.get(p.get("pred_id"))
        recent_live.append({
            "date": p.get("date"),
            "sport": p.get("sport"),
            "league": p.get("league"),
            "match": p.get("match"),
            "pick": p.get("pick"),
            "market_key": p.get("market_key"),
            "raw_prob": round(float(p.get("raw_prob", 0.0)) * 100.0, 1),
            "cal_prob": round(float(p.get("cal_prob", 0.0)) * 100.0, 1),
            "market_odds": p.get("market_odds"),
            "outcome": g.get("outcome") if g else "PENDIENTE",
            "pnl_real_odds": g.get("pnl_real_odds") if g else None,
        })

    report = {
        "updated_at_utc": now_utc,
        "live_frozen_summary": live_summary,
        "walkforward_summary": sorted(wf_summary, key=lambda x: (x["sport"], -x["n"])),
        "recent_live_picks": list(reversed(recent_live)),
    }
    with open(REPORT_FILE, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    return report

def refresh_report_live_section(
    ledger_path: str = LEDGER_FILE,
    grades_path: str = GRADES_FILE,
) -> Dict[str, Any]:
    """Actualiza live_frozen_summary y recent_live_picks en learning_report.json tras congelar nuevos picks."""
    if not os.path.exists(REPORT_FILE):
        return recalibrate_all(ledger_path=ledger_path, grades_path=grades_path, bootstrap_oos=True)
    with open(REPORT_FILE, "r", encoding="utf-8") as f:
        report = json.load(f)
    preds = _read_jsonl(ledger_path)
    grades = {g["pred_id"]: g for g in _read_jsonl(grades_path) if "pred_id" in g}

    live_graded_list: List[Dict[str, Any]] = []
    live_pending_count = 0
    live_void_count = 0
    for p in preds:
        g = grades.get(p.get("pred_id"))
        if not g:
            live_pending_count += 1
            continue
        if g.get("outcome") in ("WIN", "LOSS"):
            live_graded_list.append({**p, **g})
        else:
            live_void_count += 1

    if live_graded_list:
        lp_raw = np.array([float(x.get("raw_prob", 0.5)) for x in live_graded_list], dtype=float)
        lp_cal = np.array([float(x.get("cal_prob", x.get("raw_prob", 0.5))) for x in live_graded_list], dtype=float)
        ly = np.array([1.0 if x.get("outcome") == "WIN" else 0.0 for x in live_graded_list], dtype=float)
        real_pnls = [float(x["pnl_real_odds"]) for x in live_graded_list if x.get("pnl_real_odds") is not None]
        live_summary = {
            "total_frozen": len(preds),
            "pending": live_pending_count,
            "graded": len(live_graded_list),
            "void": live_void_count,
            "hit_rate": round(float(ly.mean()) * 100.0, 2),
            "brier_raw": round(float(np.mean((lp_raw - ly) ** 2)), 4),
            "brier_cal": round(float(np.mean((lp_cal - ly) ** 2)), 4),
            "real_odds_bets": len(real_pnls),
            "real_odds_pnl_units": round(sum(real_pnls), 2),
            "real_odds_roi": round((sum(real_pnls) / len(real_pnls)) * 100.0, 2) if real_pnls else None,
        }
    else:
        live_summary = {
            "total_frozen": len(preds),
            "pending": live_pending_count,
            "graded": 0,
            "void": live_void_count,
            "hit_rate": None,
            "brier_raw": None,
            "brier_cal": None,
            "real_odds_bets": 0,
            "real_odds_pnl_units": 0.0,
            "real_odds_roi": None,
        }

    recent_live = []
    for p in preds[-60:]:
        g = grades.get(p.get("pred_id"))
        recent_live.append({
            "date": p.get("date"),
            "sport": p.get("sport"),
            "league": p.get("league"),
            "match": p.get("match"),
            "pick": p.get("pick"),
            "market_key": p.get("market_key"),
            "raw_prob": round(float(p.get("raw_prob", 0.0)) * 100.0, 1),
            "cal_prob": round(float(p.get("cal_prob", 0.0)) * 100.0, 1),
            "market_odds": p.get("market_odds"),
            "outcome": g.get("outcome") if g else "PENDIENTE",
            "pnl_real_odds": g.get("pnl_real_odds") if g else None,
        })

    report["updated_at_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    report["live_frozen_summary"] = live_summary
    report["recent_live_picks"] = list(reversed(recent_live))
    with open(REPORT_FILE, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    return report
