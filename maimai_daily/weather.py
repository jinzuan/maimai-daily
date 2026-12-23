"""天气：Open-Meteo 免费源 + 短缓存；默认关，需显式配置后才请求。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable
import urllib.parse
import urllib.request

WMO_TEXT = {0: "晴", 1: "基本晴", 2: "多云", 3: "阴", 45: "雾", 48: "雾凇",
            51: "小毛毛雨", 53: "毛毛雨", 55: "大毛毛雨", 61: "小雨", 63: "中雨",
            65: "大雨", 71: "小雪", 73: "中雪", 75: "大雪", 80: "阵雨", 81: "较强阵雨",
            82: "强阵雨", 95: "雷雨", 96: "雷雨夹冰雹", 99: "强雷雨"}


def weather_text(code: int) -> str:
    return WMO_TEXT.get(int(code), f"天气代码{int(code)}")


def fetch_weather(latitude: float, longitude: float, timeout: float = 4.0) -> dict[str, Any]:
    """同步抓 Open-Meteo current_weather；异常时由调用方走缓存/失败分支。"""
    query = urllib.parse.urlencode({"latitude": latitude, "longitude": longitude,
                                    "current": ("temperature_2m,relative_humidity_2m,weather_code,"
                                                "wind_speed_10m,wind_direction_10m,is_day,"
                                                "precipitation"),
                                    "timezone": "auto"})
    url = "https://api.open-meteo.com/v1/forecast?" + query
    request = urllib.request.Request(url, headers={"User-Agent": "maimai-daily/0.4"})
    with urllib.request.urlopen(request, timeout=float(timeout)) as response:
        data = json.loads(response.read().decode("utf-8"))
    current = data.get("current") or data.get("current_weather") or {}
    code = int(current.get("weather_code", current.get("weathercode", -1)))
    return {"text": weather_text(code), "code": code,
            "temp_c": current.get("temperature_2m", current.get("temperature")),
            "wind_kmh": current.get("wind_speed_10m", current.get("windspeed")),
            "wind_dir_deg": current.get("wind_direction_10m"),
            "humidity": current.get("relative_humidity_2m"),
            "precipitation": current.get("precipitation"),
            "is_day": bool(current.get("is_day", 1)), "source": "open-meteo"}


def get_weather(cache_path: str | Path, now: float, *, latitude: float, longitude: float,
                ttl_seconds: int = 1800, timeout: float = 4.0,
                fetcher: Callable[[float, float, float], dict[str, Any]] | None = None) -> dict[str, Any] | None:
    """取当前天气：缓存新鲜则直接用，否则 fetch；失败返回旧缓存（stale=True）或 None。"""
    path = Path(cache_path)
    cached: dict[str, Any] = {}
    try:
        cached = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cached = {}
    fresh = (cached.get("now") and now - float(cached.get("now", 0)) < ttl_seconds
             and "weather" in cached and cached.get("latitude") == latitude
             and cached.get("longitude") == longitude)
    if fresh:
        return dict(cached["weather"], stale=False)
    try:
        weather = (fetcher or fetch_weather)(latitude, longitude, timeout)
        if not weather:
            raise ValueError("empty_weather")
        payload = {"now": float(now), "latitude": latitude, "longitude": longitude, "weather": weather}
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
        return dict(weather, stale=False)
    except (OSError, ValueError, TypeError):
        if cached.get("weather"):
            return dict(cached["weather"], stale=True)
        return None
