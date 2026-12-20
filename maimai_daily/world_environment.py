"""v0.24 房间微气候底座：温度/湿度/CO₂/O₂/PM2.5；同一 WorldStore，不造平行系统。"""
from __future__ import annotations

import math
from typing import Any

TEMP_MIN_C = -20.0
TEMP_MAX_C = 45.0
HUMIDITY_MIN = 5.0
HUMIDITY_MAX = 95.0
CO2_MIN_PPM = 350.0
CO2_MAX_PPM = 5000.0
O2_MIN_PERCENT = 19.0
O2_MAX_PERCENT = 21.0
PM25_MIN = 0.0
PM25_MAX = 500.0
CO2_OUTDOOR_PPM = 420.0


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def outdoor_reference(store: Any, now: float, month: int, hour: int) -> dict[str, Any]:
    """室外基准：天气新鲜用天气，否则季节+时段；CO₂/PM2.5 用缺省或顶层设置。"""
    rules = store.get_rules()["ambient"]
    weather = store.data.get("weather") if isinstance(store.data.get("weather"), dict) else {}
    fresh = bool(weather) and now - float(weather.get("fetched_at") or 0) < 3600
    temps = weather.get("temp_c") if fresh else None
    if temps is None:
        base = float(rules["month_base_temp"][(int(month) - 1) % 12])
        phase = (int(hour) - float(rules["diurnal_peak_hour"]) + 6.0) / 24.0 * 2 * math.pi
        temps = round(base + float(rules["diurnal_amplitude"]) * math.sin(phase), 1)
    temp = _clamp(float(temps), TEMP_MIN_C, TEMP_MAX_C)
    hum = weather.get("humidity") if fresh else None
    if hum is None:
        hum = rules.get("outdoor_humidity_default", 55.0)
    hum = _clamp(float(hum), HUMIDITY_MIN, HUMIDITY_MAX)
    source = "weather" if fresh and weather.get("temp_c") is not None else "seasonal_fallback"
    return {"temp_c": round(temp, 1), "humidity": round(hum, 1),
            "co2_ppm": float(store.data.get("outdoor_co2_ppm", CO2_OUTDOOR_PPM)),
            "pm25_ug_m3": _clamp(float(store.data.get("outdoor_pm25_ug_m3", 25.0)),
                                 PM25_MIN, PM25_MAX),
            "source": source}


def _env(scene: dict[str, Any]) -> dict[str, Any] | None:
    env = scene.get("environment") if isinstance(scene, dict) else None
    return env if isinstance(env, dict) else None


def effective_window_ach(scene: dict[str, Any], env: dict[str, Any], out_temp: float) -> float:
    """开窗换气：温差越大对流越快（0.55–1.45×，软模拟不是 CFD）。"""
    from maimai_daily.world_facilities import window_ach
    base = window_ach(scene)
    if base <= 0:
        return 0.0
    try:
        inside = float(env.get("temp_c", out_temp))
    except (TypeError, ValueError):
        inside = float(out_temp)
    delta = abs(inside - float(out_temp))
    return round(base * (0.55 + 0.45 * min(2.0, delta / 10.0)), 2)


def advance_environments(store: Any, now: float, month: int, hour: int) -> int:
    """对已存在的 environment 做一次一阶松弛；没有 environment 的场景完全不碰。"""
    out = outdoor_reference(store, now, month, hour)
    from maimai_daily.world_facilities import apply_facility_effects, has_active_heating
    changed = 0
    for scene in (store.data.get("scenes") or {}).values():
        env = _env(scene)
        if not env:
            continue
        last = float(env.get("updated_at") or now)
        dt_h = _clamp((now - last) / 3600.0, 0.0, 24.0)
        if dt_h <= 0:
            continue
        win_ach = effective_window_ach(scene, env, out["temp_c"])
        ach = _clamp(float(env.get("ach", 0.4) or 0.4) + win_ach, 0.05, 20.0)
        temp = float(env.get("temp_c", out["temp_c"]))
        heat_guard = (0.05 if has_active_heating(scene, temp=temp, month=month)
                      and win_ach <= 0 else 1.0)
        cool = math.exp(-min(1.0, float(env.get("temp_rate_per_h", 0.06) or 0.06)
                              * heat_guard * dt_h))
        env["temp_c"] = round(_clamp(out["temp_c"] + (temp - out["temp_c"]) * cool,
                                     TEMP_MIN_C, TEMP_MAX_C), 3)
        hum = float(env.get("humidity", out["humidity"]))
        env["humidity"] = round(_clamp(out["humidity"] + (hum - out["humidity"]) * math.exp(-ach * dt_h),
                                       HUMIDITY_MIN, HUMIDITY_MAX), 2)
        co2 = float(env.get("co2_ppm", CO2_OUTDOOR_PPM))
        source = float(env.get("co2_source_per_h", 0.0) or 0.0)
        co2 = out["co2_ppm"] + (co2 - out["co2_ppm"]) * math.exp(-ach * dt_h) + source * dt_h
        env["co2_ppm"] = round(_clamp(co2, CO2_MIN_PPM, CO2_MAX_PPM), 2)
        env["o2_percent"] = round(_clamp(20.9 - max(0.0, env["co2_ppm"] - 420.0) * 0.00035,
                                         O2_MIN_PERCENT, O2_MAX_PERCENT), 3)
        pm = float(env.get("pm25_ug_m3", out["pm25_ug_m3"]))
        pm = out["pm25_ug_m3"] + (pm - out["pm25_ug_m3"]) * math.exp(-ach * dt_h)
        env["pm25_ug_m3"] = round(_clamp(pm, PM25_MIN, PM25_MAX), 2)
        apply_facility_effects(scene, env, dt_h, month=month)
        env["updated_at"] = float(now)
        env["source"] = "drift"
        changed += 1
    return changed


def environment_summary(store: Any, scene_id: str, now: float,
                        month: int, hour: int) -> dict[str, Any] | None:
    """观察层用：室内 environment + 室外基准 + 是否过期/缺数据。"""
    scene = (store.data.get("scenes") or {}).get(scene_id) or {}
    env = _env(scene)
    out = outdoor_reference(store, now, month, hour)
    if not env:
        return {"available": False, "reason": "no_environment",
                "outdoor": out, "updated_at": None, "stale": False}
    updated = float(env.get("updated_at") or 0)
    return {"available": True, "indoor": dict(env), "outdoor": out,
            "updated_at": updated, "stale": bool(updated and now - updated > 7200),
            "source": env.get("source") or "environment"}


def environment_feel_text(summary: dict[str, Any]) -> str:
    """给模型/角色的只有体感，不含 ppm/温湿度数值。"""
    if not isinstance(summary, dict) or not summary.get("available"):
        return "屋里没什么明显的气味或冷暖变化。"
    env = summary.get("indoor") or {}
    try:
        temp = float(env.get("temp_c", 22.0))
        hum = float(env.get("humidity", 50.0))
        co2 = float(env.get("co2_ppm", 500.0))
        pm = float(env.get("pm25_ug_m3", 10.0))
    except (TypeError, ValueError):
        return "屋里环境说不上来有什么特别的感觉。"
    parts = []
    if temp <= 15:
        parts.append("屋里冷飕飕的，手脚有点发凉")
    elif temp <= 18:
        parts.append("屋里有点凉")
    elif temp >= 31:
        parts.append("屋里热得发闷，身上有点出汗")
    elif temp >= 27:
        parts.append("屋里有点热")
    if co2 >= 1500:
        parts.append("空气闷得头有点沉，想开窗透口气")
    elif co2 >= 1000:
        parts.append("空气有点闷，想通通风")
    if pm >= 75:
        parts.append("空气灰蒙蒙的，嗓子不太舒服")
    elif pm >= 35:
        parts.append("空气有点浑浊")
    if hum < 30:
        parts.append("空气干干的，喉咙有点紧")
    elif hum > 75:
        parts.append("空气潮乎乎的，身上有点黏")
    return "；".join(parts) or "空气挺清爽的，呼吸顺畅，温度也舒服。"


def apply_environment_effects(state: Any, env: dict[str, Any], dt_h: float,
                              asleep: bool = False) -> dict[str, float]:
    """房间环境 → 既有 needs/cognition/sleep 的小量有界耦合，不诊断。"""
    if not isinstance(env, dict) or dt_h <= 0:
        return {}
    hours = _clamp(float(dt_h), 0.0, 12.0)
    temp = float(env.get("temp_c", 22.0) or 22.0)
    hum = float(env.get("humidity", 50.0) or 50.0)
    co2 = float(env.get("co2_ppm", 500.0) or 500.0)
    pm = float(env.get("pm25_ug_m3", 10.0) or 10.0)
    cold = max(0.0, 16.0 - temp) / 10.0
    hot = max(0.0, temp - 28.0) / 10.0
    dry = max(0.0, 30.0 - hum) / 30.0
    damp = max(0.0, hum - 70.0) / 30.0
    stuffy = min(3.0, max(0.0, co2 - 1000.0) / 1000.0)
    dusty = min(3.0, max(0.0, pm - 35.0) / 35.0)
    strain = 0.02 * cold + 0.03 * hot + 0.01 * dry + 0.01 * damp + 0.008 * stuffy + 0.008 * dusty
    if strain <= 0:
        return {"strain": 0.0}
    energy_drop = min(0.05, 0.02 * strain * hours)
    stress_up = min(0.05, 0.015 * strain * hours)
    mood_drop = min(0.03, 0.01 * strain * hours)
    state.energy = round(_clamp(float(state.energy) - energy_drop, 0.0, 1.0), 6)
    state.stress = round(_clamp(float(state.stress) + stress_up, 0.0, 1.0), 6)
    state.mood = round(_clamp(float(state.mood) - mood_drop, 0.0, 1.0), 6)
    from maimai_daily.vitals import ensure_brain
    regions = ensure_brain(state)
    regions["prefrontal"] = round(_clamp(float(regions.get("prefrontal", 0.0))
                                        + min(0.04, 0.01 * strain * hours), 0.0, 1.0), 6)
    if asleep and hasattr(state, "sleep") and hasattr(state.sleep, "quality"):
        state.sleep.quality = round(_clamp(float(state.sleep.quality)
                                           - min(0.1, 0.01 * strain * hours), 0.2, 1.0), 6)
    return {"strain": round(strain, 4), "energy_drop": round(energy_drop, 4),
            "stress_up": round(stress_up, 4), "mood_drop": round(mood_drop, 4)}
