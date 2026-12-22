"""
ledger.py - Registro inmutable (append-only) de predicciones congeladas antes del partido,
con snapshot de features pre-partido y cuotas reales externas (Football-Data / PickCenter / TheOddsAPI).
"""
import os
import sys
import json
import re
import math
import urllib.request
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Set

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
os.makedirs(DATA_DIR, exist_ok=True)
LEDGER_FILE = os.path.join(DATA_DIR, "predictions_ledger.jsonl")

CDMX_TZ = timezone(timedelta(hours=-6))

SOCCER_TRACKED_MARKETS = [
    ("home_win", "Gana Local (1)", "WIN", 0.0),
    ("draw", "Empate (X)", "DRAW", 0.0),
    ("away_win", "Gana Visita (2)", "WIN", 0.0),
    ("dc_1x", "Doble Oportunidad 1X", "WIN", 0.0),
    ("dc_x2", "Doble Oportunidad X2", "WIN", 0.0),
    ("over_15", "Over 1.5 Goles", "OVER", 1.5),
    ("over_25", "Over 2.5 Goles", "OVER", 2.5),
    ("under_25", "Under 2.5 Goles", "UNDER", 2.5),
    ("under_35", "Under 3.5 Goles", "UNDER", 3.5),
    ("btts_yes", "Ambos Equipos Anotan: Sí", "YES", 0.5),
    ("btts_no", "Ambos Equipos Anotan: No", "NO", 0.5),
    ("corners_over85", "Over 8.5 Córners", "OVER", 8.5),
    ("corners_over95", "Over 9.5 Córners", "OVER", 9.5),
    ("cards_over35", "Over 3.5 Tarjetas", "OVER", 3.5),
    ("sot_over75", "Over 7.5 Tiros al Arco", "OVER", 7.5),
    ("shots_over225", "Over 22.5 Remates Totales", "OVER", 22.5),
]


def _slug(x: Any) -> str:
    return re.sub(r"[^a-z0-9_.+-]+", "_", str(x or "").lower().strip()).strip("_")


def make_pred_id(
    date_str: str,
    sport: str,
    match_id: str,
    market_key: str,
    line: float,
    direction: str,
    player: str = "",
) -> str:
    return "|".join([
        str(date_str).strip(),
        _slug(sport),
        _slug(match_id),
        _slug(market_key),
        f"{float(line):.2f}",
        _slug(direction),
        _slug(player),
    ])


def _load_existing_pred_ids() -> Set[str]:
    ids: Set[str] = set()
    if not os.path.exists(LEDGER_FILE):
        return ids
    with open(LEDGER_FILE, "r", encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                obj = json.loads(ln)
                if "pred_id" in obj:
                    ids.add(obj["pred_id"])
            except Exception:
                pass
    return ids


def _american_to_dec(us_val: Any) -> Optional[float]:
    try:
        v = float(us_val)
        if v == 0 or abs(v) > 50000:
            return None
        if v >= 100:
            return round(1.0 + v / 100.0, 3)
        if v <= -100:
            return round(1.0 + 100.0 / abs(v), 3)
        return None
    except Exception:
        return None


def _extract_bball_fball_pickcenter_odds(summary_path: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if not os.path.exists(summary_path):
        return out
    try:
        with open(summary_path, "r", encoding="utf-8") as f:
            s = json.load(f)
        for p0 in (s.get("pickcenter") or []):
            ht = (p0.get("homeTeamOdds") or {})
            at = (p0.get("awayTeamOdds") or {})
            ml_h = _american_to_dec(ht.get("moneyLine"))
            ml_a = _american_to_dec(at.get("moneyLine"))
            if ml_h and "moneyline_home" not in out: out["moneyline_home"] = ml_h
            if ml_a and "moneyline_away" not in out: out["moneyline_away"] = ml_a
            if p0.get("spread") is not None and "spread_line" not in out:
                out["spread_line"] = float(p0["spread"])
            sh_o = _american_to_dec(ht.get("spreadOdds"))
            sa_o = _american_to_dec(at.get("spreadOdds"))
            if sh_o and "spread_home_odds" not in out: out["spread_home_odds"] = sh_o
            if sa_o and "spread_away_odds" not in out: out["spread_away_odds"] = sa_o
            if p0.get("overUnder") is not None and "ou_line" not in out:
                out["ou_line"] = float(p0["overUnder"])
            oo = _american_to_dec(p0.get("overOdds"))
            uo = _american_to_dec(p0.get("underOdds"))
            if oo and "over_odds" not in out: out["over_odds"] = oo
            if uo and "under_odds" not in out: out["under_odds"] = uo
            if out and "provider" not in out:
                out["provider"] = (p0.get("provider") or {}).get("name", "ESPN PickCenter")
    except Exception:
        pass
    return out


def _fetch_the_odds_api_props(sport_key: str) -> Dict[str, float]:
    """Opcional: consulta The Odds API si existe ODDS_API_KEY en el entorno."""
    api_key = os.environ.get("ODDS_API_KEY", "").strip()
    if not api_key:
        return {}
    out: Dict[str, float] = {}
    try:
        url = (
            f"https://api.the-odds-api.com/v4/sports/{sport_key}/odds/"
            f"?apiKey={api_key}&regions=us&markets=h2h,spreads,totals&oddsFormat=decimal"
        )
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as r:
            events = json.loads(r.read().decode("utf-8"))
        for ev in (events or []):
            h = str(ev.get("home_team", "")).lower().strip()
            a = str(ev.get("away_team", "")).lower().strip()
            for bm in (ev.get("bookmakers") or [])[:1]:
                for mk in (bm.get("markets") or []):
                    mkey = mk.get("key")
                    for oc in (mk.get("outcomes") or []):
                        onm = str(oc.get("name", "")).lower().strip()
                        pr = oc.get("price")
                        pt = oc.get("point")
                        if pr:
                            out[f"{h}|{a}|{mkey}|{onm}|{pt}"] = float(pr)
    except Exception:
        pass
    return out


def _match_real_game_odds(pc_odds: Dict[str, Any], st: str, thr: float, direc: str) -> Optional[float]:
    if not pc_odds:
        return None
    if st == "moneyline_home":
        return pc_odds.get("moneyline_home")
    if st == "moneyline_away":
        return pc_odds.get("moneyline_away")
    if st == "spread_home" and "spread_line" in pc_odds and abs(thr - float(pc_odds["spread_line"])) <= 0.55:
        return pc_odds.get("spread_home_odds")
    if st == "spread_away" and "spread_line" in pc_odds and abs(thr - (-float(pc_odds["spread_line"]))) <= 0.55:
        return pc_odds.get("spread_away_odds")
    if st == "total_points" and "ou_line" in pc_odds and abs(thr - float(pc_odds["ou_line"])) <= 0.55:
        return pc_odds.get("over_odds") if direc == "OVER" else pc_odds.get("under_odds")
    return None


def _append_rows(rows: List[Dict[str, Any]]) -> int:
    if not rows:
        return 0
    with open(LEDGER_FILE, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return len(rows)


def _logit_s(p: float) -> float:
    p = min(0.995, max(0.005, float(p)))
    return math.log(p / (1.0 - p))


def freeze_daily_predictions(date_str: Optional[str] = None) -> Dict[str, int]:
    """
    Congela de forma inmutable todas las predicciones previas al inicio del juego para `date_str`.
    Solo agrega registros nuevos (`pred_id` no existente). Nunca modifica ni sobrescribe los ya congelados.
    """
    if not date_str:
        date_str = datetime.now(CDMX_TZ).strftime("%Y%m%d")

    existing_ids = _load_existing_pred_ids()
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    new_rows: List[Dict[str, Any]] = []
    counts = {"soccer": 0, "nba": 0, "nfl": 0}

    # Opcional The Odds API si el usuario configuró ODDS_API_KEY
    _ = _fetch_the_odds_api_props("basketball_nba") if os.environ.get("ODDS_API_KEY") else {}

    # 1. FÚTBOL
    sa_dir = os.path.join(ROOT_DIR, "sports_analyzer")
    if sa_dir not in sys.path:
        sys.path.insert(0, sa_dir)
    cal_path = os.path.join(sa_dir, "data", f"live_calendar_{date_str}.json")
    if os.path.exists(cal_path):
        try:
            with open(cal_path, "r", encoding="utf-8") as f:
                soccer_matches = json.load(f)
            import soccer_quant_model as sqm
            from hourly_slots_engine import get_team_exact_profile
            from referee_and_injuries_engine import get_referee_for_match, compute_card_expectations
            from learning_engine.weather_engine import get_match_weather

            for m in soccer_matches:
                if m.get("espn_state") == "post":
                    continue
                h = m.get("home", "")
                a = m.get("away", "")
                code = str(m.get("code", "")).lower()
                eid = str(m.get("id", f"{h}_{a}"))
                ph = get_team_exact_profile(h, code)
                pa = get_team_exact_profile(a, code)
                ref_info = get_referee_for_match(h, a, code)
                ref_data = compute_card_expectations(h, a, ph["fouls_avg"], pa["fouls_avg"], ref_info)
                ref_avg = float(ref_data.get("referee_cards_avg", 4.15))

                v_city = str(m.get("venue_city") or "").strip()
                t_c = str(m.get("time_cdmx", "15:00"))
                hr_l = int(t_c.split(":")[0]) if ":" in t_c else 15
                w_soc = get_match_weather(v_city, date_str, hour_local=hr_l, is_dome=False)

                prev_skip = os.environ.get("_ALFRA_SKIP_CAL")
                try:
                    os.environ["_ALFRA_SKIP_CAL"] = "1"
                    raw_d = sqm.compute_hybrid_match_distributions(h, a, code, ph=ph, pa=pa, ref_cards_avg=ref_avg, weather=w_soc)
                    os.environ.pop("_ALFRA_SKIP_CAL", None)
                    cal_d = sqm.compute_hybrid_match_distributions(h, a, code, ph=ph, pa=pa, ref_cards_avg=ref_avg, weather=w_soc)
                finally:
                    if prev_skip is None:
                        os.environ.pop("_ALFRA_SKIP_CAL", None)
                    else:
                        os.environ["_ALFRA_SKIP_CAL"] = prev_skip

                if not cal_d.get("available"):
                    continue

                cid_h, h_csv = sqm.find_team_league(h, code)
                cid_a, a_csv = sqm.find_team_league(a, code)
                real_odds = sqm._fd_fixture_odds(cid_h, h_csv, a_csv) if (cid_h and cid_h == cid_a) else {}
                if not real_odds and eid:
                    summ = sqm.espn_summary(eid, code or "all", ttl=7200)
                    if summ:
                        real_odds = sqm._espn_odds(summ)

                raw_probs = raw_d.get("probs") or {}
                cal_probs = cal_d.get("probs") or {}
                odds_src = real_odds.get("_src") if real_odds else None

                lh, la = float(cal_d.get("lam_home", 1.4)), float(cal_d.get("lam_away", 1.1))
                rd = cal_d.get("rest_days") or {}
                rh, ra = rd.get("home"), rd.get("away")
                rest_diff = max(-4.0, min(4.0, float(rh - ra))) / 4.0 if (rh is not None and ra is not None) else 0.0
                base_feats = {
                    "rest_diff": round(rest_diff, 3),
                    "lam_diff_abs": round(abs(lh - la) / 2.0, 3),
                    "lam_tot_c": round((lh + la - 2.65), 3),
                    "mkt_edge": 0.0,
                }

                for mk, lbl, direc, line_v in SOCCER_TRACKED_MARKETS:
                    if mk not in cal_probs:
                        continue
                    pc = round(float(cal_probs[mk]) / 100.0, 4)
                    pr = round(float(raw_probs.get(mk, cal_probs[mk])) / 100.0, 4)
                    if pc < 0.50:
                        continue
                    m_odd = None
                    if mk == "home_win" and "H" in real_odds: m_odd = float(real_odds["H"])
                    elif mk == "draw" and "D" in real_odds: m_odd = float(real_odds["D"])
                    elif mk == "away_win" and "A" in real_odds: m_odd = float(real_odds["A"])
                    elif mk == "over_25" and "O2.5" in real_odds: m_odd = float(real_odds["O2.5"])
                    elif mk == "under_25" and "U2.5" in real_odds: m_odd = float(real_odds["U2.5"])

                    f_row = dict(base_feats)
                    if m_odd and m_odd > 1.02:
                        f_row["mkt_edge"] = round(_logit_s(min(0.95, 1.0 / m_odd)) - _logit_s(pr), 3)

                    pid = make_pred_id(date_str, "soccer", eid, mk, line_v, direc, "")
                    if pid in existing_ids:
                        continue
                    existing_ids.add(pid)
                    new_rows.append({
                        "pred_id": pid,
                        "frozen_at_utc": now_utc,
                        "date": date_str,
                        "sport": "soccer",
                        "league": m.get("league", code),
                        "match_id": eid,
                        "match": f"{h} vs {a}",
                        "home": h,
                        "away": a,
                        "market_key": mk,
                        "pick": lbl,
                        "line": line_v,
                        "direction": direc,
                        "player": "",
                        "raw_prob": pr,
                        "cal_prob": pc,
                        "market_odds": m_odd,
                        "odds_source": odds_src if m_odd else None,
                        "features": f_row,
                        "source": "live_frozen",
                    })
                    counts["soccer"] += 1
        except Exception as e:
            print(f"[ledger] Error freezing soccer {date_str}: {e}")

    # 2. NBA / NCAAB
    nba_dir = os.path.join(ROOT_DIR, "nba_analyzer")
    if nba_dir not in sys.path:
        sys.path.insert(0, nba_dir)
    nba_sched = os.path.join(nba_dir, "data", f"bball_schedule_{date_str}.json")
    if os.path.exists(nba_sched):
        try:
            with open(nba_sched, "r", encoding="utf-8") as f:
                nba_games = json.load(f)
            from nba_math_models_engine import compute_full_nba_game_data_engineering

            for g in nba_games:
                if g.get("status") == "FINALIZADO":
                    continue
                eid = str(g.get("id", g.get("match", "")))
                lg_slug = "nba" if g.get("league") == "NBA" else "mens-college-basketball"
                pc_odds = dict(g.get("real_odds") or {})
                if not pc_odds:
                    pc_odds = _extract_bball_fball_pickcenter_odds(
                        os.path.join(nba_dir, "data", "summary_cache", f"{lg_slug}_{eid}.json")
                    )
                eng = compute_full_nba_game_data_engineering(g)
                f_snap = eng.get("features") or {}
                for c in eng.get("categories", []):
                    for opt in c.get("options", []):
                        pc = round(float(opt.get("prob_num", 0.0)) / 100.0, 4)
                        if pc < 0.55:
                            continue
                        pr = round(float(opt.get("raw_prob_num", opt.get("prob_num", 0.0))) / 100.0, 4)
                        st = str(opt.get("stat_type", ""))
                        thr = float(opt.get("threshold", 0.0))
                        direc = str(opt.get("direction", "OVER"))
                        pl = str(opt.get("player", "") or "").strip()
                        if pl and pl.lower().startswith(("líder ", "lider ", "qb ", "rb ", "wr ")):
                            continue

                        m_odd = _match_real_game_odds(pc_odds, st, thr, direc)
                        pid = make_pred_id(date_str, "nba", eid, st, thr, direc, pl)
                        if pid in existing_ids:
                            continue
                        existing_ids.add(pid)
                        new_rows.append({
                            "pred_id": pid,
                            "frozen_at_utc": now_utc,
                            "date": date_str,
                            "sport": "nba",
                            "league": g.get("league", "NBA"),
                            "match_id": eid,
                            "match": g.get("match", ""),
                            "home": g.get("home", ""),
                            "away": g.get("away", ""),
                            "market_key": st,
                            "pick": opt.get("pick", ""),
                            "line": thr,
                            "direction": direc,
                            "player": pl,
                            "raw_prob": pr,
                            "cal_prob": pc,
                            "market_odds": m_odd,
                            "odds_source": pc_odds.get("provider") if m_odd else None,
                            "features": f_snap,
                            "source": "live_frozen",
                        })
                        counts["nba"] += 1
        except Exception as e:
            print(f"[ledger] Error freezing nba {date_str}: {e}")

    # 3. NFL / NCAAF
    nfl_dir = os.path.join(ROOT_DIR, "nfl_analyzer")
    if nfl_dir not in sys.path:
        sys.path.insert(0, nfl_dir)
    nfl_sched = os.path.join(nfl_dir, "data", f"football_schedule_{date_str}.json")
    if os.path.exists(nfl_sched):
        try:
            with open(nfl_sched, "r", encoding="utf-8") as f:
                nfl_games = json.load(f)
            from nfl_math_models_engine import compute_full_nfl_game_data_engineering

            for g in nfl_games:
                if g.get("status") == "FINALIZADO":
                    continue
                eid = str(g.get("id", g.get("match", "")))
                lg_slug = "nfl" if g.get("league") == "NFL" else "college-football"
                pc_odds = dict(g.get("real_odds") or {})
                if not pc_odds:
                    pc_odds = _extract_bball_fball_pickcenter_odds(
                        os.path.join(nfl_dir, "data", "summary_cache", f"{lg_slug}_{eid}.json")
                    )
                eng = compute_full_nfl_game_data_engineering(g)
                f_snap = eng.get("features") or {}
                for c in eng.get("categories", []):
                    for opt in c.get("options", []):
                        pc = round(float(opt.get("prob_num", 0.0)) / 100.0, 4)
                        if pc < 0.55:
                            continue
                        pr = round(float(opt.get("raw_prob_num", opt.get("prob_num", 0.0))) / 100.0, 4)
                        st = str(opt.get("stat_type", ""))
                        thr = float(opt.get("threshold", 0.0))
                        direc = str(opt.get("direction", "OVER"))
                        pl = str(opt.get("player", "") or "").strip()
                        if pl and pl.lower().startswith(("líder ", "lider ", "qb ", "rb ", "wr ")):
                            continue

                        m_odd = _match_real_game_odds(pc_odds, st, thr, direc)
                        pid = make_pred_id(date_str, "nfl", eid, st, thr, direc, pl)
                        if pid in existing_ids:
                            continue
                        existing_ids.add(pid)
                        new_rows.append({
                            "pred_id": pid,
                            "frozen_at_utc": now_utc,
                            "date": date_str,
                            "sport": "nfl",
                            "league": g.get("league", "NFL"),
                            "match_id": eid,
                            "match": g.get("match", ""),
                            "home": g.get("home", ""),
                            "away": g.get("away", ""),
                            "market_key": st,
                            "pick": opt.get("pick", ""),
                            "line": thr,
                            "direction": direc,
                            "player": pl,
                            "raw_prob": pr,
                            "cal_prob": pc,
                            "market_odds": m_odd,
                            "odds_source": pc_odds.get("provider") if m_odd else None,
                            "features": f_snap,
                            "source": "live_frozen",
                        })
                        counts["nfl"] += 1
        except Exception as e:
            print(f"[ledger] Error freezing nfl {date_str}: {e}")

    _append_rows(new_rows)
    return counts
