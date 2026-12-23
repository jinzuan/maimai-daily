"""v0.24 设施动作：窗/空调/暖气/净化走现有场景物件 attrs 与 life_world 入口。"""
from __future__ import annotations

import json
import math
import time
from typing import Any
from maimai_daily.timeutil import local_dt

VALID_AC_MODES = ("cool", "dehumidify", "fan")


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _payload(payload: str) -> dict[str, Any]:
    data = json.loads(payload or "{}")
    if not isinstance(data, dict):
        raise ValueError("bad_payload")
    return data


def _scene(store: Any) -> tuple[str, dict[str, Any]]:
    sid = str((store.data.get("current_location") or {}).get("location_id") or "")
    scene = (store.data.get("scenes") or {}).get(sid)
    if not scene:
        raise LookupError("no_scene")
    return sid, scene


def _env(scene: dict[str, Any]) -> dict[str, Any]:
    env = scene.get("environment")
    if not isinstance(env, dict):
        raise ValueError("no_environment_data")
    return env


def _find(scene: dict[str, Any], object_id: str, pred: Any) -> dict[str, Any] | None:
    objects = scene.get("objects") or {}
    if object_id:
        obj = objects.get(object_id)
        return obj if isinstance(obj, dict) and pred(obj) else None
    return next((o for o in objects.values() if isinstance(o, dict) and pred(o)), None)


def _is_window(obj: dict[str, Any]) -> bool:
    return bool((obj.get("attrs") or {}).get("openable"))


def _is_ac(obj: dict[str, Any]) -> bool:
    attrs = obj.get("attrs") or {}
    return bool(attrs.get("ac_control")) or "air_conditioner" in str(obj.get("id") or "")


def _heating_type(obj: dict[str, Any]) -> str:
    return str((obj.get("attrs") or {}).get("heating_type") or "")


def _is_purifier(obj: dict[str, Any]) -> bool:
    return bool((obj.get("attrs") or {}).get("purifier"))


def window_ach(scene: dict[str, Any]) -> float:
    total = 0.0
    for obj in (scene.get("objects") or {}).values():
        attrs = obj.get("attrs") or {}
        if attrs.get("openable") and attrs.get("open"):
            total += _clamp(float(attrs.get("ach_open", 2.5) or 2.5), 0.0, 8.0)
    return round(total, 2)


def _heating_season_active(attrs: dict[str, Any], month: int) -> bool:
    text = str(attrs.get("heating_season") or "")
    if ".." not in text:
        return True
    try:
        start, end = text.split("..", 1)
        first = int(start.split("-")[0])
        last = int(end.split("-")[0])
    except (ValueError, IndexError):
        return True
    if first <= last:
        return first <= int(month) <= last
    return int(month) >= first or int(month) <= last


def has_active_heating(scene: dict[str, Any], temp: float | None = None,
                       month: int | None = None) -> bool:
    for obj in (scene.get("objects") or {}).values():
        attrs = obj.get("attrs") or {}
        if not _heating_type(obj) or not attrs.get("power"):
            continue
        if month is not None and not _heating_season_active(attrs, month):
            continue
        if temp is not None:
            try:
                sp = float(attrs.get("setpoint_c", 20.0))
            except (TypeError, ValueError):
                sp = 20.0
            if float(temp) > sp:
                continue
        return True
    return False


def _apply_ac_effect(env: dict[str, Any], attrs: dict[str, Any], dt_h: float) -> None:
    if not attrs.get("power") or attrs.get("mode") not in VALID_AC_MODES:
        return
    if attrs.get("mode") == "cool":
        try:
            sp = _clamp(float(attrs.get("setpoint_c", 24.0)), 18.0, 30.0)
        except (TypeError, ValueError):
            sp = 24.0
        cur = float(env.get("temp_c", sp))
        if cur > sp:
            env["temp_c"] = round(cur + (sp - cur) * (1 - math.exp(-0.35 * dt_h)), 3)
    elif attrs.get("mode") == "dehumidify":
            env["humidity"] = round(_clamp(float(env.get("humidity", 50.0)) - 6.0 * dt_h, 5.0, 95.0), 2)


def apply_facility_effects(scene: dict[str, Any], env: dict[str, Any], dt_h: float,
                           month: int | None = None) -> None:
    """把通电/打开的设施作用叠到房间微气候（不写 world 状态，只改传入 env）。"""
    _apply_ac_effect(env, env.get("central_ac") or {}, dt_h)
    for obj in (scene.get("objects") or {}).values():
        attrs = obj.get("attrs") or {}
        if attrs.get("ac_control") and attrs.get("power") and not attrs.get("serves_scenes"):
            _apply_ac_effect(env, attrs, dt_h)
        ht = _heating_type(obj)
        if ht and attrs.get("power") and (month is None
                                           or _heating_season_active(attrs, month)):
            try:
                sp = _clamp(float(attrs.get("setpoint_c", 20.0)), 12.0, 26.0)
            except (TypeError, ValueError):
                sp = 20.0
            cur = float(env.get("temp_c", sp))
            if cur < sp:
                rate = 0.45 if ht == "radiator" else 0.08
                valve = _clamp(float(attrs.get("valve", 1.0) or 1.0), 0.0, 1.0)
                rate *= 0.35 + 0.65 * valve
                env["temp_c"] = round(cur + (sp - cur) * (1 - math.exp(-rate * dt_h)), 3)
        if attrs.get("purifier") and attrs.get("power"):
            rate = _clamp(float(attrs.get("purifier_ach", 0.8) or 0.8), 0.0, 5.0)
            env["pm25_ug_m3"] = round(_clamp(float(env.get("pm25_ug_m3", 25.0))
                                              * math.exp(-rate * dt_h), 0.0, 500.0), 2)


def facility_burden(scene: dict[str, Any], month: int | None = None) -> dict[str, Any]:
    """通电设施粗估功率/电费/噪音（设计估算，不是电表；不改状态）。"""
    heat_w = {"floor": 800.0, "radiator": 600.0, "electric": 900.0, "heater": 900.0}
    ac_w = {"cool": 700.0, "dehumidify": 300.0, "fan": 50.0}
    devices = []
    for oid, obj in (scene.get("objects") or {}).items():
        attrs = obj.get("attrs") or {}
        if not attrs.get("power"):
            continue
        ht = _heating_type(obj)
        if ht and (month is None or _heating_season_active(attrs, month)):
            watt = float(attrs.get("power_w") or heat_w.get(ht, 800.0))
            dev = {"id": oid, "name": obj.get("name") or oid, "kind": "heating",
                   "power_w": round(watt, 1), "noise_db": float(attrs.get("noise_db") or 20.0)}
        elif _is_ac(obj) and not attrs.get("serves_scenes"):
            mode = str(attrs.get("mode") or "cool")
            watt = float(attrs.get("power_w") or ac_w.get(mode, 700.0))
            dev = {"id": oid, "name": obj.get("name") or oid, "kind": "ac",
                   "power_w": round(watt, 1), "noise_db": float(attrs.get("noise_db") or 42.0)}
        elif _is_purifier(obj):
            watt = float(attrs.get("power_w") or 40.0)
            dev = {"id": oid, "name": obj.get("name") or oid, "kind": "purifier",
                   "power_w": round(watt, 1), "noise_db": float(attrs.get("noise_db") or 34.0)}
        else:
            continue
        devices.append(dev)
    total_w = round(sum(d["power_w"] for d in devices), 1)
    return {"devices": devices, "count": len(devices), "total_w": total_w,
            "yuan_per_hour": round(total_w / 1000.0 * 0.6, 4),
            "noise_db": max([d["noise_db"] for d in devices] or [0.0]),
            "note": "粗估（0.6元/kWh），不是电表"}


def tick_facility_consumables(scene: dict[str, Any], dt_h: float, now: float | None = None) -> dict[str, Any]:
    """递减可选耗材/累计用水/执行 auto_off_at；只处理有attrs的设施，不改环境。"""
    hours = max(0.0, min(12.0, float(dt_h)))
    events: list[str] = []
    water_l = 0.0
    for oid, obj in (scene.get("objects") or {}).items():
        attrs = obj.get("attrs") or {}
        if not attrs.get("power"):
            continue
        name = obj.get("name") or oid
        auto_off = attrs.get("auto_off_at")
        if now is not None and auto_off is not None:
            try:
                if float(now) >= float(auto_off):
                    attrs["power"] = False
                    events.append(f"{name}到定时自动关闭")
                    continue
            except (TypeError, ValueError):
                pass
        if attrs.get("purifier") and "filter_hours_left" in attrs:
            try:
                left = max(0.0, float(attrs.get("filter_hours_left", 0) or 0) - hours)
            except (TypeError, ValueError):
                left = 0.0
            attrs["filter_hours_left"] = round(left, 3)
            if left <= 0:
                attrs["power"] = False
                events.append(f"{name}滤芯耗尽，自动停机")
        try:
            water_l += max(0.0, float(attrs.get("water_l_per_hour", 0) or 0)) * hours
        except (TypeError, ValueError):
            pass
    return {"events": events, "water_l": round(water_l, 3)}


def _state_of(obj: dict[str, Any]) -> dict[str, Any]:
    attrs = obj.get("attrs") or {}
    if _is_window(obj):
        return {"kind": "window", "open": bool(attrs.get("open"))}
    if _is_ac(obj):
        return {"kind": "ac", "power": bool(attrs.get("power")),
                "mode": attrs.get("mode"), "setpoint_c": attrs.get("setpoint_c")}
    ht = _heating_type(obj)
    if ht:
        return {"kind": "heating", "heating_type": ht, "power": bool(attrs.get("power")),
                "setpoint_c": attrs.get("setpoint_c")}
    if _is_purifier(obj):
        return {"kind": "purifier", "power": bool(attrs.get("power"))}
    return {}


def _find_ac(store: Any, sid: str, scene: dict[str, Any], oid: str) -> dict[str, Any] | None:
    obj = _find(scene, oid, _is_ac)
    if obj is not None:
        return obj
    for oscene in (store.data.get("scenes") or {}).values():
        for o in (oscene.get("objects") or {}).values():
            attrs = o.get("attrs") or {}
            if (_is_ac(o) and attrs.get("ac_kind") == "central"
                    and sid in (attrs.get("serves_scenes") or [])):
                if not oid or oid == o.get("id"):
                    return o
    return None


def _sensor_read(scene: dict[str, Any], oid: str) -> dict[str, Any]:
    env = scene.get("environment")
    readings = []
    for i, obj in (scene.get("objects") or {}).items():
        if oid and i != oid:
            continue
        attrs = obj.get("attrs") or {}
        metrics = attrs.get("sensor_metrics")
        if not isinstance(metrics, list) or not metrics or not isinstance(env, dict):
            continue
        values = {}
        for m in metrics:
            if m in env:
                try:
                    values[str(m)] = round(float(env[m]), 1)
                except (TypeError, ValueError):
                    continue
        if values:
            readings.append({"id": i, "name": obj.get("name", i), "metrics": values})
    if not readings:
        raise KeyError(oid or "sensor")
    pieces = []
    labels = (("temp_c", "°C"), ("humidity", "%"), ("co2_ppm", "ppm"),
              ("pm25_ug_m3", "µg/m³"), ("o2_percent", "%"))
    for row in readings:
        bits = [f"{mval}{unit}" for key, unit in labels for mval in
                ([row["metrics"][key]] if key in row["metrics"] else [])]
        pieces.append(row["name"] + "：" + "、".join(bits))
    return {"success": True, "description": "ok", "content": "；".join(pieces),
            "readings": readings}


def facility_action(store: Any, action: str, payload: str, object_id: str,
                    now: float) -> dict[str, Any] | None:
    """life_world 的 facility action 分发；非 facility action 返回 None。"""
    a = (action or "").strip().lower()
    if not a.startswith(("env_", "window_", "ac_", "heating_", "purifier_", "sensor_")):
        return None
    sid, scene = _scene(store)
    data = _payload(payload)
    oid = (object_id or "").strip()
    if a == "env_status":
        from maimai_daily.world_environment import environment_feel_text, environment_summary
        tm = local_dt(now)
        summary = environment_summary(store, sid, now, tm.month, tm.hour)
        feel = environment_feel_text(summary)
        facilities = [{"id": i, "name": o.get("name", i), **state}
                      for i, o in (scene.get("objects") or {}).items()
                      for state in [_state_of(o)] if state]
        for oscene in (store.data.get("scenes") or {}).values():
            for i, o in (oscene.get("objects") or {}).items():
                a = o.get("attrs") or {}
                if (a.get("ac_kind") == "central"
                        and sid in (a.get("serves_scenes") or [])):
                    facilities.append({"id": i, "name": o.get("name", i),
                                       "kind": "ac", "central": True,
                                       "power": bool(a.get("power")),
                                       "mode": a.get("mode"), "setpoint_c": a.get("setpoint_c")})
        env_public = {"available": bool(summary.get("available")),
                      "stale": bool(summary.get("stale")),
                      "updated_at": summary.get("updated_at"),
                      "source": summary.get("source"),
                      "outdoor_source": (summary.get("outdoor") or {}).get("source"),
                      "feel": feel}
        return {"success": True, "description": "ok", "content": "此刻的室内感受：" + feel,
                "environment": env_public, "environment_feel": feel, "facilities": facilities}
    if a == "sensor_read":
        return _sensor_read(scene, oid)
    if a in ("window_open", "window_close"):
        obj = _find(scene, oid, _is_window)
        if obj is None:
            raise KeyError(oid or "openable_window")
        obj.setdefault("attrs", {})["open"] = a == "window_open"
        store.save()
        return {"success": True, "description": "ok",
                "content": "窗户打开了，换气变快。" if a == "window_open" else "窗户关上了。",
                "window": {"id": obj.get("id"), "open": obj["attrs"]["open"]}}
    if a in ("ac_on", "ac_off", "ac_set"):
        obj = _find_ac(store, sid, scene, oid)
        if obj is None:
            raise KeyError(oid or "air_conditioner")
        attrs = obj.setdefault("attrs", {})
        if a == "ac_off":
            attrs["power"] = False
        else:
            if a == "ac_on":
                attrs["power"] = True
            elif "power" in data:
                attrs["power"] = bool(data["power"])
            if "mode" in data:
                if str(data["mode"]) not in VALID_AC_MODES:
                    raise ValueError("bad_ac_mode")
                attrs["mode"] = str(data["mode"])
            if "setpoint_c" in data:
                attrs["setpoint_c"] = round(_clamp(float(data["setpoint_c"]), 18.0, 30.0), 1)
        if attrs.get("ac_kind") == "central":
            sync = {"power": bool(attrs.get("power")), "mode": attrs.get("mode"),
                    "setpoint_c": attrs.get("setpoint_c")}
            for tsid in attrs.get("serves_scenes") or []:
                tenv = ((store.data.get("scenes") or {}).get(tsid) or {}).get("environment")
                if isinstance(tenv, dict):
                    tenv["central_ac"] = dict(sync)
        store.save()
        return {"success": True, "description": "ok", "content": "空调设置已更新。",
                "air_conditioner": dict(attrs)}
    if a in ("heating_on", "heating_off", "heating_set"):
        obj = _find(scene, oid, lambda o: bool(_heating_type(o)))
        if obj is None:
            raise KeyError(oid or "heating")
        attrs = obj.setdefault("attrs", {})
        if a == "heating_off":
            attrs["power"] = False
        else:
            attrs["power"] = True
            if "setpoint_c" in data:
                attrs["setpoint_c"] = round(_clamp(float(data["setpoint_c"]), 12.0, 26.0), 1)
            if "valve" in data:
                attrs["valve"] = round(_clamp(float(data["valve"]), 0.0, 1.0), 2)
        store.save()
        return {"success": True, "description": "ok", "content": "暖气状态已更新。",
                "heating": {"id": obj.get("id"), "heating_type": _heating_type(obj),
                            **dict(attrs)}}
    if a in ("purifier_on", "purifier_off"):
        obj = _find(scene, oid, _is_purifier)
        if obj is None:
            raise KeyError(oid or "purifier")
        obj.setdefault("attrs", {})["power"] = a == "purifier_on"
        store.save()
        return {"success": True, "description": "ok", "content": "净化器已更新。",
                "purifier": {"id": obj.get("id"), "power": obj["attrs"]["power"]}}
    return None
