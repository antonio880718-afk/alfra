"""
daily_loop.py - Ciclo diario autónomo:
  1) Descarga marcadores de ayer + calendarios de hoy/mañana + CSVs Football-Data.
  2) Califica predicciones congeladas pendientes (`grade_pending_predictions`).
  3) Recalcula calibración walk-forward y pesos de mercados (`recalibrate_all`).
  4) Congela predicciones nuevas antes del inicio del juego (`freeze_daily_predictions`).

Uso:
  python -m learning_engine.daily_loop [--no-network] [--date YYYYMMDD]
"""
import os
import sys
import argparse
import urllib.request
from datetime import datetime, timezone, timedelta

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CDMX_TZ = timezone(timedelta(hours=-6))

from .grader import grade_pending_predictions
from .calibrator import recalibrate_all, refresh_report_live_section
from .feature_learner import train_feature_models
from .nba_l5_updater import update_nba_l5_rosters
from .ledger import freeze_daily_predictions


def _refresh_football_data_csvs():
    """Actualiza los CSV de temporada 26/27 y fixtures.csv desde football-data.co.uk."""
    sa_dir = os.path.join(ROOT_DIR, "sports_analyzer")
    if sa_dir not in sys.path:
        sys.path.insert(0, sa_dir)
    import soccer_quant_model as sqm

    headers = {"User-Agent": "Mozilla/5.0"}
    data_dir = os.path.join(sa_dir, "data")
    ok = 0
    for cid in sorted(set(sqm.CSV_MAP.values())):
        url = f"https://www.football-data.co.uk/mmz4281/2627/{cid}.csv"
        dest = os.path.join(data_dir, f"2627_{cid}.csv")
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=12) as r:
                raw = r.read()
                if len(raw) > 200 and b"HomeTeam" in raw:
                    with open(dest, "wb") as f:
                        f.write(raw)
                    ok += 1
        except Exception:
            pass
    try:
        req = urllib.request.Request("https://www.football-data.co.uk/fixtures.csv", headers=headers)
        with urllib.request.urlopen(req, timeout=12) as r:
            raw = r.read()
            if len(raw) > 200 and b"HomeTeam" in raw:
                with open(os.path.join(data_dir, "fd_fixtures.csv"), "wb") as f:
                    f.write(raw)
    except Exception:
        pass
    print(f"[daily_loop] Football-Data CSVs refrescados: {ok}/{len(set(sqm.CSV_MAP.values()))}")


def _sync_network_feeds(today_str: str, yesterday_str: str, tomorrow_str: str):
    sa_dir = os.path.join(ROOT_DIR, "sports_analyzer")
    nba_dir = os.path.join(ROOT_DIR, "nba_analyzer")
    nfl_dir = os.path.join(ROOT_DIR, "nfl_analyzer")
    for p in (sa_dir, nba_dir, nfl_dir):
        if p not in sys.path:
            sys.path.insert(0, p)

    try:
        from live_espn_audit_sync import sync_soccer_date_from_espn
        from hourly_slots_engine import get_chronological_slots
        sync_soccer_date_from_espn(yesterday_str, force=True)
        get_chronological_slots(today_str)
        sync_soccer_date_from_espn(today_str, force=True)
        get_chronological_slots(tomorrow_str)
    except Exception as e:
        print(f"[daily_loop] Soccer sync note: {e}")

    try:
        from live_nba_audit_sync import sync_nba_date_from_espn
        sync_nba_date_from_espn(yesterday_str)
        sync_nba_date_from_espn(today_str)
        sync_nba_date_from_espn(tomorrow_str)
    except Exception as e:
        print(f"[daily_loop] NBA sync note: {e}")

    try:
        from live_nfl_audit_sync import sync_nfl_date_from_espn
        sync_nfl_date_from_espn(yesterday_str)
        sync_nfl_date_from_espn(today_str)
        sync_nfl_date_from_espn(tomorrow_str)
    except Exception as e:
        print(f"[daily_loop] NFL sync note: {e}")

    _refresh_football_data_csvs()
    # Re-sincronizar fechas pasadas (últimos 7 días) con predicciones aún pendientes
    try:
        from .grader import _load_jsonl, LEDGER_FILE, GRADES_FILE
        _graded_ids = {g["pred_id"] for g in _load_jsonl(GRADES_FILE) if "pred_id" in g}
        _min_dt = (datetime.strptime(today_str, "%Y%m%d") - timedelta(days=7)).strftime("%Y%m%d")
        _stuck_dates = {}
        for _p in _load_jsonl(LEDGER_FILE):
            _dt_p = str(_p.get("date", ""))
            if _p.get("pred_id") not in _graded_ids and _min_dt <= _dt_p < yesterday_str:
                _stuck_dates.setdefault(str(_p.get("sport", "")).lower(), set()).add(_dt_p)
        if _stuck_dates.get("nba"):
            from live_nba_audit_sync import sync_nba_date_from_espn
            for _sd in sorted(_stuck_dates["nba"]):
                print(f"[daily_loop] Re-sync stuck NBA date: {_sd}")
                sync_nba_date_from_espn(_sd)
        if _stuck_dates.get("nfl"):
            from live_nfl_audit_sync import sync_nfl_date_from_espn
            for _sd in sorted(_stuck_dates["nfl"]):
                print(f"[daily_loop] Re-sync stuck NFL date: {_sd}")
                sync_nfl_date_from_espn(_sd)
        if _stuck_dates.get("soccer"):
            from live_espn_audit_sync import sync_soccer_date_from_espn
            for _sd in sorted(_stuck_dates["soccer"]):
                print(f"[daily_loop] Re-sync stuck Soccer date: {_sd}")
                sync_soccer_date_from_espn(_sd, force=True)
    except Exception as _e_st:
        print(f"[daily_loop] Stuck dates sync note: {_e_st}")
    try:
        l5_res = update_nba_l5_rosters()
        print(f"[daily_loop] NBA L5 rosters actualizados: {l5_res}")
    except Exception as e:
        print(f"[daily_loop] NBA L5 note: {e}")


def run_daily_loop(date_str: str = None, no_network: bool = False) -> dict:
    base_dt = datetime.strptime(date_str, "%Y%m%d") if date_str else datetime.now(CDMX_TZ)
    today_str = base_dt.strftime("%Y%m%d")
    yesterday_str = (base_dt - timedelta(days=1)).strftime("%Y%m%d")
    tomorrow_str = (base_dt + timedelta(days=1)).strftime("%Y%m%d")

    print(f"[daily_loop] Fecha CDMX: {today_str} (ayer={yesterday_str}, mañana={tomorrow_str}, network={not no_network})")

    if not no_network:
        _sync_network_feeds(today_str, yesterday_str, tomorrow_str)

    grade_res = grade_pending_predictions()
    print(f"[daily_loop] Calificación pendientes: {grade_res}")

    report = recalibrate_all(bootstrap_oos=True)
    ml_res = train_feature_models()
    print(
        f"[daily_loop] Recalibración completa: {len(report.get('walkforward_summary', []))} mercados evaluados | "
        f"ML activos: {ml_res.get('active_ml', 0)}/{ml_res.get('total_markets', 0)} | "
        f"Live frozen: {report.get('live_frozen_summary')}"
    )

    f_today = freeze_daily_predictions(today_str)
    f_tmrw = freeze_daily_predictions(tomorrow_str)
    print(f"[daily_loop] Congeladas hoy={f_today} | mañana={f_tmrw}")
    report = refresh_report_live_section()

    return {
        "date": today_str,
        "graded": grade_res,
        "frozen_today": f_today,
        "frozen_tomorrow": f_tmrw,
        "live_summary": report.get("live_frozen_summary"),
        "markets_calibrated": len(report.get("walkforward_summary", [])),
    }


def main():
    parser = argparse.ArgumentParser(description="ALFRA Self-Learning Daily Loop")
    parser.add_argument("--date", type=str, default=None, help="Fecha base CDMX YYYYMMDD")
    parser.add_argument("--no-network", action="store_true", help="Omitir descargas de red")
    args = parser.parse_args()
    run_daily_loop(date_str=args.date, no_network=args.no_network)


if __name__ == "__main__":
    main()
