"""
nba_daily_tickets_engine.py - Generador de Boletos de Alto Rendimiento para Baloncesto (NBA y NCAAB).
Prioriza mercados con +ROI auditado (Rebotes, Asistencias, Hándicap Visita, Triples, Moneyline, Totales >=72%)
y boletos cortos de 3 a 4 selecciones para minimizar el vig acumulado.
"""
import os, sys
_dir = os.path.dirname(os.path.abspath(__file__))
if _dir not in sys.path:
    sys.path.insert(0, _dir)

from nba_data_api import get_normalized_bball_schedule
from nba_math_models_engine import compute_full_nba_game_data_engineering

_NBA_EXCLUDED_CATS = {"Total por Equipo", "Primera Mitad", "Primera Mitad Equipo", "Combo P+R", "Combo P+A", "Defensa Stocks", "Doble-Doble"}
_NBA_PROFITABLE_PRIORITY = [
    ("Rebotes Jugador",),
    ("Asistencias Jugador",),
    ("Hándicap / Spread",),
    ("Triples (3PM)",),
    ("Moneyline",),
    ("Puntos Totales",),
]

def _score_nba_opt(opt: dict, game: dict) -> float:
    cat = str(opt.get("category", ""))
    st = str(opt.get("stat_type", ""))
    prob = float(opt.get("prob_num", 0.0))
    if opt.get("cal_enabled") is False:
        return -999.0
    bonus = 0.0
    if st == "player_reb": bonus += 9.5
    elif st == "spread_away": bonus += 6.8
    elif st == "player_ast": bonus += 5.3
    elif st == "player_threes": bonus += 1.5
    elif st == "moneyline_home": bonus += 1.0
    elif st == "total_points" and prob >= 73.0: bonus += 0.5
    if cat in _NBA_EXCLUDED_CATS: bonus -= 18.0
    w = float(opt.get("cal_weight", 1.0))
    return (prob + bonus) * w

def get_daily_nba_parlay(date_str: str = None, league_filter: str = "ALL") -> list:
    """Retorna boleto parlay optimizado de hasta 4 selecciones +ROI con justificación completa."""
    games = get_normalized_bball_schedule(date_str, league_filter)
    cands = []
    for g_idx, g in enumerate(games):
        de = compute_full_nba_game_data_engineering(g)
        all_opts = [opt for c in de.get("categories", []) for opt in c.get("options", [])]
        pref_kws = _NBA_PROFITABLE_PRIORITY[g_idx % len(_NBA_PROFITABLE_PRIORITY)]
        pool = [
            o for o in all_opts
            if o.get("category") not in _NBA_EXCLUDED_CATS
            and o.get("cal_enabled", True) is not False
            and 71.0 <= float(o.get("prob_num", 0.0)) <= 90.0
            and float(o.get("odds_num", 1.0)) >= 1.15
        ]
        pref = [o for o in pool if any(k in str(o.get("category", "")) for k in pref_kws)]
        chosen_pool = pref if pref else pool
        if not chosen_pool:
            bp = de.get("best_pick")
            if bp and float(bp.get("prob_num", 0.0)) >= 70.0:
                chosen_pool = [bp]
        if chosen_pool:
            chosen_pool.sort(key=lambda x: _score_nba_opt(x, g), reverse=True)
            bp = chosen_pool[0]
            pick_item = dict(bp)
            pick_item.update({
                "time": g.get("time_cdmx", "18:00"),
                "league": g.get("league", "NBA"),
                "match": g.get("match", ""),
                "prob": bp.get("prob_num", 80.0),
                "odds_str": bp.get("odds", "@1.25"),
                "venue": g.get("venue", "Arena Oficial"),
                "_score": _score_nba_opt(bp, g),
            })
            cands.append(pick_item)
    cands.sort(key=lambda x: x.get("_score", 0.0), reverse=True)
    picks = cands[:4]
    for i, p in enumerate(picks, 1):
        p["n"] = i
        p.pop("_score", None)
    return picks

def get_daily_nba_conservative(date_str: str = None, league_filter: str = "ALL") -> list:
    """Boleto corto de máxima certeza (3 selecciones +ROI)."""
    all_p = get_daily_nba_parlay(date_str, league_filter)
    return [p for p in all_p if p.get("prob", 0) >= 74.0][:3]

def get_daily_nba_escalera_blocks(date_str: str = None, league_filter: str = "ALL") -> dict:
    games = get_normalized_bball_schedule(date_str, league_filter)
    f1_picks, f2_picks, f3_picks = [], [], []
    for g in games:
        t = g.get("time_cdmx", "18:00")
        hh = int(t.split(":")[0]) if ":" in t else 18
        de = compute_full_nba_game_data_engineering(g)
        all_opts = [opt for c in de.get("categories", []) for opt in c.get("options", [])]
        pool = [o for o in all_opts if o.get("category") not in _NBA_EXCLUDED_CATS and float(o.get("prob_num", 0.0)) >= 72.0]
        pool.sort(key=lambda x: _score_nba_opt(x, g), reverse=True)
        bp = pool[0] if pool else de.get("best_pick")
        if not bp:
            continue
        item = dict(bp)
        item.update({
            "time": t,
            "league": g.get("league", "NBA"),
            "match": g.get("match", ""),
            "prob": bp.get("prob_num", 80.0),
            "odds_str": bp.get("odds", "@1.25"),
            "venue": g.get("venue", "Arena Oficial"),
        })
        if hh < 19 and len(f1_picks) < 2:
            item["phase"] = "F1 (Turno Temprano)"
            f1_picks.append(item)
        elif 19 <= hh < 21 and len(f2_picks) < 2:
            item["phase"] = "F2 (Turno Central)"
            f2_picks.append(item)
        elif hh >= 21 and len(f3_picks) < 2:
            item["phase"] = "F3 (Costa Oeste)"
            f3_picks.append(item)
    return {"fase1": f1_picks, "fase2": f2_picks, "fase3": f3_picks, "total_picks": len(f1_picks) + len(f2_picks) + len(f3_picks)}
