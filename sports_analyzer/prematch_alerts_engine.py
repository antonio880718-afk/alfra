# -*- coding: utf-8 -*-
"""
prematch_alerts_engine.py — Alertas automáticas 24/7 por Telegram cuando se confirman:
  1) El XI titular oficial (11 vs 11)
  2) El árbitro oficial designado
para TODOS los partidos de las 26 ligas de fútbol en ALFRA QUANT.

Uso:
  python -m sports_analyzer.prematch_alerts_engine            # Ejecución normal (cron 15 min)
  python -m sports_analyzer.prematch_alerts_engine --dry-run  # Muestra alertas sin enviar ni guardar
  python -m sports_analyzer.prematch_alerts_engine --test     # Envía mensaje de prueba a Telegram
"""
from __future__ import annotations

import argparse
import html as _html
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.dirname(_THIS_DIR)
for _p in (_THIS_DIR, _REPO_ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from referee_and_injuries_engine import (
    REFEREES_DB,
    _is_valid_ref_name,
    _fetch_sofascore_event_referee,
    save_verified_referee,
)

CDMX_TZ = timezone(timedelta(hours=-6))
DATA_DIR = os.path.join(_THIS_DIR, "data")
STATE_PATH = os.path.join(DATA_DIR, "prematch_alerts_state.json")
APP_URL = "https://alfra-sports.streamlit.app/"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
}
MAX_TG_LEN = 3800


def _esc(val: Any) -> str:
    return _html.escape(str(val or ""), quote=False)


def _load_state() -> Dict[str, Any]:
    if not os.path.exists(STATE_PATH):
        return {"matches": {}, "last_run_utc": ""}
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as fp:
            data = json.load(fp)
        if not isinstance(data, dict):
            return {"matches": {}, "last_run_utc": ""}
        data.setdefault("matches", {})
        return data
    except Exception:
        return {"matches": {}, "last_run_utc": ""}


def _save_state(state: Dict[str, Any], today_cdmx: datetime) -> None:
    cutoff = (today_cdmx - timedelta(days=7)).strftime("%Y%m%d")
    matches = state.get("matches") or {}
    pruned = {k: v for k, v in matches.items() if str(v.get("date", "99999999")) >= cutoff}
    state["matches"] = pruned
    state["last_run_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(STATE_PATH, "w", encoding="utf-8") as fp:
        json.dump(state, fp, ensure_ascii=False, indent=2)


def _get_telegram_creds() -> Tuple[str, List[str]]:
    token = str(os.environ.get("TELEGRAM_BOT_TOKEN", "")).strip()
    raw_chats = str(os.environ.get("TELEGRAM_CHAT_ID", "")).strip()
    chat_ids = [c.strip() for c in raw_chats.split(",") if c.strip()]
    return token, chat_ids


def _split_telegram_message(text: str, max_len: int = MAX_TG_LEN) -> List[str]:
    if len(text) <= max_len:
        return [text]
    chunks: List[str] = []
    cur: List[str] = []
    cur_len = 0
    for line in text.splitlines():
        add_len = len(line) + 1
        if cur and cur_len + add_len > max_len:
            chunks.append("\n".join(cur))
            cur = [line]
            cur_len = len(line)
        else:
            cur.append(line)
            cur_len += add_len
    if cur:
        chunks.append("\n".join(cur))
    return chunks


def send_telegram_message(text: str, token: str = "", chat_ids: Optional[List[str]] = None) -> bool:
    if not token or not chat_ids:
        return False
    all_ok = True
    parts = _split_telegram_message(text)
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    for cid in chat_ids:
        for part in parts:
            payload = urllib.parse.urlencode({
                "chat_id": cid,
                "text": part,
                "parse_mode": "HTML",
                "disable_web_page_preview": "true",
            }).encode("utf-8")
            req = urllib.request.Request(url, data=payload, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=12) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                    if not body.get("ok"):
                        all_ok = False
                        print(f"[TELEGRAM] Error API para chat_id={cid}: {body}")
            except urllib.error.HTTPError as e:
                all_ok = False
                err_txt = ""
                try:
                    err_txt = e.read().decode("utf-8", errors="ignore")[:250]
                except Exception:
                    pass
                print(f"[TELEGRAM] HTTP {e.code} para chat_id={cid}: {err_txt}")
            except Exception as e:
                all_ok = False
                print(f"[TELEGRAM] Error enviando a chat_id={cid}: {e}")
    return all_ok


def parse_espn_prematch_summary(summary_data: Dict[str, Any], home_name: str, away_name: str) -> Dict[str, Any]:
    """
    Extrae estado, árbitro oficial (si está publicado) y alineaciones titulares (XI vs XI)
    desde el JSON oficial /summary de ESPN.
    """
    if not isinstance(summary_data, dict):
        return {}

    comp = ((summary_data.get("header") or {}).get("competitions") or [{}])[0]
    st_type = (comp.get("status") or {}).get("type") or {}
    st_state = str(st_type.get("state", "pre")).lower()
    completed = bool(st_type.get("completed", False))

    competitors = comp.get("competitors") or []
    h_comp = next((c for c in competitors if c.get("homeAway") == "home"), {})
    a_comp = next((c for c in competitors if c.get("homeAway") == "away"), {})
    h_tid = str((h_comp.get("team") or {}).get("id", ""))
    a_tid = str((a_comp.get("team") or {}).get("id", ""))

    # 1. Árbitro oficial
    ref_name = ""
    officials = (summary_data.get("gameInfo") or {}).get("officials") or []
    if not officials:
        officials = comp.get("officials") or []
    if officials:
        cand = str(officials[0].get("displayName", "")).strip()
        if _is_valid_ref_name(cand):
            ref_name = cand

    # 2. Alineaciones titulares (XI vs XI)
    home_xi: List[str] = []
    away_xi: List[str] = []
    home_form = ""
    away_form = ""

    for ros in summary_data.get("rosters") or []:
        rt = ros.get("team") or {}
        rt_id = str(rt.get("id", ""))
        rt_name = str(rt.get("displayName", "")).lower().strip()
        is_home = (
            str(ros.get("homeAway", "")).lower() == "home"
            or (bool(h_tid) and rt_id == h_tid)
            or (bool(home_name) and home_name.lower().strip() in rt_name)
        )
        is_away = (
            str(ros.get("homeAway", "")).lower() == "away"
            or (bool(a_tid) and rt_id == a_tid)
            or (bool(away_name) and away_name.lower().strip() in rt_name)
        )
        formation = str(ros.get("formation", "") or "").strip()
        starters: List[str] = []
        for p in ros.get("roster") or []:
            if not p.get("starter"):
                continue
            ath = p.get("athlete") or {}
            pn = str(ath.get("shortName") or ath.get("displayName") or "").strip()
            jersey = str(p.get("jersey", "") or "").strip()
            if pn:
                starters.append(f"{jersey} {pn}" if jersey else pn)

        if is_home and not home_xi:
            home_xi = starters
            home_form = formation
        elif is_away and not away_xi:
            away_xi = starters
            away_form = formation

    lineups_confirmed = len(home_xi) >= 11 and len(away_xi) >= 11

    return {
        "state": st_state,
        "completed": completed,
        "referee": ref_name,
        "referee_source": "ESPN Oficial" if ref_name else "",
        "lineups_confirmed": lineups_confirmed,
        "home_formation": home_form,
        "away_formation": away_form,
        "home_xi": home_xi[:11],
        "away_xi": away_xi[:11],
    }


def _fetch_match_info(match: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    eid = str(match.get("id", "")).strip()
    code = str(match.get("code", "")).strip()
    if not eid.isdigit() or not code:
        return match, {}
    url = f"https://site.web.api.espn.com/apis/site/v2/sports/soccer/{code}/summary?event={eid}"
    parsed: Dict[str, Any] = {}
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        parsed = parse_espn_prematch_summary(data, match.get("home", ""), match.get("away", ""))
    except Exception as e:
        print(f"[ESPN] Error event={eid} ({code}): {e}")
        return match, {}

    # Best-effort SofaScore referee fallback if ESPN has no official yet
    if not parsed.get("referee") and match.get("date_str"):
        h_low = str(match.get("home", "")).lower().strip()
        a_low = str(match.get("away", "")).lower().strip()
        try:
            ss_res = _fetch_sofascore_event_referee({h_low}, {a_low}, str(match["date_str"]))
            if ss_res:
                rn_ss, extra_ss = ss_res
                parsed["referee"] = rn_ss
                parsed["referee_source"] = "SofaScore Oficial"
                parsed["referee_extra"] = extra_ss or {}
        except Exception:
            pass

    return match, parsed


def _load_daily_matches(date_str: str, allow_fetch: bool = True) -> List[Dict[str, Any]]:
    """Obtiene todos los partidos oficiales de las 26 ligas para date_str."""
    cal_path = os.path.join(DATA_DIR, f"live_calendar_{date_str}.json")
    matches: List[Dict[str, Any]] = []
    if os.path.exists(cal_path):
        try:
            with open(cal_path, "r", encoding="utf-8") as fp:
                raw = json.load(fp)
            if isinstance(raw, list):
                matches = raw
        except Exception:
            matches = []

    if not matches and allow_fetch:
        try:
            from hourly_slots_engine import get_chronological_slots
            slots_data = get_chronological_slots(date_str)
            for sl in slots_data.get("slots", []):
                matches.extend(sl.get("matches", []))
        except Exception as e:
            print(f"[CAL] No se pudo cargar cartelera {date_str}: {e}")

    out: List[Dict[str, Any]] = []
    seen_ids = set()
    for m in matches:
        eid = str(m.get("id", "")).strip()
        if not eid.isdigit() or eid in seen_ids:
            continue
        seen_ids.add(eid)
        item = dict(m)
        item["date_str"] = date_str
        out.append(item)
    return out


def _get_daily_ticket_matches(date_str: str) -> set:
    names = set()
    try:
        from daily_tickets_engine import get_daily_escalera_blocks, get_daily_parlay_ticket
        for t in get_daily_parlay_ticket(date_str) or []:
            nm = str(t.get("match", "")).lower().strip()
            if nm:
                names.add(nm)
        for blk in get_daily_escalera_blocks(date_str) or []:
            for p in blk.get("picks", []) or []:
                nm = str(p.get("match", "")).lower().strip()
                if nm:
                    names.add(nm)
    except Exception:
        pass
    return names


def _ref_stats_suffix(ref_name: str) -> str:
    if ref_name in REFEREES_DB:
        c = REFEREES_DB[ref_name].get("cards_avg")
        if c:
            return f" (~{c} tarj/j)"
    return ""


def _fmt_xi_block(team_name: str, formation: str, xi: List[str]) -> str:
    hdr = f"<b>{_esc(team_name)}</b>"
    if formation:
        hdr += f" <code>{_esc(formation)}</code>"
    return f"{hdr}\n" + _esc(", ".join(xi))


def format_combined_alert(rec: Dict[str, Any]) -> str:
    tag = " ⭐ <b>[En Parlay/Escalera]</b>" if rec.get("in_daily_ticket") else ""
    ref_line = f"{_esc(rec['referee'])}{_esc(_ref_stats_suffix(rec['referee']))} ({_esc(rec.get('referee_source') or 'Oficial')})"
    home, away = rec["match"].split(" vs ", 1) if " vs " in rec["match"] else ("Local", "Visita")
    return (
        f"✅ <b>XI TITULAR + ÁRBITRO CONFIRMADOS</b>{tag}\n"
        f"🏆 {_esc(rec['league'])} · 🕒 {_esc(rec['time_cdmx'])} hs CDMX\n"
        f"⚽ <b>{_esc(rec['match'])}</b>\n\n"
        f"⚖️ <b>Árbitro:</b> {ref_line}\n\n"
        f"📋 <b>Alineaciones Oficiales:</b>\n"
        f"{_fmt_xi_block(home, rec.get('home_formation', ''), rec.get('home_xi', []))}\n\n"
        f"{_fmt_xi_block(away, rec.get('away_formation', ''), rec.get('away_xi', []))}\n\n"
        f"🔗 <a href=\"{APP_URL}\">Abrir en ALFRA QUANT</a>"
    )


def format_lineup_alert(rec: Dict[str, Any]) -> str:
    tag = " ⭐ <b>[En Parlay/Escalera]</b>" if rec.get("in_daily_ticket") else ""
    ref_txt = (
        f"{_esc(rec['referee'])}{_esc(_ref_stats_suffix(rec['referee']))}"
        if rec.get("referee")
        else "Pendiente de confirmación"
    )
    home, away = rec["match"].split(" vs ", 1) if " vs " in rec["match"] else ("Local", "Visita")
    return (
        f"📋 <b>XI TITULAR CONFIRMADO</b>{tag}\n"
        f"🏆 {_esc(rec['league'])} · 🕒 {_esc(rec['time_cdmx'])} hs CDMX\n"
        f"⚽ <b>{_esc(rec['match'])}</b>\n\n"
        f"⚖️ <b>Árbitro:</b> {ref_txt}\n\n"
        f"{_fmt_xi_block(home, rec.get('home_formation', ''), rec.get('home_xi', []))}\n\n"
        f"{_fmt_xi_block(away, rec.get('away_formation', ''), rec.get('away_xi', []))}\n\n"
        f"🔗 <a href=\"{APP_URL}\">Ver análisis completo en ALFRA QUANT</a>"
    )


def format_referee_single_alert(rec: Dict[str, Any]) -> str:
    tag = " ⭐ <b>[En Parlay/Escalera]</b>" if rec.get("in_daily_ticket") else ""
    xi_txt = "Confirmado" if rec.get("lineups_confirmed") else "Pendiente (~1h antes)"
    ref_line = f"{_esc(rec['referee'])}{_esc(_ref_stats_suffix(rec['referee']))} ({_esc(rec.get('referee_source') or 'Oficial')})"
    return (
        f"⚖️ <b>ÁRBITRO OFICIAL CONFIRMADO</b>{tag}\n"
        f"🏆 {_esc(rec['league'])} · 📅 {_esc(rec['date'])} · 🕒 {_esc(rec['time_cdmx'])} hs CDMX\n"
        f"⚽ <b>{_esc(rec['match'])}</b>\n"
        f"👤 <b>Colegiado:</b> {ref_line}\n"
        f"📋 <b>XI Titular:</b> {xi_txt}\n"
        f"🔗 <a href=\"{APP_URL}\">Abrir en ALFRA QUANT</a>"
    )


def format_referee_digest_alert(recs: List[Dict[str, Any]]) -> str:
    lines = [f"⚖️ <b>ÁRBITROS OFICIALES CONFIRMADOS ({len(recs)} partidos)</b>\n"]
    for r in sorted(recs, key=lambda x: (x.get("date", ""), x.get("time_cdmx", ""))):
        star = "⭐ " if r.get("in_daily_ticket") else ""
        ref_stat = _ref_stats_suffix(r["referee"])
        lines.append(
            f"• {star}<b>{_esc(r['match'])}</b> ({_esc(r['league'])} · {_esc(r['date'])} {_esc(r['time_cdmx'])} hs)\n"
            f"  👤 {_esc(r['referee'])}{_esc(ref_stat)}"
        )
    lines.append(f"\n🔗 <a href=\"{APP_URL}\">Abrir en ALFRA QUANT</a>")
    return "\n".join(lines)


def build_pending_notifications(state: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Separa los partidos con alertas pendientes en: (ambos_nuevos, solo_xi, solo_arbitro)."""
    both: List[Dict[str, Any]] = []
    xi_only: List[Dict[str, Any]] = []
    ref_only: List[Dict[str, Any]] = []

    for rec in (state.get("matches") or {}).values():
        need_ref = bool(rec.get("referee")) and not bool(rec.get("referee_alerted"))
        need_xi = bool(rec.get("lineups_confirmed")) and not bool(rec.get("lineups_alerted"))
        if need_ref and need_xi:
            both.append(rec)
        elif need_xi:
            xi_only.append(rec)
        elif need_ref:
            ref_only.append(rec)

    return both, xi_only, ref_only


def run_prematch_alerts(dry_run: bool = False) -> Dict[str, Any]:
    now_cdmx = datetime.now(CDMX_TZ)
    today_str = now_cdmx.strftime("%Y%m%d")
    tmrw_str = (now_cdmx + timedelta(days=1)).strftime("%Y%m%d")
    d2_str = (now_cdmx + timedelta(days=2)).strftime("%Y%m%d")

    state = _load_state()
    matches_map = state["matches"]
    today_tickets = _get_daily_ticket_matches(today_str)

    # Descubrir cartelera (hoy, mañana, y pasado mañana si ya existe calendario local)
    all_matches: List[Dict[str, Any]] = []
    all_matches.extend(_load_daily_matches(today_str, allow_fetch=True))
    all_matches.extend(_load_daily_matches(tmrw_str, allow_fetch=True))
    all_matches.extend(_load_daily_matches(d2_str, allow_fetch=False))

    to_check: List[Dict[str, Any]] = []
    for m in all_matches:
        key = f"{m['date_str']}|{m['id']}"
        rec = matches_map.get(key)
        if rec and rec.get("referee_alerted") and rec.get("lineups_alerted"):
            continue
        if rec and rec.get("match_finished"):
            continue
        to_check.append(m)

    print(f"[ALERTS] Cartelera={len(all_matches)} | Por verificar={len(to_check)} (hoy={today_str}, mañana={tmrw_str})")

    new_refs = 0
    new_xis = 0
    if to_check:
        with ThreadPoolExecutor(max_workers=8) as ex:
            futures = [ex.submit(_fetch_match_info, m) for m in to_check]
            for fut in as_completed(futures):
                m, info = fut.result()
                if not info:
                    continue
                ds = m["date_str"]
                eid = str(m["id"])
                key = f"{ds}|{eid}"
                m_title = f"{m.get('home', '')} vs {m.get('away', '')}"
                rec = matches_map.get(key) or {
                    "date": ds,
                    "event_id": eid,
                    "league": m.get("league", "Fútbol"),
                    "match": m_title,
                    "time_cdmx": m.get("time_cdmx", ""),
                    "referee": "",
                    "referee_source": "",
                    "referee_alerted": False,
                    "lineups_confirmed": False,
                    "home_formation": "",
                    "away_formation": "",
                    "home_xi": [],
                    "away_xi": [],
                    "lineups_alerted": False,
                    "match_finished": False,
                    "in_daily_ticket": m_title.lower().strip() in today_tickets,
                }
                rec["in_daily_ticket"] = m_title.lower().strip() in today_tickets
                if info.get("completed") or info.get("state") == "post":
                    rec["match_finished"] = True

                # Árbitro recién confirmado
                if info.get("referee") and not rec.get("referee"):
                    rec["referee"] = info["referee"]
                    rec["referee_source"] = info.get("referee_source", "ESPN Oficial")
                    rec["referee_confirmed_at"] = now_cdmx.strftime("%Y-%m-%d %H:%M CDMX")
                    new_refs += 1
                    if not dry_run:
                        extra = info.get("referee_extra") or {}
                        save_verified_referee(
                            m.get("home", ""),
                            m.get("away", ""),
                            info["referee"],
                            source=rec["referee_source"],
                            match_date=ds,
                            event_id=eid,
                            cards_avg=extra.get("cards_avg"),
                            yellow_avg=extra.get("yellow_avg"),
                            red_avg=extra.get("red_avg"),
                        )

                # XI titular recién confirmado (11 vs 11)
                if info.get("lineups_confirmed") and not rec.get("lineups_confirmed"):
                    rec["lineups_confirmed"] = True
                    rec["home_formation"] = info.get("home_formation", "")
                    rec["away_formation"] = info.get("away_formation", "")
                    rec["home_xi"] = info.get("home_xi", [])
                    rec["away_xi"] = info.get("away_xi", [])
                    rec["lineups_confirmed_at"] = now_cdmx.strftime("%Y-%m-%d %H:%M CDMX")
                    new_xis += 1

                matches_map[key] = rec

    both, xi_only, ref_only = build_pending_notifications(state)
    token, chat_ids = _get_telegram_creds()
    sent_count = 0

    messages_plan: List[Tuple[str, List[Dict[str, Any]], str]] = []
    for rec in both:
        messages_plan.append((format_combined_alert(rec), [rec], "both"))
    for rec in xi_only:
        messages_plan.append((format_lineup_alert(rec), [rec], "xi"))
    if len(ref_only) >= 3:
        messages_plan.append((format_referee_digest_alert(ref_only), ref_only, "ref"))
    else:
        for rec in ref_only:
            messages_plan.append((format_referee_single_alert(rec), [rec], "ref"))

    if dry_run:
        print(f"[DRY-RUN] Nuevos árbitros={new_refs}, nuevos XIs={new_xis}, mensajes a enviar={len(messages_plan)}")
        for idx, (msg, _, kind) in enumerate(messages_plan, 1):
            print(f"\n--- MSG #{idx} ({kind}) ---\n{msg}\n")
        return {"new_refs": new_refs, "new_xis": new_xis, "queued": len(messages_plan), "sent": 0}

    if messages_plan:
        if not token or not chat_ids:
            print(
                f"[ALERTS] Telegram secrets no configurados (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID). "
                f"Estado guardado; {len(messages_plan)} alerta(s) quedan pendientes de envío."
            )
        else:
            for msg, recs, kind in messages_plan:
                ok = send_telegram_message(msg, token=token, chat_ids=chat_ids)
                if ok:
                    sent_count += 1
                    for rec in recs:
                        if kind in ("both", "ref"):
                            rec["referee_alerted"] = True
                        if kind in ("both", "xi"):
                            rec["lineups_alerted"] = True
                time.sleep(0.35)

    _save_state(state, now_cdmx)
    print(f"[ALERTS] Listo. Nuevos refs={new_refs}, nuevos XIs={new_xis}, mensajes enviados={sent_count}/{len(messages_plan)}")
    return {"new_refs": new_refs, "new_xis": new_xis, "queued": len(messages_plan), "sent": sent_count}


def main() -> int:
    parser = argparse.ArgumentParser(description="ALFRA QUANT Telegram Prematch Alerts")
    parser.add_argument("--dry-run", action="store_true", help="Escanea y muestra mensajes sin enviar ni guardar")
    parser.add_argument("--test", action="store_true", help="Envía mensaje de prueba a Telegram")
    args = parser.parse_args()

    if args.test:
        token, chat_ids = _get_telegram_creds()
        if not token or not chat_ids:
            print("[TEST] Faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID en variables de entorno / Secrets.")
            return 1
        now_lbl = datetime.now(CDMX_TZ).strftime("%d/%m/%Y %H:%M CDMX")
        msg = (
            "✅ <b>ALFRA QUANT — Alertas de Fútbol Conectadas</b>\n\n"
            f"🕒 Verificación: {_esc(now_lbl)}\n"
            "📡 Cobertura: <b>26 ligas oficiales</b> (cada 15 min, 24/7)\n"
            "🔔 Te avisaré automáticamente en cuanto se confirmen:\n"
            "• ⚖️ Árbitros oficiales designados\n"
            "• 📋 Alineaciones titulares (XI vs XI)\n\n"
            f"🔗 <a href=\"{APP_URL}\">Abrir ALFRA QUANT</a>"
        )
        ok = send_telegram_message(msg, token=token, chat_ids=chat_ids)
        print(f"[TEST] Resultado envío Telegram: {'OK' if ok else 'ERROR'}")
        return 0 if ok else 1

    run_prematch_alerts(dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
