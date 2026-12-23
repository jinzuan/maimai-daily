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
DEFAULT_SEALED_ACH = 0.05
OCCUPANT_HEAT_W = 80.0
OCCUPANT_HUMIDITY_PER_H = 0.7
HEAT_GAIN_C_PER_W_H = 0.0012
# 常开设备的最小散热（W）；有 attrs.heat_w 或 attrs.power 的物件优先按实际值。
DEFAULT_DEVICE_HEAT_W = {"router": 6.0, "fridge": 18.0, "freezer": 24.0}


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
    wind = weather.get("wind_kmh") if fresh else None
    wind_dir = weather.get("wind_dir_deg") if fresh else None
    return {"temp_c": round(temp, 1), "humidity": round(hum, 1),
            "co2_ppm": float(store.data.get("outdoor_co2_ppm", CO2_OUTDOOR_PPM)),
            "pm25_ug_m3": _clamp(float(store.data.get("outdoor_pm25_ug_m3", 25.0)),
                                 PM25_MIN, PM25_MAX),
            "source": source, "wind_kmh": round(float(wind), 1) if wind is not None else 0.0,
            "wind_dir_deg": float(wind_dir) if wind_dir is not None else None,
            "wind_source": "weather" if wind is not None else "none"}


def _env(scene: dict[str, Any]) -> dict[str, Any] | None:
    env = scene.get("environment") if isinstance(scene, dict) else None
    return env if isinstance(env, dict) else None


def _window_wind_factor(scene: dict[str, Any], wind_kmh: float,
                        wind_dir_deg: float | None) -> float:
    """风(来自气象)如何放大开窗ACH：朝向×穿堂×狭管；0风=1。"""
    try:
        wind_mps = max(0.0, float(wind_kmh or 0.0)) / 3.6
    except (TypeError, ValueError):
        return 1.0
    if wind_mps <= 0:
        return 1.0
    windows = [o.get("attrs") or {} for o in (scene.get("objects") or {}).values()
               if isinstance(o, dict) and (o.get("attrs") or {}).get("openable")
               and (o.get("attrs") or {}).get("open")]
    if not windows:
        return 1.0
    factors = []
    for attrs in windows:
        orient = attrs.get("orientation_deg")
        if orient is None or wind_dir_deg is None:
            factors.append(0.75)
            continue
        try:
            diff = abs((float(wind_dir_deg) - float(orient) + 180.0) % 360.0 - 180.0)
            factors.append(0.55 + 0.45 * max(0.0, math.cos(math.radians(diff))))
        except (TypeError, ValueError):
            factors.append(0.75)
    orientation = sum(factors) / len(factors)
    cross = 1.15 if len(windows) >= 2 else 1.0
    try:
        channel = _clamp(float(scene.get("wind_channel_factor", 1.0) or 1.0), 0.5, 2.5)
    except (TypeError, ValueError):
        channel = 1.0
    return 1.0 + 0.5 * orientation * cross * channel * min(1.5, wind_mps / 4.0)


def effective_window_ach(scene: dict[str, Any], env: dict[str, Any], out_temp: float,
                         wind_kmh: float = 0.0, wind_dir_deg: float | None = None) -> float:
    """开窗换气：温差(烟囱效应)越大越快；再加天气风、朝向、穿堂、狭管（软模拟）。"""
    from maimai_daily.world_facilities import window_ach
    base = window_ach(scene)
    if base <= 0:
        return 0.0
    try:
        inside = float(env.get("temp_c", out_temp))
    except (TypeError, ValueError):
        inside = float(out_temp)
    delta = abs(inside - float(out_temp))
    stack = 0.55 + 0.45 * min(2.0, delta / 10.0)
    wind_factor = _window_wind_factor(scene, wind_kmh, wind_dir_deg)
    return round(base * stack * wind_factor, 2)


def _has_window(scene: dict[str, Any]) -> bool:
    return any(isinstance(o, dict) and (o.get("attrs") or {}).get("openable")
               for o in (scene.get("objects") or {}).values())


def effective_ach(scene: dict[str, Any], env: dict[str, Any], out_temp: float,
                  wind_kmh: float = 0.0, wind_dir_deg: float | None = None) -> float:
    """有窗且全关→低渗漏；开窗→基础ACH+窗ACH；无窗场景沿用旧 ach。"""
    base = _clamp(float(env.get("ach", 0.4) or 0.4), 0.05, 20.0)
    win_ach = effective_window_ach(scene, env, out_temp, wind_kmh, wind_dir_deg)
    if win_ach > 0:
        return _clamp(base + win_ach, 0.05, 20.0)
    if _has_window(scene):
        try:
            sealed = float(env.get("sealed_ach", DEFAULT_SEALED_ACH))
        except (TypeError, ValueError):
            sealed = DEFAULT_SEALED_ACH
        return _clamp(sealed, 0.01, 20.0)
    return base


def scene_occupant_count(store: Any, scene_id: str) -> int:
    """场景在场人数：她若在此 + 场景可选 occupants（其他在场者，纯模拟）。"""
    scenes = store.data.get("scenes") or {}
    scene = scenes.get(scene_id) or {}
    try:
        n = max(0, int(scene.get("occupants") or 0))
    except (TypeError, ValueError):
        n = 0
    cur = (store.data.get("current_location") or {}).get("location_id") or ""
    if cur == scene_id:
        n += 1
    return min(20, n)


def device_heat_sources(scene: dict[str, Any]) -> tuple[float, list[dict[str, Any]]]:
    """通电设备的额外散热；暖气由设施公式另算，不在此重复。"""
    total = 0.0
    rows: list[dict[str, Any]] = []
    for oid, obj in (scene.get("objects") or {}).items():
        if not isinstance(obj, dict):
            continue
        attrs = obj.get("attrs") or {}
        if attrs.get("heating_type"):
            continue
        raw = attrs.get("heat_w")
        if raw is None:
            raw = DEFAULT_DEVICE_HEAT_W.get(str(oid), 0.0)
        if attrs.get("power") is False or attrs.get("power") == 0:
            continue
        try:
            watts = max(0.0, float(raw or 0.0))
        except (TypeError, ValueError):
            watts = 0.0
        if watts <= 0:
            continue
        total += watts
        rows.append({"id": oid, "name": str(obj.get("name") or oid), "heat_w": round(watts, 1)})
    return round(total, 1), rows


def air_freshness(env: dict[str, Any]) -> float:
    """0–1 的粗粒度空气清新度（感觉用，不是传感器）。"""
    try:
        co2 = float(env.get("co2_ppm", 500.0) or 500.0)
        pm = float(env.get("pm25_ug_m3", 10.0) or 10.0)
        hum = float(env.get("humidity", 50.0) or 50.0)
        odor = _clamp(float(env.get("odor", 0.0) or 0.0), 0.0, 1.0)
    except (TypeError, ValueError):
        return 0.5
    co2_pen = _clamp((co2 - 550.0) / 1300.0, 0.0, 1.0) * 0.55
    pm_pen = _clamp(pm / 100.0, 0.0, 1.0) * 0.4
    hum_pen = min(1.0, abs(hum - 50.0) / 50.0) * 0.12
    return round(_clamp(1.0 - co2_pen - pm_pen - hum_pen - odor * 0.5, 0.0, 1.0), 3)


def add_odor(env: dict[str, Any], amount: float, note: str = "") -> None:
    """把气味源叠进环境（做饭/垃圾等以后可直接调用；随时间随通风衰减）。"""
    cur = _clamp(float(env.get("odor", 0.0) or 0.0), 0.0, 1.0)
    env["odor"] = round(_clamp(cur + max(0.0, float(amount or 0.0)), 0.0, 1.0), 3)
    if note:
        env["odor_note"] = str(note).replace("\n", " ")[:60]


def advance_environments(store: Any, now: float, month: int, hour: int) -> int:
    """对已存在的 environment 做一次一阶松弛；没有 environment 的场景完全不碰。"""
    out = outdoor_reference(store, now, month, hour)
    from maimai_daily.world_facilities import apply_facility_effects, has_active_heating
    changed = 0
    for sid, scene in (store.data.get("scenes") or {}).items():
        env = _env(scene)
        if not env:
            continue
        last = float(env.get("updated_at") or now)
        dt_h = _clamp((now - last) / 3600.0, 0.0, 24.0)
        if dt_h <= 0:
            continue
        win_ach = effective_window_ach(scene, env, out["temp_c"], out["wind_kmh"],
                                       out.get("wind_dir_deg"))
        ach = effective_ach(scene, env, out["temp_c"], out["wind_kmh"],
                            out.get("wind_dir_deg"))
        env["ach_effective"] = round(ach, 3)
        people = scene_occupant_count(store, sid)
        device_w, _rows = device_heat_sources(scene)
        total_heat_w = device_w + people * OCCUPANT_HEAT_W
        base_ach = max(0.05, float(env.get("ach", 0.4) or 0.4))
        vent_scale = 0.35 + 0.65 * min(12.0, ach / base_ach)
        temp = float(env.get("temp_c", out["temp_c"]))
        heat_guard = (0.05 if has_active_heating(scene, temp=temp, month=month)
                      and win_ach <= 0 else 1.0)
        rate = float(env.get("temp_rate_per_h", 0.06) or 0.06) * heat_guard * vent_scale
        cool = math.exp(-min(1.0, rate) * dt_h)
        env["temp_c"] = round(_clamp(out["temp_c"] + (temp - out["temp_c"]) * cool,
                                     TEMP_MIN_C, TEMP_MAX_C), 3)
        if total_heat_w > 0:
            env["temp_c"] = round(_clamp(env["temp_c"] + total_heat_w * HEAT_GAIN_C_PER_W_H * dt_h,
                                         TEMP_MIN_C, TEMP_MAX_C), 3)
        hum = float(env.get("humidity", out["humidity"]))
        hum = out["humidity"] + (hum - out["humidity"]) * math.exp(-ach * dt_h)
        hum += people * OCCUPANT_HUMIDITY_PER_H * dt_h
        env["humidity"] = round(_clamp(hum, HUMIDITY_MIN, HUMIDITY_MAX), 2)
        co2 = float(env.get("co2_ppm", CO2_OUTDOOR_PPM))
        source = float(env.get("co2_source_per_h", 0.0) or 0.0) * people
        co2 = out["co2_ppm"] + (co2 - out["co2_ppm"]) * math.exp(-ach * dt_h) + source * dt_h
        env["co2_ppm"] = round(_clamp(co2, CO2_MIN_PPM, CO2_MAX_PPM), 2)
        env["o2_percent"] = round(_clamp(20.9 - max(0.0, env["co2_ppm"] - 420.0) * 0.00035,
                                         O2_MIN_PERCENT, O2_MAX_PERCENT), 3)
        pm = float(env.get("pm25_ug_m3", out["pm25_ug_m3"]))
        pm = out["pm25_ug_m3"] + (pm - out["pm25_ug_m3"]) * math.exp(-ach * dt_h)
        env["pm25_ug_m3"] = round(_clamp(pm, PM25_MIN, PM25_MAX), 2)
        try:
            clean = float(store.cleanliness_now(sid, now))
        except (AttributeError, TypeError, ValueError):
            clean = 0.8
        odor_target = _clamp((0.45 - clean) * 0.9, 0.0, 0.8)
        odor = _clamp(float(env.get("odor", 0.0) or 0.0), 0.0, 1.0)
        odor = odor_target + (odor - odor_target) * math.exp(-(ach + 0.01) * dt_h)
        env["odor"] = round(_clamp(odor, 0.0, 1.0), 3)
        if odor < 0.05 and env.get("odor_note"):
            env["odor_note"] = ""
        from maimai_daily.thermoregulation import estimate_air_speed
        env["air_speed_mps"] = estimate_air_speed(
            exposure=str(scene.get("exposure") or "indoor"), env=env,
            wind_kmh=out["wind_kmh"], wind_channel_factor=float(
                scene.get("wind_channel_factor", 1.0) or 1.0))
        env["window_open"] = 1.0 if win_ach > 0 else 0.0
        env["outdoor_temp_c"] = out["temp_c"]
        env["outdoor_wind_kmh"] = out["wind_kmh"]
        env["outdoor_wind_dir_deg"] = out.get("wind_dir_deg")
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
    occupants = scene_occupant_count(store, scene_id)
    device_w, device_rows = device_heat_sources(scene)
    heat_w = round(device_w + occupants * OCCUPANT_HEAT_W, 1)
    heating = []
    for oid, obj in (scene.get("objects") or {}).items():
        attrs = obj.get("attrs") or {}
        if not attrs.get("heating_type"):
            continue
        heating.append({"id": oid, "kind": str(attrs.get("heating_type")),
                       "power": bool(attrs.get("power")),
                       "setpoint_c": attrs.get("setpoint_c")})
    from maimai_daily.world_facilities import facility_burden
    burden = facility_burden(scene, month)
    windows = []
    for oid, obj in (scene.get("objects") or {}).items():
        attrs = obj.get("attrs") or {}
        if not attrs.get("openable"):
            continue
        windows.append({"id": oid, "open": bool(attrs.get("open")),
                        "orientation_deg": attrs.get("orientation_deg"),
                        "ach_open": attrs.get("ach_open")})
    return {"available": True, "indoor": dict(env), "outdoor": out,
            "updated_at": updated, "stale": bool(updated and now - updated > 7200),
            "source": env.get("source") or "environment",
            "freshness": air_freshness(env), "odor": round(float(env.get("odor", 0.0) or 0.0), 3),
            "odor_note": str(env.get("odor_note") or ""), "occupants": occupants,
            "human_heat_w": round(occupants * OCCUPANT_HEAT_W, 1),
            "device_heat_w": device_w, "heat_w": heat_w, "devices": device_rows[:5],
            "heating": heating, "windows": windows[:6],
            "window_open": any(w["open"] for w in windows),
            "wind_channel_factor": round(float(scene.get("wind_channel_factor") or 1.0), 2),
            "facility_burden": burden}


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
        odor = float(summary.get("odor", 0.0) or 0.0)
        fresh = float(summary.get("freshness", 1.0) or 1.0)
    except (TypeError, ValueError):
        return "屋里环境说不上来有什么特别的感觉。"
    parts = []
    if temp <= 8:
        parts.append("屋里冻得人发僵，手指有点麻，忍不住发抖")
    elif temp <= 12:
        parts.append("屋里冷得发抖，指尖发僵")
    elif temp <= 15:
        parts.append("屋里冷飕飕的，手脚有点发凉")
    elif temp <= 19:
        parts.append("屋里有点凉")
    elif temp >= 31:
        parts.append("屋里热得发闷，身上有点出汗")
    elif temp >= 26:
        parts.append("屋里有点热")
    if co2 >= 1500:
        parts.append("空气闷得头有点沉，想开窗透口气")
    elif co2 >= 900:
        parts.append("空气有点闷，想通通风")
    if pm >= 75:
        parts.append("空气灰蒙蒙的，嗓子不太舒服")
    elif pm >= 35:
        parts.append("空气有点浑浊")
    if hum < 30:
        parts.append("空气干干的，喉咙有点紧")
    elif hum > 75:
        parts.append("空气潮乎乎的，身上有点黏")
    try:
        air_speed = float(env.get("air_speed_mps") or 0.0)
    except (TypeError, ValueError):
        air_speed = 0.0
    if air_speed >= 0.6:
        parts.append("有风从窗边灌进来，皮肤发凉")
    if odor >= 0.55:
        parts.append("空气里有股" + (str(summary.get("odor_note") or "冲鼻的异味")) + "，有点冲")
    elif odor >= 0.25:
        parts.append("空气里似乎有点" + (str(summary.get("odor_note") or "异味")))
    if fresh < 0.45 and not any(x in "".join(parts) for x in ("闷", "浑浊", "灰蒙蒙")):
        parts.append("空气不太清新，有点闷沉")
    try:
        noise = float((summary.get("facility_burden") or {}).get("noise_db") or 0.0)
    except (TypeError, ValueError):
        noise = 0.0
    if noise >= 35:
        parts.append("屋里有电器低低的嗡嗡声")
    return "；".join(parts) or "空气挺清爽的，呼吸顺畅，温度也舒服。"


def apply_environment_effects(state: Any, env: dict[str, Any], dt_h: float,
                              asleep: bool = False,
                              core_temp_c: float | None = None) -> dict[str, float]:
    """房间环境 → 既有 needs/cognition/sleep 的小量有界耦合，不诊断。"""
    if not isinstance(env, dict) or dt_h <= 0:
        return {}
    hours = _clamp(float(dt_h), 0.0, 12.0)
    temp = float(env.get("temp_c", 22.0) or 22.0)
    hum = float(env.get("humidity", 50.0) or 50.0)
    co2 = float(env.get("co2_ppm", 500.0) or 500.0)
    pm = float(env.get("pm25_ug_m3", 10.0) or 10.0)
    ad = getattr(state, "env_adaptation", None)
    if not isinstance(ad, dict):
        ad = {}
        state.env_adaptation = ad
    cold_hab = max(0.0, min(1.0, float(ad.get("cold", 0.0) or 0.0)))
    hot_hab = max(0.0, min(1.0, float(ad.get("hot", 0.0) or 0.0)))
    if core_temp_c is not None:
        try:
            core_now = max(25.0, min(42.5, float(core_temp_c)))
            ad["core_temp_c"] = round(core_now, 2)
        except (TypeError, ValueError):
            core_now = None
    else:
        core_now = None
    cold = max(0.0, 19.0 - temp) / 10.0 * (1.0 - 0.4 * cold_hab)
    hot = max(0.0, temp - 25.0) / 10.0 * (1.0 - 0.4 * hot_hab)
    dry = max(0.0, 30.0 - hum) / 30.0
    damp = max(0.0, hum - 70.0) / 30.0
    stuffy = min(3.0, max(0.0, co2 - 800.0) / 500.0)
    dusty = min(3.0, max(0.0, pm - 25.0) / 35.0)
    sens = max(0.5, min(1.5, float(getattr(state, "env_sensitivity", 1.0) or 1.0)))
    strain = (0.02 * cold + 0.03 * hot + 0.01 * dry + 0.01 * damp
              + 0.008 * stuffy + 0.008 * dusty) * sens
    if core_now is not None:
        strain += (0.20 * max(0.0, 36.0 - core_now)
                   + 0.15 * max(0.0, core_now - 37.5)) * sens
    if temp < 19.0:
        ad["cold"] = round(min(1.0, cold_hab + min(1.0, (19.0 - temp) / 10.0) * hours * 0.02), 4)
    else:
        ad["cold"] = round(max(0.0, cold_hab - hours * 0.01), 4)
    if temp > 25.0:
        ad["hot"] = round(min(1.0, hot_hab + min(1.0, (temp - 25.0) / 10.0) * hours * 0.02), 4)
    else:
        ad["hot"] = round(max(0.0, hot_hab - hours * 0.01), 4)
    if strain <= 0:
        return {"strain": 0.0}
    energy_drop = min(0.05, (0.02 * strain + 0.004 * stuffy) * hours)
    stress_up = min(0.05, (0.015 * strain + 0.003 * stuffy) * hours)
    mood_drop = min(0.03, (0.01 * strain + 0.006 * stuffy) * hours)
    state.energy = round(_clamp(float(state.energy) - energy_drop, 0.0, 1.0), 6)
    state.stress = round(_clamp(float(state.stress) + stress_up, 0.0, 1.0), 6)
    mood_before = float(state.mood)
    state.mood = round(_clamp(float(state.mood) - mood_drop, 0.0, 1.0), 6)
    from maimai_daily.mood_reasons import record_mood_delta
    record_mood_delta(state, float(getattr(state, "last_needs_update", 0.0) or 0.0),
                      mood_before, "environment", "环境不适（冷热/干湿/闷/尘）")
    from maimai_daily.vitals import ensure_brain
    regions = ensure_brain(state)
    regions["prefrontal"] = round(_clamp(float(regions.get("prefrontal", 0.0))
                                        + min(0.04, 0.01 * strain * hours), 0.0, 1.0), 6)
    if asleep and hasattr(state, "sleep") and hasattr(state.sleep, "quality"):
        state.sleep.quality = round(_clamp(float(state.sleep.quality)
                                           - min(0.1, 0.01 * strain * hours), 0.2, 1.0), 6)
    return {"strain": round(strain, 4), "energy_drop": round(energy_drop, 4),
            "stress_up": round(stress_up, 4), "mood_drop": round(mood_drop, 4)}
