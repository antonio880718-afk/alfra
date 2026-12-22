"""
grader.py - Calificador post-partido automático sobre predicciones congeladas en predictions_ledger.jsonl.
"""
import os
import sys
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
os.makedirs(DATA_DIR, exist_ok=True)
LEDGER_FILE = os.path.join(DATA_DIR, "predictions_ledger.jsonl")
GRADES_FILE = os.path.join(DATA_DIR, "grades_ledger.jsonl")


def _load_jsonl(path: str) -> List[Dict[str, Any]]:
    if not os.path.exists(path):
        return []
    out = []
    with open(path, "r", encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                out.append(json.loads(ln))
            except Exception:
                pass
    return out


def _norm_txt(s: str) -> str:
    return " ".join(str(s or "").lower().strip().split())


def _grade_soccer_item(p: Dict[str, Any], bs: Dict[str, Any]) -> Optional[str]:
    if not bs or "home_goals" not in bs or "away_goals" not in bs:
        return None
    hg = int(bs["home_goals"])
    ag = int(bs["away_goals"])
    tot = hg + ag
    mk = p.get("market_key", "")
    if mk == "home_win": return "WIN" if hg > ag else "LOSS"
    if mk == "draw": return "WIN" if hg == ag else "LOSS"
    if mk == "away_win": return "WIN" if ag > hg else "LOSS"
    if mk == "dc_1x": return "WIN" if hg >= ag else "LOSS"
    if mk == "dc_x2": return "WIN" if ag >= hg else "LOSS"
    if mk == "over_15": return "WIN" if tot > 1.5 else "LOSS"
    if mk == "over_25": return "WIN" if tot > 2.5 else "LOSS"
    if mk == "under_25": return "WIN" if tot < 2.5 else "LOSS"
    if mk == "under_35": return "WIN" if tot < 3.5 else "LOSS"
    if mk == "btts_yes": return "WIN" if (hg > 0 and ag > 0) else "LOSS"
    if mk == "btts_no": return "WIN" if (hg == 0 or ag == 0) else "LOSS"
    if mk == "corners_over85" and bs.get("total_corners") is not None:
        return "WIN" if float(bs["total_corners"]) > 8.5 else "LOSS"
    if mk == "corners_over95" and bs.get("total_corners") is not None:
        return "WIN" if float(bs["total_corners"]) > 9.5 else "LOSS"
    if mk == "cards_over35" and bs.get("total_cards") is not None:
        return "WIN" if float(bs["total_cards"]) > 3.5 else "LOSS"
    if mk == "sot_over75" and bs.get("home_sot") is not None and bs.get("away_sot") is not None:
        return "WIN" if float(bs["home_sot"]) + float(bs["away_sot"]) > 7.5 else "LOSS"
    if mk == "shots_over225" and bs.get("total_shots") is not None:
        return "WIN" if float(bs["total_shots"]) > 22.5 else "LOSS"
    return None


def _grade_nba_item(p: Dict[str, Any], g: Dict[str, Any]) -> Optional[str]:
    if not g or g.get("status") != "FINALIZADO":
        return None
    hs = float(g.get("home_score", 0))
    as_ = float(g.get("away_score", 0))
    tot = hs + as_
    h1h = g.get("total_1h_points")
    h1_h = g.get("home_1h_score")
    h1_a = g.get("away_1h_score")
    st = p.get("market_key", "")
    thr = float(p.get("line", 0.0))
    direc = p.get("direction", "OVER")
    pl = _norm_txt(p.get("player", ""))

    if st == "total_points":
        if tot == thr: return "VOID"
        return "WIN" if ((tot > thr) if direc == "OVER" else (tot < thr)) else "LOSS"
    if st == "home_points":
        if hs == thr: return "VOID"
        return "WIN" if ((hs > thr) if direc == "OVER" else (hs < thr)) else "LOSS"
    if st == "away_points":
        if as_ == thr: return "VOID"
        return "WIN" if ((as_ > thr) if direc == "OVER" else (as_ < thr)) else "LOSS"
    if st == "half_points" and h1h is not None:
        if float(h1h) == thr: return "VOID"
        return "WIN" if ((float(h1h) > thr) if direc == "OVER" else (float(h1h) < thr)) else "LOSS"
    if st == "home_half_points" and h1_h is not None:
        return "WIN" if float(h1_h) > thr else ("VOID" if float(h1_h) == thr else "LOSS")
    if st == "away_half_points" and h1_a is not None:
        return "WIN" if float(h1_a) > thr else ("VOID" if float(h1_a) == thr else "LOSS")
    if st in ("moneyline_home", "home_win"):
        return "VOID" if hs == as_ else ("WIN" if hs > as_ else "LOSS")
    if st in ("moneyline_away", "away_win"):
        return "VOID" if hs == as_ else ("WIN" if as_ > hs else "LOSS")
    if st in ("spread_home", "home_spread"):
        if hs + thr == as_: return "VOID"
        return "WIN" if (hs + thr) > as_ else "LOSS"
    if st in ("spread_away", "away_spread"):
        if as_ + thr == hs: return "VOID"
        return "WIN" if (as_ + thr) > hs else "LOSS"

    box = {_norm_txt(k): v for k, v in (g.get("boxscore_athletes") or {}).items()}
    if pl and pl in box:
        b = box[pl]
        if b.get("dnp"):
            return "VOID"
        if st == "player_pts": val = float(b.get("pts", 0))
        elif st == "player_reb": val = float(b.get("reb", 0))
        elif st == "player_ast": val = float(b.get("ast", 0))
        elif st == "player_threes": val = float(b.get("threes", 0))
        elif st == "player_pra": val = float(b.get("pra", 0))
        elif st == "player_pr": val = float(b.get("pts", 0)) + float(b.get("reb", 0))
        elif st == "player_pa": val = float(b.get("pts", 0)) + float(b.get("ast", 0))
        elif st == "player_stocks": val = float(b.get("stl", 0)) + float(b.get("blk", 0))
        elif st == "player_dd":
            dbls = sum(1 for k in ("pts", "reb", "ast") if float(b.get(k, 0)) >= 10.0)
            return "WIN" if dbls >= 2 else "LOSS"
        else:
            return None
        return "VOID" if val == thr else ("WIN" if val > thr else "LOSS")
    # Si el partido ya finalizó con boxscore poblado y el jugador no aparece -> DNP/lesión/placeholder -> VOID
    if pl and box:
        return "VOID"
    return None


def _grade_nfl_item(p: Dict[str, Any], g: Dict[str, Any]) -> Optional[str]:
    if not g or g.get("status") != "FINALIZADO":
        return None
    hs = float(g.get("home_score", 0))
    as_ = float(g.get("away_score", 0))
    tot = hs + as_
    h1h = g.get("total_1h_points")
    h1_h = g.get("home_1h_score")
    h1_a = g.get("away_1h_score")
    st = p.get("market_key", "")
    thr = float(p.get("line", 0.0))
    direc = p.get("direction", "OVER")
    pl = _norm_txt(p.get("player", ""))

    if st == "total_points":
        if tot == thr: return "VOID"
        return "WIN" if ((tot > thr) if direc == "OVER" else (tot < thr)) else "LOSS"
    if st == "home_points":
        if hs == thr: return "VOID"
        return "WIN" if ((hs > thr) if direc == "OVER" else (hs < thr)) else "LOSS"
    if st == "away_points":
        if as_ == thr: return "VOID"
        return "WIN" if ((as_ > thr) if direc == "OVER" else (as_ < thr)) else "LOSS"
    if st == "half_points" and h1h is not None:
        if float(h1h) == thr: return "VOID"
        return "WIN" if ((float(h1h) > thr) if direc == "OVER" else (float(h1h) < thr)) else "LOSS"
    if st == "home_half_points" and h1_h is not None:
        return "WIN" if float(h1_h) > thr else ("VOID" if float(h1_h) == thr else "LOSS")
    if st == "away_half_points" and h1_a is not None:
        return "WIN" if float(h1_a) > thr else ("VOID" if float(h1_a) == thr else "LOSS")
    if st in ("moneyline_home", "home_win"):
        return "VOID" if hs == as_ else ("WIN" if hs > as_ else "LOSS")
    if st in ("moneyline_away", "away_win"):
        return "VOID" if hs == as_ else ("WIN" if as_ > hs else "LOSS")
    if st in ("spread_home", "home_spread"):
        if hs + thr == as_: return "VOID"
        return "WIN" if (hs + thr) > as_ else "LOSS"
    if st in ("spread_away", "away_spread"):
        if as_ + thr == hs: return "VOID"
        return "WIN" if (as_ + thr) > hs else "LOSS"

    box = {_norm_txt(k): v for k, v in (g.get("boxscore_athletes") or {}).items()}
    if pl and pl in box:
        b = box[pl]
        if st == "qb_pass_yds": val = float(b.get("pass_yds", 0))
        elif st == "qb_pass_tds": val = float(b.get("pass_tds", 0))
        elif st == "rb_rush_yds": val = float(b.get("rush_yds", 0))
        elif st == "wr_rec_yds": val = float(b.get("rec_yds", 0))
        elif st == "wr_receptions": val = float(b.get("receptions", 0))
        elif st == "scrimmage_yds": val = float(b.get("scrimmage_yds", 0))
        elif st == "anytime_td":
            return "WIN" if int(b.get("anytime_td", 0)) >= 1 else "LOSS"
        else:
            return None
        return "VOID" if val == thr else ("WIN" if val > thr else "LOSS")
    # Si el partido ya finalizó con boxscore poblado y el jugador no aparece -> inactivo/placeholder -> VOID
    if pl and box:
        return "VOID"
    return None


def _load_soccer_results_for_date(date_str: str) -> Dict[Any, Dict[str, Any]]:
    lookup: Dict[Any, Dict[str, Any]] = {}
    sa_dir = os.path.join(ROOT_DIR, "sports_analyzer")
    bs_path = os.path.join(sa_dir, "data", f"cartelera_boxscores_{date_str}.json")
    if os.path.exists(bs_path):
        try:
            with open(bs_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            vals = raw.values() if isinstance(raw, dict) else raw
            for v in vals:
                if "FINALIZADO" not in str(v.get("status", "")).upper():
                    continue
                m_lbl = _norm_txt(v.get("match", ""))
                lookup[m_lbl] = v
                if " vs " in m_lbl:
                    p1, p2 = m_lbl.split(" vs ", 1)
                    lookup[(p1.strip(), p2.strip())] = v
        except Exception:
            pass
    # Fallback CSV oficial 2627_*.csv para partidos completados fuera de cartelera_boxscores
    try:
        import glob, pandas as pd
        for csv_p in glob.glob(os.path.join(sa_dir, "data", "2627_*.csv")):
            df = pd.read_csv(csv_p, encoding="latin1")
            if "Date" not in df.columns or "FTHG" not in df.columns or "FTAG" not in df.columns:
                continue
            dt_col = pd.to_datetime(df["Date"], dayfirst=True, errors="coerce").dt.strftime("%Y%m%d")
            sub = df[(dt_col == date_str) & df["FTHG"].notna() & df["FTAG"].notna()]
            for _, r in sub.iterrows():
                hn = _norm_txt(r.get("HomeTeam", ""))
                an = _norm_txt(r.get("AwayTeam", ""))
                if (hn, an) in lookup:
                    continue
                bs_obj = {
                    "match": f"{r.get('HomeTeam')} vs {r.get('AwayTeam')}",
                    "status": "FINALIZADO (FT)",
                    "home_goals": int(r["FTHG"]),
                    "away_goals": int(r["FTAG"]),
                    "total_corners": (float(r["HC"]) + float(r["AC"])) if (pd.notna(r.get("HC")) and pd.notna(r.get("AC"))) else None,
                    "total_cards": (float(r.get("HY", 0)) + float(r.get("AY", 0)) + float(r.get("HR", 0)) + float(r.get("AR", 0))) if pd.notna(r.get("HY")) else None,
                    "home_sot": float(r["HST"]) if pd.notna(r.get("HST")) else None,
                    "away_sot": float(r["AST"]) if pd.notna(r.get("AST")) else None,
                    "total_shots": (float(r["HS"]) + float(r["AS"])) if (pd.notna(r.get("HS")) and pd.notna(r.get("AS"))) else None,
                }
                lookup[(hn, an)] = bs_obj
                lookup[f"{hn} vs {an}"] = bs_obj
    except Exception:
        pass
    return lookup


def grade_pending_predictions() -> Dict[str, int]:
    """Califica todas las predicciones congeladas pendientes cuyos partidos ya finalizaron."""
    preds = _load_jsonl(LEDGER_FILE)
    already_graded: Set[str] = {g["pred_id"] for g in _load_jsonl(GRADES_FILE) if "pred_id" in g}

    pending = [p for p in preds if p.get("pred_id") not in already_graded]
    if not pending:
        return {"graded": 0, "win": 0, "loss": 0, "void": 0, "still_pending": 0}

    # Cargar caches de resultados por (sport, date)
    soccer_cache: Dict[str, Dict[Any, Dict[str, Any]]] = {}
    nba_cache: Dict[str, Dict[str, Dict[str, Any]]] = {}
    nfl_cache: Dict[str, Dict[str, Dict[str, Any]]] = {}

    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    new_grades: List[Dict[str, Any]] = []
    counts = {"graded": 0, "win": 0, "loss": 0, "void": 0, "still_pending": 0}

    for p in pending:
        sp = str(p.get("sport", "")).lower()
        dt = str(p.get("date", ""))
        mid = str(p.get("match_id", ""))
        outcome: Optional[str] = None

        if sp == "soccer":
            if dt not in soccer_cache:
                soccer_cache[dt] = _load_soccer_results_for_date(dt)
            sc = soccer_cache[dt]
            bs = sc.get(_norm_txt(p.get("match", ""))) or sc.get((_norm_txt(p.get("home", "")), _norm_txt(p.get("away", ""))))
            outcome = _grade_soccer_item(p, bs) if bs else None
        elif sp == "nba":
            if dt not in nba_cache:
                path = os.path.join(ROOT_DIR, "nba_analyzer", "data", f"bball_schedule_{dt}.json")
                gm = {}
                if os.path.exists(path):
                    try:
                        for g in json.load(open(path, "r", encoding="utf-8")):
                            gm[str(g.get("id", g.get("match", "")))] = g
                            gm[_norm_txt(g.get("match", ""))] = g
                    except Exception:
                        pass
                nba_cache[dt] = gm
            g = nba_cache[dt].get(mid) or nba_cache[dt].get(_norm_txt(p.get("match", "")))
            outcome = _grade_nba_item(p, g) if g else None
        elif sp == "nfl":
            if dt not in nfl_cache:
                path = os.path.join(ROOT_DIR, "nfl_analyzer", "data", f"football_schedule_{dt}.json")
                gm = {}
                if os.path.exists(path):
                    try:
                        for g in json.load(open(path, "r", encoding="utf-8")):
                            gm[str(g.get("id", g.get("match", "")))] = g
                            gm[_norm_txt(g.get("match", ""))] = g
                    except Exception:
                        pass
                nfl_cache[dt] = gm
            g = nfl_cache[dt].get(mid) or nfl_cache[dt].get(_norm_txt(p.get("match", "")))
            outcome = _grade_nfl_item(p, g) if g else None

        if outcome is None:
            counts["still_pending"] += 1
            continue

        m_odd = p.get("market_odds")
        if m_odd is not None:
            if outcome == "WIN":
                pnl = round(float(m_odd) - 1.0, 4)
            elif outcome == "LOSS":
                pnl = -1.0
            else:
                pnl = 0.0
        else:
            pnl = None

        new_grades.append({
            "pred_id": p["pred_id"],
            "graded_at_utc": now_utc,
            "outcome": outcome,
            "pnl_real_odds": pnl,
        })
        counts["graded"] += 1
        counts[outcome.lower()] = counts.get(outcome.lower(), 0) + 1

    if new_grades:
        with open(GRADES_FILE, "a", encoding="utf-8") as f:
            for g in new_grades:
                f.write(json.dumps(g, ensure_ascii=False) + "\n")

    return counts
