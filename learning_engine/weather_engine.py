"""
weather_engine.py - Clima en vivo (viento, lluvia, temperatura) vía Open-Meteo (gratuito, sin API key).
"""
import os
import json
import urllib.request
import urllib.parse
from typing import Any, Dict

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
os.makedirs(DATA_DIR, exist_ok=True)
COORDS_CACHE_FILE = os.path.join(DATA_DIR, "city_coords_cache.json")
WEATHER_CACHE_FILE = os.path.join(DATA_DIR, "weather_cache.json")

_SKIP_CITIES = {"", "sede oficial", "arena oficial", "estadio oficial", "neutral", "tbd"}


def _load_json(path: str) -> Dict[str, Any]:
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_json(path: str, data: Dict[str, Any]) -> None:
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except Exception:
        pass


def get_match_weather(
    city: str,
    date_str: str,
    hour_local: int = 15,
    is_dome: bool = False,
) -> Dict[str, Any]:
    """
    Obtiene clima horario para la ciudad y fecha YYYYMMDD del partido.
    Si es estadio cerrado (`is_dome=True`) o no hay conexión, falla limpio sin bloquear.
    """
    default_out = {"is_dome": bool(is_dome), "wind_kph": 0.0, "precip_prob": 0.0, "temp_c": 20.0, "available": False}
    if is_dome:
        return default_out
    c_clean = str(city or "").strip()
    if c_clean.lower() in _SKIP_CITIES or len(str(date_str)) != 8:
        return default_out

    try:
        h_idx = max(0, min(23, int(hour_local)))
    except Exception:
        h_idx = 15

    w_cache = _load_json(WEATHER_CACHE_FILE)
    ck = f"{c_clean.lower()}|{date_str}|{h_idx}"
    if ck in w_cache:
        return dict(w_cache[ck])

    coords_cache = _load_json(COORDS_CACHE_FILE)
    c_key = c_clean.lower()
    if c_key not in coords_cache:
        try:
            q = urllib.parse.quote(c_clean)
            g_url = f"https://geocoding-api.open-meteo.com/v1/search?name={q}&count=1&format=json"
            req = urllib.request.Request(g_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=5) as r:
                gd = json.loads(r.read().decode("utf-8"))
            res = (gd.get("results") or [])
            if res:
                coords_cache[c_key] = {"lat": float(res[0]["latitude"]), "lon": float(res[0]["longitude"])}
                _save_json(COORDS_CACHE_FILE, coords_cache)
        except Exception:
            return default_out

    if c_key not in coords_cache:
        return default_out

    lat = coords_cache[c_key]["lat"]
    lon = coords_cache[c_key]["lon"]
    iso_d = f"{date_str[:4]}-{date_str[4:6]}-{date_str[6:]}"
    try:
        f_url = (
            f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
            f"&hourly=temperature_2m,precipitation_probability,wind_speed_10m"
            f"&start_date={iso_d}&end_date={iso_d}&timezone=auto"
        )
        req = urllib.request.Request(f_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=6) as r:
            fd = json.loads(r.read().decode("utf-8"))
        hr = fd.get("hourly") or {}
        temps = hr.get("temperature_2m") or []
        precs = hr.get("precipitation_probability") or []
        winds = hr.get("wind_speed_10m") or []
        if h_idx < len(winds) and winds[h_idx] is not None:
            out = {
                "is_dome": False,
                "wind_kph": round(float(winds[h_idx]), 1),
                "precip_prob": round(float(precs[h_idx] if h_idx < len(precs) and precs[h_idx] is not None else 0.0), 1),
                "temp_c": round(float(temps[h_idx] if h_idx < len(temps) and temps[h_idx] is not None else 18.0), 1),
                "available": True,
            }
            w_cache[ck] = out
            _save_json(WEATHER_CACHE_FILE, w_cache)
            return out
    except Exception:
        pass
    return default_out
