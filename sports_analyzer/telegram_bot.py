# -*- coding: utf-8 -*-
"""
telegram_bot.py — Bot Interactivo 24/7 Completo de ALFRA QUANT en Telegram.

Pone TODO el sistema ALFRA QUANT dentro de Telegram:
  • Botones interactivos (Fútbol 26 ligas, NBA/NCAAB, NFL/NCAAF, Parlays, Escalera,
    Sniper +EV, XI & Árbitros confirmados, Auditoría del día, Balance Autoaprendizaje)
  • Botón nativo Telegram Mini App ("Abrir ALFRA") -> https://alfra-sports.streamlit.app/
  • Chat libre conectado al Asistente IA (consulta cualquier partido, equipo o jugador)
  • Resumen Matutino (08:00 CDMX) y Auditoría Nocturna (22:30 CDMX) automáticos
  • Corre como hilo daemon singleton dentro de Streamlit Cloud (mantenido vivo 24/7 por keep_alive.yml)
    y también por CLI desde GitHub Actions (--briefing, --night-audit, --test, --setup, --serve).
"""
from __future__ import annotations

import argparse
import html as _html
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.dirname(_THIS_DIR)
_NBA_DIR = os.path.join(_REPO_ROOT, "nba_analyzer")
_NFL_DIR = os.path.join(_REPO_ROOT, "nfl_analyzer")
for _p in (_REPO_ROOT, _THIS_DIR, _NBA_DIR, _NFL_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

CDMX_TZ = timezone(timedelta(hours=-6))
APP_URL = "https://alfra-sports.streamlit.app/"
MAX_TG_LEN = 3800

_BOT_THREAD_LOCK = threading.Lock()
_BOT_THREAD_STARTED = False
_BOT_LAST_STATUS = "stopped"

BOT_COMMANDS = [
    {"command": "menu", "description": "Menú principal interactivo ALFRA QUANT"},
    {"command": "hoy", "description": "Resumen ejecutivo de los 3 deportes hoy"},
    {"command": "futbol", "description": "Cartelera 26 ligas y Parlay de Fútbol"},
    {"command": "nba", "description": "NBA & NCAAB: cartelera, Parlay y Escalera"},
    {"command": "nfl", "description": "NFL & NCAAF: cartelera, Parlay y Escalera"},
    {"command": "parlay", "description": "Boletos Parlay oficiales de los 3 deportes"},
    {"command": "escalera", "description": "Reto Escalera 3 Fases (Fútbol, NBA, NFL)"},
    {"command": "sniper", "description": "Top picks Sniper +EV y Kelly"},
    {"command": "xi", "description": "XI titulares y árbitros confirmados hoy"},
    {"command": "auditoria", "description": "Auditoría en vivo de aciertos, fallos y VOID"},
    {"command": "balance", "description": "Balance real del motor de autoaprendizaje"},
    {"command": "partido", "description": "Pregunta libre al Asistente IA"},
]


def _esc(val: Any) -> str:
    return _html.escape(str(val or ""), quote=False)


def _today_cdmx_str() -> str:
    return datetime.now(CDMX_TZ).strftime("%Y%m%d")


def _fmt_date_short(date_str: str) -> str:
    if len(date_str) == 8 and date_str.isdigit():
        return f"{date_str[6:8]}/{date_str[4:6]}/{date_str[:4]}"
    return date_str


def _md_to_tg_html(text: str) -> str:
    """Convierte markdown básico (**bold**, `code`) a HTML seguro para Telegram."""
    safe = _esc(text)
    safe = re.sub(r"\*\*([^\n*]+)\*\*", r"<b>\1</b>", safe)
    safe = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", safe)
    return safe


def _get_creds() -> Tuple[str, List[str]]:
    token = str(os.environ.get("TELEGRAM_BOT_TOKEN", "")).strip()
    raw_chats = str(os.environ.get("TELEGRAM_CHAT_ID", "")).strip()
    chat_ids = [c.strip() for c in raw_chats.split(",") if c.strip()]
    return token, chat_ids


def _split_text(text: str, max_len: int = MAX_TG_LEN) -> List[str]:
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


def tg_api_call(token: str, method: str, payload: Optional[Dict[str, Any]] = None, timeout: int = 30) -> Dict[str, Any]:
    url = f"https://api.telegram.org/bot{token}/{method}"
    data = json.dumps(payload or {}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def send_tg_message(
    token: str,
    chat_id: str | int,
    text: str,
    reply_markup: Optional[Dict[str, Any]] = None,
) -> bool:
    if not token or not str(chat_id).strip():
        return False
    parts = _split_text(text)
    all_ok = True
    for idx, part in enumerate(parts):
        body: Dict[str, Any] = {
            "chat_id": chat_id,
            "text": part,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if reply_markup and idx == len(parts) - 1:
            body["reply_markup"] = reply_markup
        try:
            res = tg_api_call(token, "sendMessage", body, timeout=15)
            if not res.get("ok"):
                all_ok = False
                print(f"[TG-BOT] API error chat={chat_id}: {res}")
        except urllib.error.HTTPError as e:
            all_ok = False
            try:
                err_b = e.read().decode("utf-8", errors="ignore")[:250]
            except Exception:
                err_b = ""
            print(f"[TG-BOT] HTTP {e.code} chat={chat_id}: {err_b}")
        except Exception as e:
            all_ok = False
            print(f"[TG-BOT] Send error chat={chat_id}: {e}")
    return all_ok


def answer_callback_query(token: str, callback_query_id: str, text: str = "") -> None:
    try:
        tg_api_call(token, "answerCallbackQuery", {"callback_query_id": callback_query_id, "text": text}, timeout=10)
    except Exception:
        pass


def setup_bot_profile(token: str) -> bool:
    """Registra comandos en el menú de Telegram y el botón nativo Mini App."""
    ok = True
    try:
        r1 = tg_api_call(token, "setMyCommands", {"commands": BOT_COMMANDS}, timeout=12)
        ok = ok and bool(r1.get("ok"))
    except Exception as e:
        print(f"[TG-BOT] setMyCommands error: {e}")
        ok = False
    try:
        r2 = tg_api_call(
            token,
            "setChatMenuButton",
            {
                "menu_button": {
                    "type": "web_app",
                    "text": "Abrir ALFRA",
                    "web_app": {"url": APP_URL},
                }
            },
            timeout=12,
        )
        ok = ok and bool(r2.get("ok"))
    except Exception as e:
        print(f"[TG-BOT] setChatMenuButton error: {e}")
        ok = False
    return ok


def main_menu_keyboard() -> Dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {"text": "⚽ Fútbol", "callback_data": "cb:futbol"},
                {"text": "🏀 NBA/NCAA", "callback_data": "cb:nba"},
                {"text": "🏈 NFL/NCAA", "callback_data": "cb:nfl"},
            ],
            [
                {"text": "🎟️ Parlays", "callback_data": "cb:parlay"},
                {"text": "🪜 Escalera", "callback_data": "cb:escalera"},
                {"text": "💎 Sniper +EV", "callback_data": "cb:sniper"},
            ],
            [
                {"text": "📋 XI & Árbitros", "callback_data": "cb:xi"},
                {"text": "✅ Auditoría", "callback_data": "cb:auditoria"},
                {"text": "🧠 Balance", "callback_data": "cb:balance"},
            ],
            [
                {"text": "🌐 Abrir Terminal Completo ALFRA QUANT", "web_app": {"url": APP_URL}},
            ],
        ]
    }


def _load_alerts_state_for_date(date_str: str) -> Tuple[int, int, List[Dict[str, Any]]]:
    p = os.path.join(_THIS_DIR, "data", "prematch_alerts_state.json")
    if not os.path.exists(p):
        return 0, 0, []
    try:
        data = json.load(open(p, "r", encoding="utf-8"))
        rows = [v for v in (data.get("matches") or {}).values() if str(v.get("date", "")) == date_str]
        n_ref = sum(1 for r in rows if r.get("referee"))
        n_xi = sum(1 for r in rows if r.get("lineups_confirmed"))
        return n_ref, n_xi, rows
    except Exception:
        return 0, 0, []


# ------------------------------------------------------------------
# HANDLERS DE TODO EL SISTEMA ALFRA QUANT
# ------------------------------------------------------------------

def cmd_hoy(date_str: Optional[str] = None) -> str:
    ds = date_str or _today_cdmx_str()
    d_lbl = _fmt_date_short(ds)

    soc_n = 0
    soc_odds = 1.0
    try:
        from hourly_slots_engine import get_chronological_slots
        from daily_tickets_engine import get_daily_parlay_ticket
        soc_n = int(get_chronological_slots(ds).get("total_matches", 0))
        for p in get_daily_parlay_ticket(ds) or []:
            soc_odds *= float(p.get("odds", 1.0) or 1.0)
    except Exception as e:
        print(f"[TG-BOT] cmd_hoy soccer error: {e}")

    nba_n = 0
    nba_odds = 1.0
    try:
        from nba_data_api import get_normalized_bball_schedule
        from nba_daily_tickets_engine import get_daily_nba_parlay
        nba_n = len(get_normalized_bball_schedule(ds, "ALL") or [])
        for p in get_daily_nba_parlay(ds, "ALL") or []:
            nba_odds *= float(p.get("odds_num", 1.0) or 1.0)
    except Exception as e:
        print(f"[TG-BOT] cmd_hoy nba error: {e}")

    nfl_n = 0
    nfl_odds = 1.0
    try:
        from nfl_data_api import get_normalized_football_schedule
        from nfl_daily_tickets_engine import get_daily_nfl_parlay
        nfl_n = len(get_normalized_football_schedule(ds, "ALL") or [])
        for p in get_daily_nfl_parlay(ds, "ALL") or []:
            nfl_odds *= float(p.get("odds_num", 1.0) or 1.0)
    except Exception as e:
        print(f"[TG-BOT] cmd_hoy nfl error: {e}")

    n_ref, n_xi, _ = _load_alerts_state_for_date(ds)
    return (
        f"📊 <b>ALFRA QUANT — Resumen del Día ({_esc(d_lbl)})</b>\n\n"
        f"⚽ <b>Fútbol (26 ligas):</b> {soc_n} partido(s) · Parlay <code>{soc_odds:.2f}x</code>\n"
        f"🏀 <b>NBA &amp; NCAAB:</b> {nba_n} juego(s) · Parlay <code>{nba_odds:.2f}x</code>\n"
        f"🏈 <b>NFL &amp; NCAAF:</b> {nfl_n} juego(s) · Parlay <code>{nfl_odds:.2f}x</code>\n\n"
        f"🔔 <b>Prematch Fútbol hoy:</b> {n_ref} árbitro(s) · {n_xi} XI(s) confirmados\n\n"
        f"Usa los botones de abajo o escríbeme cualquier equipo/partido (ej. <i>\"Aston Villa vs Leeds\"</i>)."
    )


def cmd_futbol(date_str: Optional[str] = None) -> str:
    ds = date_str or _today_cdmx_str()
    d_lbl = _fmt_date_short(ds)
    from hourly_slots_engine import get_chronological_slots
    from daily_tickets_engine import get_daily_parlay_ticket

    slots = get_chronological_slots(ds)
    matches = [m for sl in slots.get("slots", []) for m in sl.get("matches", [])]
    ticket = get_daily_parlay_ticket(ds) or []
    _, _, alert_rows = _load_alerts_state_for_date(ds)
    al_by_eid = {str(r.get("event_id", "")): r for r in alert_rows}

    lines = [f"⚽ <b>FÚTBOL (26 LIGAS) — {_esc(d_lbl)}</b>\nTotal: <b>{len(matches)} partido(s)</b>\n"]
    if matches:
        for m in matches[:18]:
            ar = al_by_eid.get(str(m.get("id", "")), {})
            badges = ""
            if ar.get("lineups_confirmed"):
                badges += " [XI✅]"
            if ar.get("referee"):
                badges += f" [⚖️ {_esc(ar['referee'])}]"
            lines.append(
                f"• <code>{_esc(m.get('time_cdmx', '12:00'))}</code> [{_esc(m.get('league', ''))}] "
                f"<b>{_esc(m.get('home', ''))} vs {_esc(m.get('away', ''))}</b>{badges}"
            )
        if len(matches) > 18:
            lines.append(f"<i>… y {len(matches) - 18} partidos más en el Terminal Web.</i>")
    else:
        lines.append("Sin partidos oficiales programados para esta fecha.")

    if ticket:
        odds = 1.0
        lines.append("\n🎟️ <b>Parlay Principal del Día:</b>")
        for i, p in enumerate(ticket[:12], 1):
            o = float(p.get("odds", 1.0) or 1.0)
            odds *= o
            lines.append(f"{i}. {_esc(p.get('match', ''))} → <b>{_esc(p.get('pick', ''))}</b> (<code>@{o:.2f}</code>)")
        lines.append(f"\nCuota combinada: <b>{odds:.2f}x</b> (50 MXN → <b>{50*odds:,.0f} MXN</b>)")
    return "\n".join(lines)


def cmd_nba(date_str: Optional[str] = None) -> str:
    ds = date_str or _today_cdmx_str()
    d_lbl = _fmt_date_short(ds)
    from nba_data_api import get_normalized_bball_schedule
    from nba_daily_tickets_engine import get_daily_nba_parlay, get_daily_nba_escalera_blocks

    games = get_normalized_bball_schedule(ds, "ALL") or []
    parlay = get_daily_nba_parlay(ds, "ALL") or []
    esc = get_daily_nba_escalera_blocks(ds, "ALL") or {}

    lines = [f"🏀 <b>NBA &amp; NCAAB — {_esc(d_lbl)}</b>\nTotal: <b>{len(games)} juego(s)</b>\n"]
    if not games:
        lines.append("Sin juegos programados hoy.")
        return "\n".join(lines)

    for g in games[:12]:
        lines.append(
            f"• <code>{_esc(g.get('time_cdmx', '18:00'))}</code> [{_esc(g.get('league', 'NBA'))}] "
            f"<b>{_esc(g.get('match', ''))}</b> ({_esc(g.get('score', 'vs'))})"
        )
    if len(games) > 12:
        lines.append(f"<i>… y {len(games) - 12} juegos más.</i>")

    if parlay:
        odds = 1.0
        lines.append("\n🎟️ <b>Parlay Oficial:</b>")
        for i, p in enumerate(parlay, 1):
            o = float(p.get("odds_num", 1.25) or 1.25)
            odds *= o
            lines.append(f"{i}. {_esc(p.get('match', ''))} → <b>{_esc(p.get('pick', ''))}</b> (<code>@{o:.2f}</code> · {float(p.get('prob', 0)):.1f}%)")
        lines.append(f"Cuota: <b>{odds:.2f}x</b> (50 MXN → <b>{50*odds:,.0f} MXN</b>)")

    lines.append(
        f"\n🪜 <b>Escalera:</b> F1({len(esc.get('fase1', []))}) · F2({len(esc.get('fase2', []))}) · F3({len(esc.get('fase3', []))})"
    )
    return "\n".join(lines)


def cmd_nfl(date_str: Optional[str] = None) -> str:
    ds = date_str or _today_cdmx_str()
    d_lbl = _fmt_date_short(ds)
    from nfl_data_api import get_normalized_football_schedule
    from nfl_daily_tickets_engine import get_daily_nfl_parlay, get_daily_nfl_escalera_blocks

    games = get_normalized_football_schedule(ds, "ALL") or []
    parlay = get_daily_nfl_parlay(ds, "ALL") or []
    esc = get_daily_nfl_escalera_blocks(ds, "ALL") or {}

    lines = [f"🏈 <b>NFL &amp; NCAAF — {_esc(d_lbl)}</b>\nTotal: <b>{len(games)} juego(s)</b>\n"]
    if not games:
        lines.append("Sin juegos programados hoy.")
        return "\n".join(lines)

    for g in games[:12]:
        lines.append(
            f"• <code>{_esc(g.get('time_cdmx', '12:00'))}</code> [{_esc(g.get('league', 'NFL'))}] "
            f"<b>{_esc(g.get('match', ''))}</b> ({_esc(g.get('score', 'vs'))})"
        )

    if parlay:
        odds = 1.0
        lines.append("\n🎟️ <b>Parlay Oficial:</b>")
        for i, p in enumerate(parlay, 1):
            o = float(p.get("odds_num", 1.25) or 1.25)
            odds *= o
            lines.append(f"{i}. {_esc(p.get('match', ''))} → <b>{_esc(p.get('pick', ''))}</b> (<code>@{o:.2f}</code> · {float(p.get('prob', 0)):.1f}%)")
        lines.append(f"Cuota: <b>{odds:.2f}x</b> (50 MXN → <b>{50*odds:,.0f} MXN</b>)")

    lines.append(
        f"\n🪜 <b>Escalera:</b> F1({len(esc.get('fase1', []))}) · F2({len(esc.get('fase2', []))}) · F3({len(esc.get('fase3', []))})"
    )
    return "\n".join(lines)


def cmd_parlay(date_str: Optional[str] = None) -> str:
    ds = date_str or _today_cdmx_str()
    d_lbl = _fmt_date_short(ds)
    lines = [f"🎟️ <b>BOLETOS PARLAY OFICIALES — {_esc(d_lbl)}</b>\n"]

    def _add_ticket(title: str, items: list, odds_key: str):
        if not items:
            lines.append(f"{title}: <i>Sin selecciones hoy</i>\n")
            return
        odds = 1.0
        lines.append(f"<b>{title}</b>")
        for i, p in enumerate(items[:10], 1):
            o = float(p.get(odds_key, 1.0) or 1.0)
            odds *= o
            lines.append(f"{i}. {_esc(p.get('match', ''))} → {_esc(p.get('pick', ''))} (<code>@{o:.2f}</code>)")
        lines.append(f"➡️ Cuota: <b>{odds:.2f}x</b> · 50 MXN → <b>{50*odds:,.0f} MXN</b>\n")

    try:
        from daily_tickets_engine import get_daily_parlay_ticket
        _add_ticket("⚽ Fútbol (26 ligas)", get_daily_parlay_ticket(ds) or [], "odds")
    except Exception as e:
        lines.append(f"⚽ Fútbol: Error ({_esc(e)})\n")
    try:
        from nba_daily_tickets_engine import get_daily_nba_parlay
        _add_ticket("🏀 NBA & NCAAB", get_daily_nba_parlay(ds, "ALL") or [], "odds_num")
    except Exception as e:
        lines.append(f"🏀 NBA: Error ({_esc(e)})\n")
    try:
        from nfl_daily_tickets_engine import get_daily_nfl_parlay
        _add_ticket("🏈 NFL & NCAAF", get_daily_nfl_parlay(ds, "ALL") or [], "odds_num")
    except Exception as e:
        lines.append(f"🏈 NFL: Error ({_esc(e)})\n")

    return "\n".join(lines).strip()


def cmd_escalera(date_str: Optional[str] = None) -> str:
    ds = date_str or _today_cdmx_str()
    d_lbl = _fmt_date_short(ds)
    lines = [f"🪜 <b>RETO ESCALERA 3 FASES — {_esc(d_lbl)}</b>\n"]

    try:
        from daily_tickets_engine import get_daily_escalera_blocks
        blks = get_daily_escalera_blocks(ds) or []
        lines.append("<b>⚽ Fútbol:</b>")
        if not blks:
            lines.append("<i>Requiere más partidos en cartelera hoy.</i>")
        for b in blks:
            lines.append(f"• <b>F{_esc(b.get('block_id', ''))} ({_esc(b.get('target_odds', ''))}x):</b>")
            for p in b.get("picks", [])[:4]:
                lines.append(f"  - {_esc(p.get('match', ''))}: {_esc(p.get('pick', ''))} (<code>@{float(p.get('odds', 1.0)):.2f}</code>)")
    except Exception as e:
        lines.append(f"⚽ Fútbol: Error ({_esc(e)})")

    for label, mod_name, fn_name in (
        ("🏀 NBA & NCAAB", "nba_daily_tickets_engine", "get_daily_nba_escalera_blocks"),
        ("🏈 NFL & NCAAF", "nfl_daily_tickets_engine", "get_daily_nfl_escalera_blocks"),
    ):
        try:
            mod = __import__(mod_name)
            esc = getattr(mod, fn_name)(ds, "ALL") or {}
            lines.append(f"\n<b>{label}:</b>")
            if int(esc.get("total_picks", 0)) == 0:
                lines.append("<i>Sin fases disponibles hoy.</i>")
            for fk, flbl in (("fase1", "F1"), ("fase2", "F2"), ("fase3", "F3")):
                arr = esc.get(fk, []) or []
                if arr:
                    lines.append(f"• <b>{flbl}:</b>")
                    for p in arr:
                        lines.append(f"  - {_esc(p.get('match', ''))}: {_esc(p.get('pick', ''))} ({_esc(p.get('odds_str', ''))} · {float(p.get('prob', 0)):.1f}%)")
        except Exception as e:
            lines.append(f"\n{label}: Error ({_esc(e)})")

    return "\n".join(lines)


def cmd_sniper(date_str: Optional[str] = None) -> str:
    ds = date_str or _today_cdmx_str()
    d_lbl = _fmt_date_short(ds)
    from sniper_ev_engine import get_daily_sniper_picks
    res = get_daily_sniper_picks(ds, top_k=6)
    picks = res.get("sniper_picks") or []
    lines = [f"💎 <b>SNIPER +EV (VALOR REAL) — {_esc(d_lbl)}</b>\n"]
    if not picks:
        lines.append("No se encontraron picks +EV ≥ 2.0% con probabilidad ≥ 70% para hoy.")
        return "\n".join(lines)
    for p in picks:
        lines.append(
            f"{p.get('rank', '')}. {_esc(p.get('tier', ''))}\n"
            f"   <b>{_esc(p.get('match', ''))}</b> ({_esc(p.get('league', ''))})\n"
            f"   → {_esc(p.get('pick', ''))}\n"
            f"   Prob <b>{p.get('prob')}%</b> · Momio <code>@{p.get('odds')}</code> · EV <b>{p.get('ev_pct'):+.1f}%</b> · Kelly {p.get('kelly_pct')}%\n"
        )
    dt = res.get("double_ticket")
    if dt:
        lines.append(
            f"🛡️ <b>Doble Blindado:</b> <code>@{dt['combined_odds']}x</code> "
            f"(Prob {dt['combined_prob']}% · EV {dt['ev_pct']:+.1f}%)"
        )
    return "\n".join(lines)


def cmd_xi(date_str: Optional[str] = None) -> str:
    ds = date_str or _today_cdmx_str()
    d_lbl = _fmt_date_short(ds)
    n_ref, n_xi, rows = _load_alerts_state_for_date(ds)
    lines = [
        f"📋 <b>XI TITULARES &amp; ÁRBITROS — {_esc(d_lbl)}</b>\n"
        f"Confirmados: <b>{n_ref} árbitro(s)</b> · <b>{n_xi} XI(s)</b>\n"
    ]
    if not rows:
        lines.append("Aún no hay confirmaciones registradas hoy. El monitor revisa las 26 ligas cada 15 min y te avisa automáticamente.")
        return "\n".join(lines)

    for r in sorted(rows, key=lambda x: x.get("time_cdmx", ""))[:20]:
        star = "⭐ " if r.get("in_daily_ticket") else ""
        ref_txt = _esc(r["referee"]) if r.get("referee") else "Pendiente"
        xi_txt = f"XI✅ ({_esc(r.get('home_formation', ''))} vs {_esc(r.get('away_formation', ''))})" if r.get("lineups_confirmed") else "XI pendiente"
        lines.append(
            f"• {star}<code>{_esc(r.get('time_cdmx', ''))}</code> <b>{_esc(r.get('match', ''))}</b>\n"
            f"  ⚖️ {ref_txt} · {xi_txt}"
        )
    return "\n".join(lines)


def cmd_auditoria(date_str: Optional[str] = None) -> str:
    ds = date_str or _today_cdmx_str()
    d_lbl = _fmt_date_short(ds)
    from automated_self_audit_engine import run_autonomous_system_audit
    aud = run_autonomous_system_audit(ds)
    lines = [
        f"✅ <b>AUDITORÍA EN VIVO (FÚTBOL) — {_esc(d_lbl)}</b>\n",
        f"Aciertos: <b>{aud['hits_count']}</b> · Fallos: <b>{aud['misses_count']}</b> · VOID: <b>{aud['void_count']}</b> · Pend.: <b>{aud['pending_count']}</b>",
        f"Efectividad real: <b>{aud['hit_rate_pct']}%</b>\n",
    ]
    p100 = aud.get("audited_100x") or []
    if p100:
        lines.append("<b>Detalle Boleto Principal:</b>")
        for x in p100[:15]:
            ico = {"HIT": "✅", "MISS": "❌", "VOID": "⚪", "IN_PROGRESS": "🟡"}.get(x.get("outcome", ""), "🟢")
            lines.append(f"{ico} <b>{_esc(x.get('match', ''))}</b>: {_esc(x.get('pick', ''))}\n   <i>{_esc(x.get('stat_actual', ''))}</i>")
    return "\n".join(lines)


def cmd_balance() -> str:
    lr_path = os.path.join(_REPO_ROOT, "learning_engine", "data", "learning_report.json")
    if not os.path.exists(lr_path):
        return "🧠 <b>Motor de Autoaprendizaje</b>\nAún no se encuentra `learning_report.json`."
    data = json.load(open(lr_path, "r", encoding="utf-8"))
    lf = data.get("live_frozen_summary") or {}
    upd = str(data.get("updated_at_utc", ""))[:16].replace("T", " ")
    roi = lf.get("real_odds_roi")
    roi_str = f"{roi:+.2f}%" if roi is not None else "Sin cuota real"
    units = lf.get("real_odds_profit_units")
    units_str = f" ({units:+.2f}u)" if units is not None else ""
    b_raw = lf.get("brier_raw")
    b_cal = lf.get("brier_calibrated")
    b_line = f"Brier crudo: <code>{b_raw}</code> → calibrado: <code>{b_cal}</code>" if (b_raw is not None and b_cal is not None) else ""
    lines = [
        "🧠 <b>BALANCE REAL &amp; AUTOAPRENDIZAJE</b>\n",
        f"Última actualización: <code>{_esc(upd)} UTC</code>\n",
        f"🔒 Congeladas totales: <b>{int(lf.get('total_frozen', 0)):,}</b>",
        f"⏳ Pendientes por jugar: <b>{int(lf.get('pending', 0)):,}</b>",
        f"📝 Calificadas post-juego: <b>{int(lf.get('graded', 0)):,}</b>",
        f"⚪ Anuladas / VOID: <b>{int(lf.get('void', 0)):,}</b>",
        f"🎯 Acierto en vivo: <b>{float(lf.get('hit_rate', 0)):.1f}%</b>",
        f"💰 ROI Real ({int(lf.get('real_odds_bets', 0))} con cuota externa): <b>{roi_str}{units_str}</b>",
    ]
    if b_line:
        lines.append(b_line)
    lines.append("\n<i>Regla de honestidad: solo se reporta ROI donde existen cuotas reales de casas externas.</i>")
    return "\n".join(lines)


def cmd_partido(query: str) -> str:
    q = str(query or "").strip()
    if not q:
        return "✍️ Escribe tu consulta después de <code>/partido</code> o mándame el nombre del partido directamente.\nEj: <i>\"Aston Villa vs Leeds\"</i>"
    from ai_assistant_engine import answer_user_instruction
    raw = answer_user_instruction(q)
    return _md_to_tg_html(raw)


def _dispatch(key: str, arg: str = "") -> Tuple[str, Optional[Dict[str, Any]]]:
    k = key.lower().strip()
    if k in ("start", "menu", "hoy"):
        return cmd_hoy(), main_menu_keyboard()
    if k == "futbol":
        return cmd_futbol(), main_menu_keyboard()
    if k == "nba":
        return cmd_nba(), main_menu_keyboard()
    if k == "nfl":
        return cmd_nfl(), main_menu_keyboard()
    if k == "parlay":
        return cmd_parlay(), main_menu_keyboard()
    if k == "escalera":
        return cmd_escalera(), main_menu_keyboard()
    if k == "sniper":
        return cmd_sniper(), main_menu_keyboard()
    if k == "xi":
        return cmd_xi(), main_menu_keyboard()
    if k == "auditoria":
        return cmd_auditoria(), main_menu_keyboard()
    if k == "balance":
        return cmd_balance(), main_menu_keyboard()
    if k == "partido":
        return cmd_partido(arg), main_menu_keyboard()
    return cmd_partido(f"{key} {arg}".strip()), main_menu_keyboard()


def handle_update(token: str, update: Dict[str, Any], allowed_chat_ids: Optional[List[str]] = None) -> bool:
    """Procesa un update de Telegram (comando, botón inline o pregunta libre)."""
    allowed_set = {str(x).strip() for x in (allowed_chat_ids or []) if str(x).strip()}

    if "callback_query" in update:
        cb = update["callback_query"] or {}
        cb_id = str(cb.get("id", ""))
        msg = cb.get("message") or {}
        chat_id = str((msg.get("chat") or {}).get("id", ""))
        if allowed_set and chat_id not in allowed_set:
            answer_callback_query(token, cb_id, "No autorizado.")
            return False
        data = str(cb.get("data", ""))
        if data.startswith("cb:"):
            answer_callback_query(token, cb_id, "Cargando...")
            action = data[3:]
            text, kb = _dispatch(action)
            return send_tg_message(token, chat_id, text, reply_markup=kb)
        answer_callback_query(token, cb_id)
        return False

    msg = update.get("message") or update.get("edited_message")
    if not isinstance(msg, dict):
        return False
    chat_id = str((msg.get("chat") or {}).get("id", ""))
    raw_text = str(msg.get("text", "")).strip()
    if not chat_id or not raw_text:
        return False

    if allowed_set and chat_id not in allowed_set:
        send_tg_message(
            token,
            chat_id,
            f"🔒 Este bot es privado.\nTu Chat ID es: <code>{_esc(chat_id)}</code>\nAgrégalo a <code>TELEGRAM_CHAT_ID</code> en Secrets.",
        )
        return False

    if raw_text.startswith("/"):
        parts = raw_text[1:].split(None, 1)
        cmd = parts[0].split("@")[0].lower()
        arg = parts[1] if len(parts) > 1 else ""
        text, kb = _dispatch(cmd, arg)
    else:
        text, kb = _dispatch("partido", raw_text)
    return send_tg_message(token, chat_id, text, reply_markup=kb)


def run_polling_loop(token: str, allowed_chat_ids: Optional[List[str]] = None) -> None:
    global _BOT_LAST_STATUS
    offset = 0
    backoff = 5
    _BOT_LAST_STATUS = "running"
    print("[TG-BOT] Polling 24/7 iniciado.")
    while True:
        try:
            res = tg_api_call(
                token,
                "getUpdates",
                {"offset": offset, "timeout": 25, "allowed_updates": ["message", "callback_query"]},
                timeout=35,
            )
            backoff = 5
            _BOT_LAST_STATUS = "running"
            for upd in res.get("result") or []:
                uid = int(upd.get("update_id", 0))
                if uid >= offset:
                    offset = uid + 1
                try:
                    handle_update(token, upd, allowed_chat_ids=allowed_chat_ids)
                except Exception as inner_e:
                    print(f"[TG-BOT] Handler error update={uid}: {inner_e}")
        except urllib.error.HTTPError as e:
            if e.code == 409:
                # Rolling restart en Streamlit Cloud: otra instancia aún sostiene getUpdates
                _BOT_LAST_STATUS = "waiting_409"
                time.sleep(15)
            else:
                _BOT_LAST_STATUS = f"http_{e.code}"
                time.sleep(backoff)
                backoff = min(30, backoff * 2)
        except Exception as e:
            _BOT_LAST_STATUS = "retrying"
            print(f"[TG-BOT] Poll retry ({e})")
            time.sleep(backoff)
            backoff = min(30, backoff * 2)


def start_bot_background_thread(token: str, allowed_chat_ids: Optional[List[str]] = None) -> bool:
    """Inicia el bot interactivo una sola vez por proceso (daemon thread singleton)."""
    global _BOT_THREAD_STARTED
    if not token:
        return False
    with _BOT_THREAD_LOCK:
        if _BOT_THREAD_STARTED:
            return True
        _BOT_THREAD_STARTED = True

    def _boot():
        try:
            setup_bot_profile(token)
        except Exception:
            pass
        run_polling_loop(token, allowed_chat_ids=allowed_chat_ids)

    t = threading.Thread(target=_boot, name="alfra-tg-bot", daemon=True)
    t.start()
    return True


def send_briefing(token: str, chat_ids: List[str]) -> bool:
    ok = True
    txt = "🌅 <b>BUENOS DÍAS — BRIEFING ALFRA QUANT</b>\n\n" + cmd_hoy()
    kb = main_menu_keyboard()
    for cid in chat_ids:
        ok = send_tg_message(token, cid, txt, reply_markup=kb) and ok
    return ok


def send_night_audit(token: str, chat_ids: List[str]) -> bool:
    ok = True
    txt = "🌙 <b>CIERRE NOCTURNO — AUDITORÍA &amp; BALANCE</b>\n\n" + cmd_auditoria() + "\n\n" + cmd_balance()
    kb = main_menu_keyboard()
    for cid in chat_ids:
        ok = send_tg_message(token, cid, txt, reply_markup=kb) and ok
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description="ALFRA QUANT Full Interactive Telegram Bot")
    parser.add_argument("--serve", action="store_true", help="Inicia polling interactivo 24/7")
    parser.add_argument("--setup", action="store_true", help="Registra comandos y botón Mini App en Telegram")
    parser.add_argument("--briefing", action="store_true", help="Envía briefing matutino completo")
    parser.add_argument("--night-audit", action="store_true", help="Envía auditoría nocturna y balance real")
    parser.add_argument("--test", action="store_true", help="Configura el bot y envía menú interactivo de prueba")
    args = parser.parse_args()

    token, chat_ids = _get_creds()
    if not token:
        print("[TG-BOT] Falta TELEGRAM_BOT_TOKEN en variables de entorno / Secrets.")
        return 1

    if args.setup:
        ok = setup_bot_profile(token)
        print(f"[TG-BOT] Setup profile: {'OK' if ok else 'ERROR'}")
        return 0 if ok else 1

    if args.test:
        setup_bot_profile(token)
        if not chat_ids:
            print("[TG-BOT] Falta TELEGRAM_CHAT_ID.")
            return 1
        now_lbl = datetime.now(CDMX_TZ).strftime("%d/%m/%Y %H:%M CDMX")
        msg = (
            "✅ <b>ALFRA QUANT — Bot Completo Activado</b>\n\n"
            f"🕒 {_esc(now_lbl)}\n"
            "Ya tienes TODO el sistema aquí dentro:\n"
            "• ⚽ Fútbol (26 ligas) · 🏀 NBA/NCAAB · 🏈 NFL/NCAAF\n"
            "• 🎟️ Parlays · 🪜 Escalera · 💎 Sniper +EV\n"
            "• 📋 Alertas automáticas de XI titular y Árbitro (cada 15 min)\n"
            "• ✅ Auditoría en vivo · 🧠 Balance real · 🤖 Chat IA libre\n"
            "• 🌐 Botón nativo <b>Abrir ALFRA</b> para abrir el dashboard completo como Mini App"
        )
        ok = all(send_tg_message(token, cid, msg, reply_markup=main_menu_keyboard()) for cid in chat_ids)
        print(f"[TG-BOT] Test menu sent: {'OK' if ok else 'ERROR'}")
        return 0 if ok else 1

    if args.briefing:
        if not chat_ids:
            print("[TG-BOT] Falta TELEGRAM_CHAT_ID.")
            return 1
        ok = send_briefing(token, chat_ids)
        return 0 if ok else 1

    if args.night_audit:
        if not chat_ids:
            print("[TG-BOT] Falta TELEGRAM_CHAT_ID.")
            return 1
        ok = send_night_audit(token, chat_ids)
        return 0 if ok else 1

    if args.serve:
        setup_bot_profile(token)
        run_polling_loop(token, allowed_chat_ids=chat_ids)
        return 0

    print(cmd_hoy())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
