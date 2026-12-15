# -*- coding: utf-8 -*-
"""
live_nba_audit_sync.py - Sincronizador en Vivo de Marcadores, Parciales (1H/Q) y Boxscores ESPN para NBA y NCAAB.
"""
import os
import re
import json
import urllib.request
from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor

CDMX_TZ = timezone(timedelta(hours=-6))
DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
os.makedirs(DATA_DIR, exist_ok=True)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

LEAGUE_CONFIGS = {
    "NBA": {
        "scoreboard": "https://site.web.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard",
        "sport": "basketball",
        "league": "nba"
    },
    "NCAAB": {
        "scoreboard": "https://site.web.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/scoreboard",
        "sport": "basketball",
        "league": "mens-college-basketball"
    }
}


def fetch_espn_summary(event_id: str, sport: str, league: str) -> dict:
    url = f"https://site.web.api.espn.com/apis/site/v2/sports/{sport}/{league}/summary?event={event_id}"
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return {}


def _to_float(val, default=0.0) -> float:
    try:
        return float(str(val).strip())
    except Exception:
        return default


def _parse_linescores(comp_entry: dict) -> tuple:
    """Extrae Q1 y 1H (Q1+Q2 o H1) desde competitor['linescores']."""
    ls = comp_entry.get("linescores", []) or []
    vals = []
    for item in ls:
        v = item.get("value")
        if v is None:
            v = item.get("displayValue")
        if v is not None:
            vals.append(int(round(_to_float(v, 0.0))))
    if len(vals) >= 2:
        q1 = vals[0]
        # En NBA son 4 cuartos (1H = Q1+Q2); en NCAAB son 2 mitades (1H = vals[0])
        if len(vals) == 2:
            return q1, vals[0], True
        return q1, vals[0] + vals[1], True
    if len(vals) == 1:
        return vals[0], vals[0], True
    return None, None, False


def _extract_scoreboard_bball_stars(comp_entry: dict, team_name: str) -> list:
    """Extrae promedios reales de temporada desde competitor['leaders'] del scoreboard."""
    by_name = {}
    for cat in comp_entry.get("leaders", []) or []:
        c_name = cat.get("name", "").lower()
        for ldr in (cat.get("leaders", []) or [])[:2]:
            ath = ldr.get("athlete", {})
            p_name = ath.get("displayName", "").strip()
            if not p_name:
                continue
            key = p_name.lower()
            pos = ath.get("position", {}).get("abbreviation", "G/F") or "G/F"
            jersey = str(ath.get("jersey", "0") or "0")
            entry = by_name.setdefault(key, {
                "name": p_name,
                "team": team_name,
                "pos": pos,
                "jersey": jersey,
                "pts": 0.0,
                "reb": 0.0,
                "ast": 0.0,
                "stl": 0.0,
                "blk": 0.0,
                "threes": 0.0,
                "pra": 0.0,
                "role": f"Líder oficial {team_name}"
            })
            dval = str(ldr.get("displayValue", ""))
            val = _to_float(ldr.get("value", dval.split()[0].replace(",", "") if dval else 0.0), 0.0)
            if "point" in c_name:
                entry["pts"] = max(entry["pts"], val)
            elif "rebound" in c_name:
                entry["reb"] = max(entry["reb"], val)
            elif "assist" in c_name:
                entry["ast"] = max(entry["ast"], val)
            elif "rating" in c_name and dval:
                for m_val, m_tag in re.findall(r"(\d+(?:\.\d+)?)\s*(PPG|RPG|APG|SPG|BPG)", dval.upper()):
                    num = float(m_val)
                    if m_tag == "PPG":
                        entry["pts"] = max(entry["pts"], num)
                    elif m_tag == "RPG":
                        entry["reb"] = max(entry["reb"], num)
                    elif m_tag == "APG":
                        entry["ast"] = max(entry["ast"], num)
                    elif m_tag == "SPG":
                        entry["stl"] = max(entry["stl"], num)
                    elif m_tag == "BPG":
                        entry["blk"] = max(entry["blk"], num)

    out = []
    for st_item in by_name.values():
        if st_item["pts"] <= 0:
            st_item["pts"] = 12.5
        if st_item["reb"] <= 0:
            st_item["reb"] = 3.8
        if st_item["ast"] <= 0:
            st_item["ast"] = 2.8
        if st_item["stl"] <= 0:
            st_item["stl"] = 0.8
        if st_item["blk"] <= 0:
            st_item["blk"] = 0.4
        if st_item["threes"] <= 0:
            st_item["threes"] = round(max(0.4, st_item["pts"] * 0.11), 1)
        st_item["pra"] = round(st_item["pts"] + st_item["reb"] + st_item["ast"], 1)
        st_item["role"] = f"Líder ESPN ({st_item['pts']:.1f} PPG, {st_item['reb']:.1f} RPG, {st_item['ast']:.1f} APG)"
        out.append(st_item)
    return out


def extract_athletes_from_summary(summary_data: dict) -> dict:
    athletes = {}
    box = summary_data.get("boxscore", {})
    for pt in box.get("players", []) or []:
        tm_name = pt.get("team", {}).get("displayName", "")
        for sg in pt.get("statistics", []) or []:
            labels = sg.get("labels", [])
            for a in sg.get("athletes", []) or []:
                name = a.get("athlete", {}).get("displayName", "").strip()
                if not name:
                    continue
                stats_raw = a.get("stats", [])
                d = dict(zip(labels, stats_raw))

                min_str = str(d.get("MIN", "0"))
                pts = _to_float(d.get("PTS", 0), 0.0)
                reb = _to_float(d.get("REB", 0), 0.0)
                ast = _to_float(d.get("AST", 0), 0.0)
                stl = _to_float(d.get("STL", 0), 0.0)
                blk = _to_float(d.get("BLK", 0), 0.0)

                three_str = str(d.get("3PT", "0-0"))
                threes = _to_float(three_str.split("-")[0] if "-" in three_str else three_str, 0.0)

                is_dnp = bool(a.get("didNotPlay")) or (min_str in ("0", "", "--", "DNP"))

                athletes[name.lower()] = {
                    "name": name,
                    "team": tm_name,
                    "min": min_str,
                    "pts": pts,
                    "reb": reb,
                    "ast": ast,
                    "stl": stl,
                    "blk": blk,
                    "threes": threes,
                    "pra": round(pts + reb + ast, 1),
                    "dnp": is_dnp
                }
    return athletes



def _us_to_dec(us_v):
    try:
        v = float(us_v)
        if v == 0 or abs(v) > 50000:
            return None
        return round(1.0 + v / 100.0, 3) if v >= 100 else (round(1.0 + 100.0 / abs(v), 3) if v <= -100 else None)
    except Exception:
        return None


def _extract_real_odds_bundle(odds_arr, pc_arr):
    src_list = pc_arr or odds_arr or []
    out = {}
    for p0 in src_list:
        if not isinstance(p0, dict):
            continue
        ht = p0.get("homeTeamOdds") or {}
        at = p0.get("awayTeamOdds") or {}
        ml_h = _us_to_dec(ht.get("moneyLine"))
        ml_a = _us_to_dec(at.get("moneyLine"))
        if ml_h and "moneyline_home" not in out: out["moneyline_home"] = ml_h
        if ml_a and "moneyline_away" not in out: out["moneyline_away"] = ml_a
        if p0.get("spread") is not None and "spread_line" not in out:
            try: out["spread_line"] = float(p0["spread"])
            except Exception: pass
        sh_o = _us_to_dec(ht.get("spreadOdds"))
        sa_o = _us_to_dec(at.get("spreadOdds"))
        if sh_o and "spread_home_odds" not in out: out["spread_home_odds"] = sh_o
        if sa_o and "spread_away_odds" not in out: out["spread_away_odds"] = sa_o
        if p0.get("overUnder") is not None and "ou_line" not in out:
            try: out["ou_line"] = float(p0["overUnder"])
            except Exception: pass
        oo = _us_to_dec(p0.get("overOdds"))
        uo = _us_to_dec(p0.get("underOdds"))
        if oo and "over_odds" not in out: out["over_odds"] = oo
        if uo and "under_odds" not in out: out["under_odds"] = uo
        if out and "provider" not in out:
            out["provider"] = (p0.get("provider") or {}).get("name", "ESPN PickCenter")
    return out


def sync_nba_date_from_espn(date_str: str) -> list:
    """Consulta la API de ESPN en vivo y sincroniza marcadores, parciales y boxscores."""
    all_events = []

    for l_key, conf in LEAGUE_CONFIGS.items():
        url = f"{conf['scoreboard']}?dates={date_str}"
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=10) as r:
                data = json.loads(r.read().decode("utf-8"))
                for ev in data.get("events", []):
                    all_events.append((l_key, conf, ev))
        except Exception as e:
            print(f"Error fetching {l_key} {date_str}: {e}")

    if not all_events:
        print(f"No events found for {date_str}")
        return []

    # Detectar equipos en Back-to-Back (jugaron ayer) usando cache o scoreboard de ayer
    b2b_teams = set()
    try:
        prev_dt = (datetime.strptime(date_str, "%Y%m%d") - timedelta(days=1)).strftime("%Y%m%d")
        prev_cache = os.path.join(DATA_DIR, f"bball_schedule_{prev_dt}.json")
        if os.path.exists(prev_cache):
            with open(prev_cache, "r", encoding="utf-8") as _pf:
                for _pg in json.load(_pf):
                    if _pg.get("home"):
                        b2b_teams.add(str(_pg["home"]))
                    if _pg.get("away"):
                        b2b_teams.add(str(_pg["away"]))
        else:
            _prev_nba_url = f"{LEAGUE_CONFIGS['NBA']['scoreboard']}?dates={prev_dt}"
            _req_p = urllib.request.Request(_prev_nba_url, headers=HEADERS)
            with urllib.request.urlopen(_req_p, timeout=6) as _rp:
                _pd = json.loads(_rp.read().decode("utf-8"))
                for _pev in _pd.get("events", []):
                    for _pc in (_pev.get("competitions", [{}])[0].get("competitors", []) or []):
                        _tn = _pc.get("team", {}).get("displayName", "")
                        if _tn:
                            b2b_teams.add(_tn)
    except Exception:
        pass

    event_summaries = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        futures = {
            ex.submit(fetch_espn_summary, ev.get("id"), conf["sport"], conf["league"]): ev.get("id")
            for l_key, conf, ev in all_events
        }
        for f in futures:
            eid = futures[f]
            try:
                event_summaries[eid] = f.result()
            except Exception:
                event_summaries[eid] = {}

    games = []
    for l_key, conf, e in all_events:
        eid = e.get("id", "")
        comp = e.get("competitions", [{}])[0]
        competitors = comp.get("competitors", [])
        h = next((c for c in competitors if c.get("homeAway") == "home"), {})
        a = next((c for c in competitors if c.get("homeAway") == "away"), {})

        h_team = h.get("team", {}).get("displayName", "Home Team")
        a_team = a.get("team", {}).get("displayName", "Away Team")
        if "TBD" in h_team.upper() or "TBD" in a_team.upper():
            continue

        h_score = int(_to_float(h.get("score", 0), 0.0)) if h.get("score") else 0
        a_score = int(_to_float(a.get("score", 0), 0.0)) if a.get("score") else 0
        h_q1, h_1h, h_has_ls = _parse_linescores(h)
        a_q1, a_1h, a_has_ls = _parse_linescores(a)

        odds_arr = comp.get("odds", [])
        spread_str = odds_arr[0].get("details", "") if odds_arr else ""
        ou_val = float(odds_arr[0].get("overUnder", 0.0)) if odds_arr and odds_arr[0].get("overUnder") else 0.0

        status_obj = comp.get("status", {}).get("type", {})
        status_desc = status_obj.get("description", "Scheduled")
        is_final = "Final" in status_desc or status_obj.get("completed", False)
        is_in_progress = "In Progress" in status_desc or "Halftime" in status_desc or status_obj.get("state") == "in"

        dt_raw = comp.get("date", "")
        time_cdmx = "18:00"
        if dt_raw:
            try:
                utc_dt = datetime.fromisoformat(dt_raw.replace("Z", "+00:00"))
                cdmx_dt = utc_dt.astimezone(CDMX_TZ)
                time_cdmx = cdmx_dt.strftime("%H:%M")
            except Exception:
                pass

        venue_name = comp.get("venue", {}).get("fullName", "Arena Oficial")
        city = comp.get("venue", {}).get("address", {}).get("city", "")

        s_data = event_summaries.get(eid, {})
        pc_arr = (s_data.get("pickcenter", []) or []) if s_data else []
        if (not spread_str or ou_val <= 0) and pc_arr:
            if not spread_str:
                spread_str = str(pc_arr[0].get("details", "") or "")
            if ou_val <= 0 and pc_arr[0].get("overUnder"):
                ou_val = float(pc_arr[0]["overUnder"])
        real_odds_bundle = _extract_real_odds_bundle(odds_arr, pc_arr)
        if ou_val <= 0:
            ou_val = 228.5 if l_key == "NBA" else 146.5
        box_athletes = extract_athletes_from_summary(s_data)

        # Extraer bajas oficiales del parte de lesiones del partido (Out / Doubtful)
        game_out_players = []
        game_out_by_team = {h_team: set(), a_team: set()}
        for _inj_blk in (s_data.get("injuries", []) if s_data else []):
            _itm = _inj_blk.get("team", {}).get("displayName", "")
            _tgt_tm = h_team if (_itm == h_team or h_team.lower() in _itm.lower()) else (a_team if (_itm == a_team or a_team.lower() in _itm.lower()) else _itm)
            for _ij in (_inj_blk.get("injuries", []) or []):
                _st_txt = str(_ij.get("status", "")).lower().strip()
                if any(k in _st_txt for k in ("out", "doubtful", "inactive", "suspend")):
                    _aname = (_ij.get("athlete") or {}).get("displayName", "").strip()
                    if _aname:
                        game_out_players.append(_aname)
                        game_out_by_team.setdefault(_tgt_tm, set()).add(_aname.lower())
        _game_out_lower = {x.lower() for x in game_out_players}

        # Estrellas priorizando rosters oficiales 2026 (season gameLog + std real) y scoreboard pre-juego
        try:
            _bl_path = os.path.join(DATA_DIR, "espn_injured_blacklist.json")
            _inj_bl = set(json.load(open(_bl_path, "r", encoding="utf-8"))) if os.path.exists(_bl_path) else set()
        except Exception:
            _inj_bl = set()
        _all_out_lower = _inj_bl | _game_out_lower

        home_out_ppg = 0.0
        away_out_ppg = 0.0
        stars = []
        try:
            from nba_data_api import NBA_DEFAULT_STARS
            for _tm_k in (h_team, a_team):
                for def_s in list(NBA_DEFAULT_STARS.get(_tm_k, [])):
                    _dname = def_s["name"].lower().strip()
                    if _dname in _all_out_lower:
                        if _dname in _game_out_lower:
                            if _tm_k == h_team:
                                home_out_ppg += float(def_s.get("pts", 0.0))
                            else:
                                away_out_ppg += float(def_s.get("pts", 0.0))
                        continue
                    _sc = dict(def_s)
                    _sc["team"] = _tm_k
                    stars.append(_sc)
        except Exception:
            pass

        if len(stars) < 4:
            sb_stars = _extract_scoreboard_bball_stars(h, h_team) + _extract_scoreboard_bball_stars(a, a_team)
            for s_sb in sb_stars:
                if s_sb["name"].lower().strip() in _all_out_lower:
                    continue
                if not any(x["name"].lower() == s_sb["name"].lower() for x in stars):
                    # If game is already FINAL, scoreboard leaders reflect single-game stats -> regress heavily
                    if is_final:
                        s_sb["pts"] = round(min(22.0, max(8.0, 13.0 + (s_sb["pts"] - 13.0) * 0.40)), 1)
                        s_sb["reb"] = round(min(9.0, max(2.5, 4.5 + (s_sb["reb"] - 4.5) * 0.45)), 1)
                        s_sb["ast"] = round(min(7.0, max(1.5, 3.0 + (s_sb["ast"] - 3.0) * 0.45)), 1)
                        s_sb["pra"] = round(s_sb["pts"] + s_sb["reb"] + s_sb["ast"], 1)
                    stars.append(s_sb)

        if box_athletes and len(stars) < 8:
            sorted_ath = sorted(box_athletes.values(), key=lambda x: x.get("pra", 0), reverse=True)
            for ath in sorted_ath:
                if any(s["name"].lower() == ath["name"].lower() for s in stars):
                    continue
                if ath.get("dnp"):
                    continue
                stars.append({
                    "name": ath["name"],
                    "team": ath["team"],
                    "pos": "G/F",
                    "jersey": "0",
                    "pts": max(8.0, round(ath["pts"] * 0.85, 1)),
                    "reb": max(2.5, round(ath["reb"] * 0.85, 1)),
                    "ast": max(1.5, round(ath["ast"] * 0.85, 1)),
                    "stl": ath.get("stl", 0.7),
                    "blk": ath.get("blk", 0.4),
                    "threes": ath["threes"],
                    "pra": round(max(8.0, ath["pts"] * 0.85) + max(2.5, ath["reb"] * 0.85) + max(1.5, ath["ast"] * 0.85), 1),
                    "role": f"Rotación {ath['team']}"
                })
                if len(stars) >= 8:
                    break

        if not stars:
            h_short = h_team.split()[-1]
            a_short = a_team.split()[-1]
            stars = [
                {"name": f"Líder {h_short}", "team": h_team, "pos": "G", "jersey": "1", "pts": 19.5, "reb": 4.5, "ast": 4.2, "stl": 1.0, "blk": 0.4, "threes": 2.2, "pra": 28.2, "role": f"Anotador {h_team}"},
                {"name": f"Líder {a_short}", "team": a_team, "pos": "G", "jersey": "2", "pts": 18.2, "reb": 4.0, "ast": 4.0, "stl": 0.9, "blk": 0.4, "threes": 2.0, "pra": 26.2, "role": f"Anotador {a_team}"}
            ]

        _fb_pa = 114.5 if l_key == "NBA" else 73.5
        _fb_pc = 99.8 if l_key == "NBA" else 68.5
        try:
            from nba_data_api import NBA_DEFENSE_PROFILES
            h_def = NBA_DEFENSE_PROFILES.get(h_team, {"def_rank": 15, "pts_for": _fb_pa, "pts_allowed": _fb_pa, "pace": _fb_pc, "style": f"Base {l_key}"})
            a_def = NBA_DEFENSE_PROFILES.get(a_team, {"def_rank": 16, "pts_for": _fb_pa, "pts_allowed": _fb_pa + 0.5, "pace": _fb_pc, "style": f"Base {l_key}"})
        except Exception:
            h_def = {"def_rank": 15, "pts_for": _fb_pa, "pts_allowed": _fb_pa, "pace": _fb_pc, "style": f"Base {l_key}"}
            a_def = {"def_rank": 16, "pts_for": _fb_pa, "pts_allowed": _fb_pa + 0.5, "pace": _fb_pc, "style": f"Base {l_key}"}

        status_str = "FINALIZADO" if is_final else ("EN JUEGO" if is_in_progress else "PROGRAMADO")
        score_str = f"{a_score} - {h_score}" if (h_score > 0 or a_score > 0) else "vs"

        games.append({
            "id": eid,
            "league": l_key,
            "match": f"{a_team} @ {h_team}",
            "home": h_team,
            "away": a_team,
            "time_cdmx": time_cdmx,
            "status": status_str,
            "score": score_str,
            "home_score": h_score,
            "away_score": a_score,
            "total_points": h_score + a_score,
            "home_q1_score": h_q1,
            "away_q1_score": a_q1,
            "home_1h_score": h_1h,
            "away_1h_score": a_1h,
            "total_1h_points": (h_1h + a_1h) if (h_has_ls and a_has_ls and h_1h is not None and a_1h is not None) else None,
            "spread_str": spread_str,
            "over_under": ou_val,
            "real_odds": real_odds_bundle,
            "venue": f"{venue_name} ({city})" if city else venue_name,
            "home_defense": h_def,
            "away_defense": a_def,
            "home_b2b": h_team in b2b_teams,
            "away_b2b": a_team in b2b_teams,
            "out_players": game_out_players,
            "home_out_ppg": round(home_out_ppg, 1),
            "away_out_ppg": round(away_out_ppg, 1),
            "stars": stars[:8],
            "boxscore_athletes": box_athletes
        })

    games.sort(key=lambda x: (x.get("time_cdmx", "18:00"), x.get("league", "NBA")))

    cache_file = os.path.join(DATA_DIR, f"bball_schedule_{date_str}.json")
    with open(cache_file, "w", encoding="utf-8") as f:
        json.dump(games, f, ensure_ascii=False, indent=2)

    print(f"Sincronizados exitosamente {len(games)} juegos de NBA/NCAAB para {date_str} en {cache_file}")
    return games
