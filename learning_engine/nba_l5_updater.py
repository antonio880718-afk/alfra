"""
nba_l5_updater.py - Actualiza promedios reales de Últimos 5 partidos (L5) y desviación estándar
empírica real en espn_2026_bball_rosters.json desde ESPN Athlete GameLogs.
"""
import os
import json
import math
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROSTERS_FILE = os.path.join(ROOT_DIR, "nba_analyzer", "data", "espn_2026_bball_rosters.json")
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124.0.0.0 Safari/537.36"}


def _fetch_json(url: str, timeout: int = 8) -> Optional[dict]:
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


def _norm_name(s: str) -> str:
    return " ".join(str(s or "").lower().replace(".", "").replace("'", "").split())


def _fetch_team_roster_ids(tid: int) -> List[Tuple[str, str]]:
    data = _fetch_json(f"https://site.web.api.espn.com/apis/site/v2/sports/basketball/nba/teams/{tid}/roster")
    if not data:
        return []
    out = []
    for ath in (data.get("athletes") or []):
        aid = str(ath.get("id", "")).strip()
        nm = str(ath.get("displayName", "")).strip()
        if aid and nm:
            out.append((_norm_name(nm), aid))
    return out


def _parse_made(val: Any) -> float:
    try:
        s = str(val or "0")
        if "-" in s:
            return float(s.split("-", 1)[0])
        return float(s)
    except Exception:
        return 0.0


def _parse_float(val: Any) -> float:
    try:
        return float(val or 0.0)
    except Exception:
        return 0.0


def _fetch_player_l5_and_stds(aid: str) -> Optional[Dict[str, float]]:
    data = _fetch_json(f"https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{aid}/gamelog")
    if not data:
        return None
    names = data.get("names") or []
    if not names:
        return None
    idx = {n: i for i, n in enumerate(names)}
    pts_i = idx.get("points")
    reb_i = idx.get("totalRebounds")
    ast_i = idx.get("assists")
    stl_i = idx.get("steals")
    blk_i = idx.get("blocks")
    t3_i = idx.get("threePointFieldGoalsMade-threePointFieldGoalsAttempted")
    min_i = idx.get("minutes")
    if pts_i is None or reb_i is None or ast_i is None:
        return None

    games_stats: List[Dict[str, float]] = []
    for st_grp in (data.get("seasonTypes") or []):
        for cat in (st_grp.get("categories") or []):
            for ev in (cat.get("events") or []):
                st = ev.get("stats") or []
                if len(st) <= max(pts_i, reb_i, ast_i):
                    continue
                mins = _parse_float(st[min_i]) if min_i is not None and min_i < len(st) else 15.0
                if mins <= 0.0:
                    continue
                p_v = _parse_float(st[pts_i])
                r_v = _parse_float(st[reb_i])
                a_v = _parse_float(st[ast_i])
                stl_v = _parse_float(st[stl_i]) if stl_i is not None and stl_i < len(st) else 0.0
                blk_v = _parse_float(st[blk_i]) if blk_i is not None and blk_i < len(st) else 0.0
                t3_v = _parse_made(st[t3_i]) if t3_i is not None and t3_i < len(st) else 0.0
                games_stats.append({
                    "pts": p_v,
                    "reb": r_v,
                    "ast": a_v,
                    "threes": t3_v,
                    "stl": stl_v,
                    "blk": blk_v,
                    "pra": p_v + r_v + a_v,
                    "stocks": stl_v + blk_v,
                })

    if len(games_stats) < 3:
        return None

    l5 = games_stats[:5]
    arr = {k: np.array([g[k] for g in games_stats], dtype=float) for k in ("pts", "reb", "ast", "threes", "pra", "stocks")}
    dd = 1 if len(games_stats) > 1 else 0
    return {
        "l5_pts": round(float(np.mean([g["pts"] for g in l5])), 1),
        "l5_reb": round(float(np.mean([g["reb"] for g in l5])), 1),
        "l5_ast": round(float(np.mean([g["ast"] for g in l5])), 1),
        "l5_threes": round(float(np.mean([g["threes"] for g in l5])), 1),
        "pts_std": round(max(3.5, float(np.std(arr["pts"], ddof=dd))), 2),
        "reb_std": round(max(1.5, float(np.std(arr["reb"], ddof=dd))), 2),
        "ast_std": round(max(1.3, float(np.std(arr["ast"], ddof=dd))), 2),
        "threes_std": round(max(0.85, float(np.std(arr["threes"], ddof=dd))), 2),
        "pra_std": round(max(4.5, float(np.std(arr["pra"], ddof=dd))), 2),
        "stocks_std": round(max(0.75, float(np.std(arr["stocks"], ddof=dd))), 2),
        "l5_gp": len(games_stats),
    }


def update_nba_l5_rosters() -> Dict[str, int]:
    """Actualiza espn_2026_bball_rosters.json con verdaderos L5 y stds reales."""
    if not os.path.exists(ROSTERS_FILE):
        return {"total": 0, "updated": 0, "distinct_l5": 0}
    with open(ROSTERS_FILE, "r", encoding="utf-8") as f:
        rosters = json.load(f)

    # Mapear nombre -> athlete_id desde los 30 equipos NBA (ids 1..30)
    name_to_id: Dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=10) as ex:
        for pairs in ex.map(_fetch_team_roster_ids, range(1, 31)):
            for nm, aid in pairs:
                name_to_id[nm] = aid

    players_to_fetch: List[Tuple[str, int, str]] = []
    for tm, plist in rosters.items():
        for idx_p, p in enumerate(plist):
            nm = _norm_name(p.get("name", ""))
            aid = name_to_id.get(nm)
            if aid:
                players_to_fetch.append((tm, idx_p, aid))

    updated = 0
    distinct = 0
    total = sum(len(v) for v in rosters.values())

    def _task(item: Tuple[str, int, str]):
        tm, idx_p, aid = item
        return tm, idx_p, _fetch_player_l5_and_stds(aid)

    with ThreadPoolExecutor(max_workers=12) as ex:
        for tm, idx_p, stats in ex.map(_task, players_to_fetch):
            if not stats:
                continue
            p = rosters[tm][idx_p]
            for k in ("l5_pts", "l5_reb", "l5_ast", "l5_threes", "pts_std", "reb_std", "ast_std", "threes_std", "pra_std", "stocks_std"):
                p[k] = stats[k]
            gp_txt = p.get("gp", stats["l5_gp"])
            min_txt = int(round(float(p.get("min", 28))))
            p["role"] = f"Titular ESPN ({gp_txt} PJ, {min_txt}m | L5: {stats['l5_pts']:.1f} PPG)"
            updated += 1
            if abs(float(p["l5_pts"]) - float(p.get("pts", 0.0))) > 0.05:
                distinct += 1

    with open(ROSTERS_FILE, "w", encoding="utf-8") as f:
        json.dump(rosters, f, ensure_ascii=False, indent=2)

    return {"total": total, "updated": updated, "distinct_l5": distinct}
