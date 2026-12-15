"""
nfl_daily_tickets_engine.py - Generador de Boletos de Alto Rendimiento para Fútbol Americano (NFL y NCAAF).
Prioriza mercados con +ROI auditado (Recepciones, TDs de Pase, Hándicap Visita, Scrimmage, Moneyline)
y boletos cortos de 3 a 4 selecciones para evitar la erosión del vig compuesto.
"""
import os, sys
_dir = os.path.dirname(os.path.abspath(__file__))
if _dir not in sys.path:
    sys.path.insert(0, _dir)

from nfl_data_api import get_normalized_football_schedule
from nfl_math_models_engine import compute_full_nfl_game_data_engineering

_NFL_EXCLUDED_CATS = {"Total por Equipo", "Primera Mitad", "Primera Mitad Equipo", "Yardas Recepción", "Yardas Terrestres"}
_NFL_PROFITABLE_PRIORITY = [
    ("Recepciones",),
    ("Pases de Touchdown",),
    ("Hándicap / Spread",),
    ("Scrimmage YDS",),
    ("Moneyline",),
    ("Puntos Totales",),
]

def _score_nfl_opt(opt: dict) -> float:
    cat = str(opt.get("category", ""))
    st = str(opt.get("stat_type", ""))
    prob = float(opt.get("prob_num", 0.0))
    if opt.get("cal_enabled") is False:
        return -999.0
    bonus = 0.0
    if st == "wr_receptions": bonus += 11.0
    elif st == "qb_pass_tds": bonus += 10.8
    elif st == "spread_away": bonus += 9.3
    elif st == "scrimmage_yds": bonus += 7.0
    elif st == "spread_home": bonus += 2.6
    elif st == "moneyline_away": bonus += 5.0
    if cat in _NFL_EXCLUDED_CATS: bonus -= 20.0
    w = float(opt.get("cal_weight", 1.0))
    return (prob + bonus) * w

def get_daily_nfl_parlay(date_str: str = None, league_filter: str = "ALL") -> list:
    """Retorna boleto parlay optimizado de hasta 4 selecciones +ROI."""
    games = get_normalized_football_schedule(date_str, league_filter)
    cands = []
    for g_idx, g in enumerate(games):
        de = compute_full_nfl_game_data_engineering(g)
        all_opts = [opt for c in de.get("categories", []) for opt in c.get("options", [])]
        pref_kws = _NFL_PROFITABLE_PRIORITY[g_idx % len(_NFL_PROFITABLE_PRIORITY)]
        pool = [
            o for o in all_opts
            if o.get("category") not in _NFL_EXCLUDED_CATS
            and o.get("cal_enabled", True) is not False
            and 70.0 <= float(o.get("prob_num", 0.0)) <= 92.0
            and float(o.get("odds_num", 1.0)) >= 1.14
        ]
        pref = [o for o in pool if any(k in str(o.get("category", "")) for k in pref_kws)]
        chosen_pool = pref if pref else pool
        if not chosen_pool:
            bp = de.get("best_pick")
            if bp and float(bp.get("prob_num", 0.0)) >= 70.0:
                chosen_pool = [bp]
        if chosen_pool:
            chosen_pool.sort(key=_score_nfl_opt, reverse=True)
            bp = chosen_pool[0]
            pick_item = dict(bp)
            pick_item.update({
                "time": g.get("time_cdmx", "12:00"),
                "league": g.get("league", "NFL"),
                "match": g.get("match", ""),
                "prob": bp.get("prob_num", 80.0),
                "odds_str": bp.get("odds", "@1.25"),
                "venue": g.get("venue", "Estadio Oficial"),
                "_score": _score_nfl_opt(bp),
            })
            cands.append(pick_item)
    cands.sort(key=lambda x: x.get("_score", 0.0), reverse=True)
    picks = cands[:4]
    for i, p in enumerate(picks, 1):
        p["n"] = i
        p.pop("_score", None)
    return picks

def get_daily_nfl_conservative(date_str: str = None, league_filter: str = "ALL") -> list:
    all_p = get_daily_nfl_parlay(date_str, league_filter)
    return [p for p in all_p if p.get("prob", 0) >= 75.0][:3]

def get_daily_nfl_escalera_blocks(date_str: str = None, league_filter: str = "ALL") -> dict:
    games = get_normalized_football_schedule(date_str, league_filter)
    f1_picks, f2_picks, f3_picks = [], [], []
    for g in games:
        t = g.get("time_cdmx", "12:00")
        hh = int(t.split(":")[0]) if ":" in t else 12
        de = compute_full_nfl_game_data_engineering(g)
        all_opts = [opt for c in de.get("categories", []) for opt in c.get("options", [])]
        pool = [o for o in all_opts if o.get("category") not in _NFL_EXCLUDED_CATS and float(o.get("prob_num", 0.0)) >= 71.0]
        pool.sort(key=_score_nfl_opt, reverse=True)
        bp = pool[0] if pool else de.get("best_pick")
        if not bp:
            continue
        item = dict(bp)
        item.update({
            "time": t,
            "league": g.get("league", "NFL"),
            "match": g.get("match", ""),
            "prob": bp.get("prob_num", 80.0),
            "odds_str": bp.get("odds", "@1.25"),
            "venue": g.get("venue", "Estadio Oficial"),
        })
        if hh < 15 and len(f1_picks) < 2:
            item["phase"] = "F1 (Turno Mediodía)"
            f1_picks.append(item)
        elif 15 <= hh < 19 and len(f2_picks) < 2:
            item["phase"] = "F2 (Turno Tarde)"
            f2_picks.append(item)
        elif hh >= 19 and len(f3_picks) < 2:
            item["phase"] = "F3 (Horario Estelar / Prime Time)"
            f3_picks.append(item)
    return {"fase1": f1_picks, "fase2": f2_picks, "fase3": f3_picks, "total_picks": len(f1_picks) + len(f2_picks) + len(f3_picks)}
