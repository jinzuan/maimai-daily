"""可被模型定义的虚拟天气/预报/误差；有界声明式，不执行代码。"""
from __future__ import annotations

import copy
import math
from typing import Any

from maimai_daily.world_utils import ID_RE, _text

EFFECT_LIMITS = {
    "wetness_per_hour": (0.0, 2.0),
    "hygiene_per_hour": (-0.5, 0.5),
    "cleanliness_per_hour": (-0.5, 0.5),
    "body_temp_per_hour": (-0.5, 0.5),
    "dry_multiplier": (0.0, 2.0),
}


def _number(value: Any, low: float, high: float, code: str) -> float:
    if type(value) not in (int, float) or not math.isfinite(float(value)):
        raise ValueError(code)
    if not low <= float(value) <= high:
        raise ValueError(code)
    return float(value)


def _effects(value: Any) -> dict[str, float]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("bad_weather_effects")
    out = {}
    for key, raw in value.items():
        if key not in EFFECT_LIMITS:
            raise ValueError("unknown_weather_effect")
        low, high = EFFECT_LIMITS[key]
        out[key] = _number(raw, low, high, "bad_weather_effect_value")
    return out


class WorldWeatherMixin:
    def define_weather(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("bad_payload")
        wid = _text(payload.get("id"), 32)
        if not ID_RE.match(wid) or len(self.data.get("weather_defs", {})) >= 100:
            raise ValueError("bad_weather_id")
        name = _text(payload.get("name"), 40) or wid
        effects = _effects(payload.get("effects"))
        entry = {"id": wid, "name": name, "text": _text(payload.get("text"), 40) or name,
                 "temp_c": None, "humidity": None, "effects": effects}
        for key in ("temp_c", "humidity"):
            if payload.get(key) is not None:
                low, high = (-60, 60) if key == "temp_c" else (0, 100)
                entry[key] = _number(payload[key], low, high, "bad_weather_value")
        self.data.setdefault("weather_defs", {})[wid] = entry
        return copy.deepcopy(entry)

    def _weather_snapshot(self, payload: dict[str, Any], now: float) -> dict[str, Any]:
        wid = _text(payload.get("kind"), 32) or "virtual"
        base = copy.deepcopy(self.data.get("weather_defs", {}).get(wid, {}))
        text = _text(payload.get("text"), 40) or base.get("text") or wid
        effects = _effects(payload.get("effects")) if "effects" in payload else base.get("effects", {})
        snap = {"kind": wid, "text": text,
                "temp_c": base.get("temp_c"), "humidity": base.get("humidity"),
                "effects": effects, "fetched_at": now}
        for key in ("temp_c", "humidity"):
            if payload.get(key) is not None:
                low, high = (-60, 60) if key == "temp_c" else (0, 100)
                snap[key] = _number(payload[key], low, high, "bad_weather_value")
        return snap

    def set_weather(self, payload: dict[str, Any], now: float) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("bad_payload")
        snap = self._weather_snapshot(payload, now)
        snap["source"] = "virtual"
        self.data["weather"] = snap
        return copy.deepcopy(snap)

    def set_weather_forecast(self, entries: list[dict[str, Any]], now: float) -> list[dict[str, Any]]:
        if not isinstance(entries, list) or len(entries) > 24:
            raise ValueError("bad_forecast")
        forecast = []
        for entry in entries:
            if not isinstance(entry, dict):
                raise ValueError("bad_forecast_entry")
            at = _number(entry.get("at"), 0, 10 ** 12, "bad_forecast_at")
            if at < now:
                raise ValueError("forecast_in_past")
            snap = self._weather_snapshot(entry, now)
            snap["at"] = at
            forecast.append(snap)
        forecast.sort(key=lambda x: x["at"])
        self.data["weather_forecast"] = forecast
        return copy.deepcopy(forecast)

    def advance_weather(self, now: float) -> None:
        due = [x for x in self.data.get("weather_forecast", []) if x.get("at", 0) <= now]
        if not due:
            return
        latest = due[-1]
        current = copy.deepcopy(latest)
        current["fetched_at"] = now
        current["source"] = "virtual_forecast"
        current.pop("at", None)
        self.data["weather"] = current

    def weather_forecast(self, now: float) -> dict[str, Any]:
        rules = self.get_rules().get("weather", {})
        return {"current": copy.deepcopy(self.data.get("weather")),
                "upcoming": copy.deepcopy([x for x in self.data.get("weather_forecast", [])
                                           if x.get("at", 0) >= now]),
                "confidence": {"temp_error_c": float(rules.get("forecast_temp_error_c", 1.5)),
                               "probability_error": float(rules.get("forecast_probability_error", 0.1))}}
