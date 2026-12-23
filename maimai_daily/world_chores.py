"""v0.21 通用家务作业：手动/自动计时、浮动时间/instant、设备并行、衣柜湿度/霉变、晾干。"""
from __future__ import annotations

import copy
import math
import random
from typing import Any

from maimai_daily.world_condition import (advance_dirty, dirty_public, dirty_ware_summary,
    wash_ware)

AUTO_MINUTES = {"laundry": 45, "dishes": 50, "floor": 30, "dry": 55}
AUTO_LABELS = {"laundry": "洗衣", "dishes": "洗碗", "floor": "扫地", "dry": "烘干"}
_AUTO_WORDS = {
    "laundry": ("laundry", "washer", "washing", "wash_clothes", "洗衣"),
    "dishes": ("dishes", "dishwasher", "dishwash", "洗碗"),
    "floor": ("floor", "vacuum", "robot_vacuum", "sweep", "扫地"),
    "dry": ("dry", "dryer", "烘干", "干衣"),
}
CLOTHING_WORDS = ("cloth", "shirt", "pants", "sock", "dress", "coat", "jacket",
                  "衣", "裤", "袜", "裙")


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _num(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    try:
        return float(value) if math.isfinite(float(value)) else default
    except (TypeError, ValueError):
        return default


def ensure_chores(store: Any) -> None:
    store.data.setdefault("chores", {})
    store.data.setdefault("chore_seq", 0)
    for obj in (obj for scene in store.data.get("scenes", {}).values()
                for obj in scene.get("objects", {}).values()):
        if isinstance(obj, dict) and isinstance(obj.get("attrs"), dict):
            obj["attrs"].setdefault("durability", 1.0)


def _active_manual(store: Any) -> dict[str, Any] | None:
    return next((j for j in (store.data.get("chores") or {}).values()
                 if isinstance(j, dict) and j.get("mode") == "manual"
                 and j.get("status") == "running"), None)


def _appliance_busy(store: Any, appliance_id: str) -> dict[str, Any] | None:
    return next((j for j in (store.data.get("chores") or {}).values()
                 if isinstance(j, dict) and j.get("appliance_id") == appliance_id
                 and (j.get("status") == "running"
                      or (j.get("status") == "done" and not j.get("handled")))), None)


def _options(jitter_ratio: float, instant: bool, override: dict[str, Any] | None) -> tuple[float, bool]:
    j = _clamp(_num(jitter_ratio, 0.0), 0.0, 0.5)
    i = bool(instant)
    if isinstance(override, dict):
        if "jitter" in override:
            j = _clamp(_num(override.get("jitter"), j), 0.0, 0.5)
        if "jitter_ratio" in override:
            j = _clamp(_num(override.get("jitter_ratio"), j), 0.0, 0.5)
        if "instant" in override:
            i = bool(override.get("instant"))
    return j, i


def _duration(estimated: float, jitter: float, instant: bool, seed: int) -> dict[str, Any]:
    base = max(1, int(round(float(estimated))))
    if instant:
        return {"estimated_minutes": base, "minutes": 0, "jitter_ratio": jitter, "instant": True}
    actual = base
    if jitter > 0:
        actual = max(1, int(round(base * random.Random(int(seed)).uniform(1.0 - jitter, 1.0 + jitter))))
    return {"estimated_minutes": base, "minutes": actual, "jitter_ratio": jitter, "instant": False}


def _begin_job(store: Any, fields: dict[str, Any], estimated: float, now: float,
               jitter_ratio: float, instant: bool,
               override: dict[str, Any] | None = None) -> dict[str, Any]:
    ensure_chores(store)
    seq = int(store.data.get("chore_seq", 0)) + 1
    jitter, inst = _options(jitter_ratio, instant, override)
    duration = _duration(estimated, jitter, inst, seq * 1000003 + int(now))
    job = {"id": f"chore_{seq}", "status": "running", "handled": False,
           "started_at": now, "ready_at": now + duration["minutes"] * 60, **duration, **fields}
    store.data["chore_seq"] = seq
    store.data["chores"][job["id"]] = job
    chores = store.data["chores"]
    if len(chores) > 80:
        old = sorted((j for j in chores.values() if j.get("status") != "running"),
                     key=lambda j: float(j.get("started_at", 0) or 0))
        for item in old[:len(chores) - 60]:
            chores.pop(item.get("id"), None)
    return job


def _complete_job(store: Any, job: dict[str, Any], now: float) -> None:
    effect = str(job.get("effect") or "")
    result: dict[str, Any] = {}
    if effect in ("wash_wares", "appliance_dishes"):
        names: list[str] = []
        for wid in list(job.get("targets") or []):
            label = (job.get("labels") or {}).get(wid)
            if label:
                names.append(label)
            for _ in range(60):
                if wid not in (store.data.get("dirty_ware") or {}):
                    break
                if wash_ware(store, wid, now).get("cleaned"):
                    break
        result = {"washed": len(names), "names": names}
    elif effect in ("clean_scene", "appliance_floor"):
        sid = str(job.get("scene_id") or "")
        result = {"cleanliness": store.clean(sid, now) if sid in store.data.get("scenes", {}) else None}
    elif effect == "hand_laundry":
        worn = store.data.get("avatar", {}).get("worn", [])
        if worn:
            info = store.wash_worn()
            for item in worn:
                attrs = item.setdefault("attrs", {})
                attrs["wetness"] = round(max(0.8, _num(attrs.get("wetness"), 0.0)), 3)
            result = {"count": info.get("count", len(worn)), "wetness": 0.8}
        else:
            result = {"error": "nothing_worn"}
    elif effect in ("appliance_laundry", "appliance_dry"):
        for item in job.get("items") or []:
            attrs = item.setdefault("attrs", {})
            if effect == "appliance_laundry":
                attrs["cleanliness"] = 1.0
                attrs["wetness"] = round(max(_num(attrs.get("wetness"), 0.0), 0.85), 3)
                attrs["last_washed_at"] = now
            else:
                attrs["wetness"] = 0.0
                attrs["last_dried_at"] = now
            attrs["drying"] = False
        result = {"count": len(job.get("items") or []),
                  "effect": effect}
    elif effect == "dry_worn":
        worn = store.data.get("avatar", {}).get("worn", [])
        for item in worn:
            item.setdefault("attrs", {})["wetness"] = 0.0
        result = {"dried": len(worn)}
    else:
        result = {"error": "unknown_effect"}
    job["result"] = result
    job["finished_at"] = now
    job["status"] = "done"


def _humidity_now(store: Any, scene_id: str, now: float) -> float:
    weather = store.data.get("weather") or {}
    fresh = now - float(weather.get("fetched_at", 0) or 0) < 3600
    wh = weather.get("humidity") if fresh and weather.get("humidity") is not None else None
    return round(float(store.effective_humidity(scene_id, wh)), 1)


def _advance_wardrobe(store: Any, now: float) -> None:
    for sid, scene in (store.data.get("scenes") or {}).items():
        for obj in (scene.get("objects") or {}).values():
            attrs = obj.get("attrs") or {}
            if attrs.get("local_humidity") is None:
                continue
            ts = float(attrs.get("humidity_updated_at", now) or now)
            hours = max(0.0, (now - ts) / 3600.0)
            if hours <= 0:
                continue
            before = float(attrs.get("local_humidity", 0.0))
            ambient = _humidity_now(store, sid, now)
            hum = ambient + (before - ambient) * math.exp(-0.04 * hours)
            attrs["local_humidity"] = round(hum, 1)
            if before > 70.0:
                base = ambient
                if base >= 70.0:
                    integral = ((before + hum) / 2.0 - 70.0) * hours
                else:
                    t_until = -math.log((70.0 - base) / (before - base)) / 0.04
                    t_eff = min(hours, max(0.0, t_until))
                    integral = ((base - 70.0) * t_eff
                                + (before - base) * (1.0 - math.exp(-0.04 * t_eff)) / 0.04)
                old = float(attrs.get("mold_level", 0.0) or 0.0)
                attrs["mold_level"] = round(min(1.0, old + integral / 30.0 * 0.08), 4)
            attrs["humidity_updated_at"] = now
            if float(attrs.get("mold_level", 0.0)) > 0.3:
                for item in obj.get("contents", []):
                    ia = item.setdefault("attrs", {})
                    ia["mold_level"] = round(max(_num(ia.get("mold_level"), 0.0),
                                                 float(attrs["mold_level"])), 3)


def _advance_air_dry(store: Any, now: float) -> None:
    rules = store.get_rules().get("dry", {})
    for sid, bucket in (store.data.get("loose_items") or {}).items():
        scene = store.data.get("scenes", {}).get(sid) or {}
        exposure = str(scene.get("exposure") or "indoor")
        weather = store.data.get("weather") or {}
        text = str(weather.get("text") or "")
        wet_weather = ("雨" in text or "雪" in text)
        hum = _humidity_now(store, sid, now)
        hum_base = _num(rules.get("hum_base"), 1.2)
        hum_span = max(1.0, _num(rules.get("hum_span"), 100.0))
        hum_factor = _clamp(hum_base - hum / hum_span, _num(rules.get("hum_min"), .2),
                            _num(rules.get("hum_max"), 1.2))
        if exposure == "indoor":
            rate = _num(rules.get("indoor_rate"), .25) * max(.3, min(1.5, hum_factor / .7))
        elif not wet_weather:
            rate = _num(rules.get("outdoor_base"), .3) * hum_factor
            if exposure == "semi_open":
                rate *= _num(rules.get("semi_open_factor"), .5)
        else:
            rate = 0.0
        for item in bucket:
            attrs = item.get("attrs") or {}
            if not attrs.get("drying"):
                continue
            last = float(attrs.get("last_dry_at", now) or now)
            hours = max(0.0, (now - last) / 3600.0)
            if hours <= 0:
                continue
            wet = max(0.0, _num(attrs.get("wetness"), 0.0) - rate * hours)
            attrs["wetness"] = round(wet, 3)
            attrs["last_dry_at"] = now
            if wet <= 0.01:
                attrs["wetness"] = 0.0
                attrs["drying"] = False
                attrs["dried_at"] = now


def advance_chores(store: Any, now: float) -> None:
    ensure_chores(store)
    for job in list(store.data.get("chores", {}).values()):
        if isinstance(job, dict) and job.get("status") == "running" \
                and now >= float(job.get("ready_at", 0) or 0):
            _complete_job(store, job, now)
    advance_dirty(store, now)
    _advance_wardrobe(store, now)
    _advance_air_dry(store, now)


def chore_public(job: dict[str, Any], now: float) -> dict[str, Any]:
    rows = {k: job.get(k) for k in ("id", "label", "kind", "mode", "status", "effect",
                                     "appliance_id", "scene_id", "estimated_minutes", "minutes",
                                     "jitter_ratio", "instant", "started_at", "ready_at",
                                     "handled", "result", "items")}
    if rows.get("items"):
        rows["item_names"] = [str(i.get("name") or i.get("id") or "衣物") for i in rows["items"]]
        rows.pop("items", None)
    rows["remaining_minutes"] = 0 if job.get("status") != "running" else max(
        0, int(math.ceil((float(job.get("ready_at", 0) or 0) - now) / 60.0)))
    return rows


def chore_list(store: Any, now: float) -> list[dict[str, Any]]:
    advance_chores(store, now)
    jobs = [j for j in (store.data.get("chores") or {}).values() if isinstance(j, dict)]
    jobs.sort(key=lambda j: float(j.get("started_at", 0) or 0), reverse=True)
    return [chore_public(j, now) for j in jobs[:30]]


def _begin_manual(store: Any, fields: dict[str, Any], estimated: float, now: float,
                  jitter_ratio: float, instant: bool, override: dict[str, Any] | None) -> dict[str, Any]:
    if _active_manual(store):
        raise ValueError("manual_chore_busy")
    job = _begin_job(store, {"mode": "manual", **fields}, estimated, now,
                     jitter_ratio, instant, override)
    return job


def start_manual_wash(store: Any, ids: list[str], now: float, *,
                      jitter_ratio: float = 0.0, instant: bool = False,
                      override: dict[str, Any] | None = None) -> dict[str, Any]:
    advance_chores(store, now)
    wares = store.data.setdefault("dirty_ware", {})
    ids = list(dict.fromkeys(str(x) for x in ids if str(x).strip()))
    for wid in ids:
        if wid not in wares:
            raise KeyError(wid)
    if not ids:
        raise ValueError("nothing_to_wash")
    if any(j.get("status") == "running" and j.get("effect") == "wash_wares"
           and set(j.get("targets") or []) & set(ids)
           for j in (store.data.get("chores") or {}).values()):
        raise ValueError("ware_in_chore")
    labels = {wid: str(wares[wid].get("name") or wid) for wid in ids}
    est = sum(max(5, min(60, int(round(6 + 20 * _num(wares[x].get("dirt_level"), 0.0)))))
              for x in ids)
    job = _begin_manual(store, {"kind": "manual_wash", "label": "手洗碗锅",
        "effect": "wash_wares", "targets": ids, "labels": labels,
        "scene_id": str(store.data.get("current_location", {}).get("location_id") or "")},
        min(240, max(5, est)), now, jitter_ratio, instant, override)
    if job["minutes"] == 0:
        advance_chores(store, now)
    return job


def start_clean_scene(store: Any, scene_id: str, now: float, *,
                      jitter_ratio: float = 0.0, instant: bool = False,
                      override: dict[str, Any] | None = None) -> dict[str, Any]:
    advance_chores(store, now)
    sid = scene_id or str(store.data.get("current_location", {}).get("location_id") or "")
    if sid not in store.data.get("scenes", {}):
        raise KeyError(sid)
    cleanliness = float(store.cleanliness_now(sid, now))
    if cleanliness >= 0.995:
        raise ValueError("already_clean")
    est = max(5, min(120, int(round(8 + 22 * (1.0 - cleanliness)))))
    job = _begin_manual(store, {"kind": "clean_scene", "label": "收拾房间",
        "effect": "clean_scene", "scene_id": sid}, est, now,
        jitter_ratio, instant, override)
    if job["minutes"] == 0:
        advance_chores(store, now)
    return job


def start_hand_laundry(store: Any, now: float, *, jitter_ratio: float = 0.0,
                       instant: bool = False,
                       override: dict[str, Any] | None = None) -> dict[str, Any]:
    advance_chores(store, now)
    worn = store.data.get("avatar", {}).get("worn", [])
    if not worn:
        raise ValueError("nothing_worn")
    est = max(10, min(120, 12 + len(worn) * 8))
    job = _begin_manual(store, {"kind": "hand_laundry", "label": "手洗衣服",
        "effect": "hand_laundry"}, est, now, jitter_ratio, instant, override)
    if job["minutes"] == 0:
        advance_chores(store, now)
    return job


def _is_clothing(item: dict[str, Any]) -> bool:
    attrs = item.get("attrs") or {}
    if attrs.get("clothing") or attrs.get("wearable"):
        return True
    text = (str(item.get("type") or "") + " " + str(item.get("name") or "")).lower()
    return any(w in text for w in CLOTHING_WORDS)


def _take_loose_clothes(store: Any, item_ids: list[str] | None = None) -> list[dict[str, Any]]:
    sid = str(store.data.get("current_location", {}).get("location_id") or "")
    bucket = store.data.setdefault("loose_items", {}).setdefault(sid, [])
    out: list[dict[str, Any]] = []
    wanted = list(dict.fromkeys(str(x) for x in (item_ids or []) if str(x).strip()))
    for idx in range(len(bucket) - 1, -1, -1):
        item = bucket[idx]
        if wanted and item.get("id") not in wanted:
            continue
        if not _is_clothing(item):
            continue
        out.append(copy.deepcopy(item))
        item["qty"] = int(item.get("qty", 1) or 1) - 1
        if item["qty"] <= 0:
            bucket.pop(idx)
        if wanted and {x.get("id") for x in out} == set(wanted):
            break
    if not out:
        raise ValueError("no_laundry")
    if wanted and {x.get("id") for x in out} != set(wanted):
        raise KeyError("missing_laundry_item")
    return out


def appliance_spec(obj: dict[str, Any], oid: str = "") -> dict[str, Any] | None:
    attrs = obj.get("attrs") or {}
    raw = attrs.get("auto_chore")
    if isinstance(raw, str):
        raw = {"kind": raw}
    if not isinstance(raw, dict):
        raw = {}
    effect_word = str(raw.get("effect") or raw.get("kind") or raw.get("type") or "").lower()
    effect = next((k for k, words in _AUTO_WORDS.items()
                   if any(x in effect_word for x in words)), "")
    if not effect:
        hint = (str(obj.get("type") or "") + " " + str(obj.get("name") or "") + " " + oid).lower()
        effect = next((k for k, words in _AUTO_WORDS.items()
                       if any(x in hint for x in words)), "")
    if not effect:
        return None
    minutes = max(1, min(240, int(_num(raw.get("minutes"), AUTO_MINUTES[effect]))))
    spec: dict[str, Any] = {"effect": effect, "minutes": minutes,
                            "label": str(raw.get("label") or AUTO_LABELS[effect])}
    for key in ("jitter", "jitter_ratio", "instant"):
        if key in raw:
            spec[key] = raw[key]
    return spec


def start_appliance(store: Any, appliance_id: str, now: float, data: dict[str, Any] | None = None,
                    *, jitter_ratio: float = 0.0, instant: bool = False) -> dict[str, Any]:
    advance_chores(store, now)
    data = data or {}
    sid = str(store.data.get("current_location", {}).get("location_id") or "")
    scene = store.data.get("scenes", {}).get(sid) or {}
    obj = scene.get("objects", {}).get(appliance_id)
    if not isinstance(obj, dict):
        raise KeyError(appliance_id)
    spec = appliance_spec(obj, appliance_id)
    if spec is None:
        raise ValueError("not_an_appliance")
    busy = _appliance_busy(store, appliance_id)
    if busy:
        raise ValueError("appliance_busy")
    effect = spec["effect"]
    jitter = _num(spec.get("jitter", spec.get("jitter_ratio", jitter_ratio)), jitter_ratio)
    instant_eff = bool(spec.get("instant", instant))
    fields: dict[str, Any] = {"kind": "appliance", "effect": f"appliance_{effect}",
        "label": f"{spec['label']}（{obj.get('name', appliance_id)}）",
        "appliance_id": appliance_id, "scene_id": sid}
    if effect in ("laundry", "dry"):
        ids = data.get("item_ids") or data.get("items") or None
        fields["items"] = _take_loose_clothes(store, list(ids) if isinstance(ids, list) else None)
    elif effect == "dishes":
        ids = data.get("target_ids") or data.get("wares") or data.get("ids")
        wares = store.data.setdefault("dirty_ware", {})
        targets = ([str(x) for x in ids] if isinstance(ids, list) and ids else list(wares.keys()))
        for wid in targets:
            if wid not in wares:
                raise KeyError(wid)
        if not targets:
            raise ValueError("nothing_to_wash")
        fields["targets"] = targets
        fields["labels"] = {w: str(wares[w].get("name") or w) for w in targets}
    job = _begin_job(store, fields, spec["minutes"], now, jitter, instant_eff, data)
    if job["minutes"] == 0:
        advance_chores(store, now)
    return job


def _put_items(store: Any, items: list[dict[str, Any]], scene_id: str) -> None:
    bucket = store.data.setdefault("loose_items", {}).setdefault(scene_id, [])
    for item in items:
        bucket.append(copy.deepcopy(item))


def _has_drying_place(store: Any, scene_id: str) -> bool:
    scene = store.data.get("scenes", {}).get(scene_id) or {}
    for obj in (scene.get("objects") or {}).values():
        if str(obj.get("type") or "").lower() in ("clothesline", "drying_rack") \
                or (obj.get("attrs") or {}).get("clothesline") \
                or (obj.get("attrs") or {}).get("drying_rack"):
            return True
    return False


def hang_clothes(store: Any, item_id: str, scene_id: str, now: float) -> dict[str, Any]:
    sid = scene_id or str(store.data.get("current_location", {}).get("location_id") or "")
    if not _has_drying_place(store, sid):
        raise ValueError("no_drying_place")
    bucket = store.data.setdefault("loose_items", {}).setdefault(sid, [])
    for item in bucket:
        if item.get("id") == item_id and _is_clothing(item):
            attrs = item.setdefault("attrs", {})
            attrs["drying"] = True
            attrs["last_dry_at"] = now
            return {"item_id": item_id, "name": item.get("name"), "wetness": attrs.get("wetness", 0)}
    raise KeyError(item_id)


def chore_collect(store: Any, job_id: str, now: float, outcome: str = "") -> dict[str, Any]:
    advance_chores(store, now)
    job = (store.data.get("chores") or {}).get(job_id)
    if not isinstance(job, dict):
        raise KeyError(job_id)
    if job.get("status") != "done":
        return {"state": "still_running", "job": chore_public(job, now)}
    if job.get("handled"):
        return {"state": "already_handled", "job": chore_public(job, now)}
    effect = job.get("effect")
    if effect in ("appliance_laundry", "appliance_dry"):
        items = list(job.get("items") or [])
        sid = str(job.get("scene_id") or "")
        if outcome == "hang":
            if not _has_drying_place(store, sid):
                raise ValueError("no_drying_place")
            for item in items:
                item.setdefault("attrs", {})["drying"] = True
                item["attrs"]["last_dry_at"] = now
            _put_items(store, items, sid)
            job["outcome"] = "hang"
        elif outcome in ("", "basket", "put_away"):
            _put_items(store, items, sid)
            job["outcome"] = outcome or "basket"
        else:
            raise ValueError("bad_outcome")
        job["items"] = []
    elif effect in ("appliance_dishes", "appliance_floor"):
        job["outcome"] = outcome
    else:
        return {"state": "manual_done", "job": chore_public(job, now)}
    job["handled"] = True
    job["handled_at"] = now
    return {"state": "collected", "job": chore_public(job, now)}


def wardrobe_put(store: Any, wardrobe_id: str, item_id: str, now: float) -> dict[str, Any]:
    advance_chores(store, now)
    sid = str(store.data.get("current_location", {}).get("location_id") or "")
    obj = store.data.get("scenes", {}).get(sid, {}).get("objects", {}).get(wardrobe_id)
    if not isinstance(obj, dict) or not ("wardrobe" in str(obj.get("type") or "").lower()
                                         or "衣柜" in str(obj.get("name") or "")
                                         or "衣橱" in str(obj.get("name") or "")):
        raise ValueError("not_a_wardrobe")
    bucket = store.data.setdefault("loose_items", {}).setdefault(sid, [])
    idx = next((i for i, x in enumerate(bucket) if x.get("id") == item_id
                and _is_clothing(x)), None)
    if idx is None:
        raise KeyError(item_id)
    attrs = obj.setdefault("attrs", {})
    cap = int(obj.get("capacity", 0) or 0)
    if cap and len(obj.get("contents", [])) >= cap:
        raise ValueError("wardrobe_full")
    item = bucket.pop(idx)
    base = _humidity_now(store, sid, now)
    hum = float(attrs.get("local_humidity", base) or base)
    wet = _clamp(_num((item.get("attrs") or {}).get("wetness"), 0.0), 0.0, 1.0)
    if wet > 0:
        hum = min(100.0, hum + 15.0 + 30.0 * wet)
    attrs["local_humidity"] = round(hum, 1)
    attrs["humidity_updated_at"] = now
    attrs.setdefault("mold_level", 0.0)
    (item.setdefault("attrs", {}))["drying"] = False
    obj.setdefault("contents", []).append(item)
    return {"item_id": item.get("id"), "name": item.get("name"), "wetness": wet,
            "local_humidity": round(hum, 1), "wardrobe_id": wardrobe_id}


def wardrobe_take(store: Any, wardrobe_id: str, item_id: str, now: float) -> dict[str, Any]:
    advance_chores(store, now)
    sid = str(store.data.get("current_location", {}).get("location_id") or "")
    obj = store.data.get("scenes", {}).get(sid, {}).get("objects", {}).get(wardrobe_id)
    if not isinstance(obj, dict):
        raise KeyError(wardrobe_id)
    contents = obj.setdefault("contents", [])
    idx = next((i for i, x in enumerate(contents) if x.get("id") == item_id), None)
    if idx is None:
        raise KeyError(item_id)
    item = contents.pop(idx)
    store.data.setdefault("loose_items", {}).setdefault(sid, []).append(item)
    return {"item_id": item.get("id"), "name": item.get("name"),
            "wetness": (item.get("attrs") or {}).get("wetness", 0.0)}


def _content(rows: list[dict[str, Any]]) -> str:
    return "；".join(f"{r['id']} {r.get('label') or '家务'}：{r['status']}" for r in rows) or "没有家务作业。"


def start_dryer_for_worn(store: Any, dryer_id: str, now: float, *,
                         jitter_ratio: float = 0.0, instant: bool = False,
                         override: dict[str, Any] | None = None) -> dict[str, Any]:
    """Legacy use_dryer: timed job that dries the currently worn clothes."""
    advance_chores(store, now)
    sid = str(store.data.get("current_location", {}).get("location_id") or "")
    obj = store.data.get("scenes", {}).get(sid, {}).get("objects", {}).get(dryer_id)
    if not isinstance(obj, dict) or not (obj.get("type") == "dryer"
                                          or (obj.get("attrs") or {}).get("dryer")):
        raise ValueError("not_a_dryer")
    if not store.data.get("avatar", {}).get("worn"):
        raise ValueError("nothing_worn")
    if _appliance_busy(store, dryer_id):
        raise ValueError("appliance_busy")
    spec = appliance_spec(obj, dryer_id) or {"minutes": 45}
    jitter = _num(spec.get("jitter", spec.get("jitter_ratio", jitter_ratio)), jitter_ratio)
    inst = bool(spec.get("instant", instant))
    j, i = _options(jitter, inst, override)
    job = _begin_job(store, {"kind": "appliance", "effect": "dry_worn", "label": "烘干衣物",
                             "appliance_id": dryer_id, "scene_id": sid}, spec["minutes"],
                     now, j, i, override)
    if job["minutes"] == 0:
        advance_chores(store, now)
    return job


def chore_action(store: Any, action: str, data: dict[str, Any], object_id: str, now: float,
                 settings: Any = None) -> dict[str, Any] | None:
    jitter = _num(getattr(settings, "chore_jitter_ratio", 0.0), 0.0)
    instant = bool(getattr(settings, "chore_instant", False))
    if action == "chore_list":
        rows = chore_list(store, now)
        store.save()
        return {"success": True, "description": "ok", "content": _content(rows), "chores": rows}
    if action == "appliance_start":
        job = start_appliance(store, object_id.strip(), now, data, jitter_ratio=jitter,
                              instant=instant)
        store.save()
        msg = ("瞬间就完成了。" if job["minutes"] == 0 else
               f"已启动，预计 {job['estimated_minutes']} 分钟，实际 {job['minutes']} 分钟。"
               "这期间可以做别的。")
        return {"success": True, "description": "ok", "content": msg, "job": chore_public(job, now)}
    if action == "chore_collect":
        info = chore_collect(store, str(data.get("job_id") or ""), now,
                             str(data.get("outcome") or ""))
        store.save()
        return {"success": True, "description": "ok", "content": "处理好了。", **info}
    if action == "chore_ack":
        job = (store.data.get("chores") or {}).get(str(data.get("job_id") or ""))
        if not isinstance(job, dict):
            raise KeyError(data.get("job_id"))
        job["handled"] = True
        store.save()
        return {"success": True, "description": "ok", "content": "记下了。", "job": chore_public(job, now)}
    if action == "hang_clothes":
        info = hang_clothes(store, str(data.get("item_id") or object_id), "", now)
        store.save()
        return {"success": True, "description": "ok", "content": "晾起来了。", **info}
    if action == "wardrobe_put":
        info = wardrobe_put(store, object_id.strip(), str(data.get("item_id") or ""), now)
        store.save()
        return {"success": True, "description": "ok", "content": "放进了衣柜。", **info}
    if action == "wardrobe_take":
        info = wardrobe_take(store, object_id.strip(), str(data.get("item_id") or ""), now)
        store.save()
        return {"success": True, "description": "ok", "content": "从衣柜拿出来了。", **info}
    return None

def _settings(settings: Any) -> tuple[float, bool]:
    return (_num(getattr(settings, "chore_jitter_ratio", 0.0), 0.0),
            bool(getattr(settings, "chore_instant", False)))


def _started_result(store: Any, job: dict[str, Any], now: float) -> dict[str, Any]:
    store.save()
    row = chore_public(job, now)
    if job.get("status") == "done":
        content = "这件事在设定的瞬间时效内完成了。"
    else:
        content = (f"开始「{job.get('label', '家务')}」：预计 {job.get('estimated_minutes')} 分钟，"
                   f"实际 {job.get('minutes')} 分钟；到点看 chore_list。")
    return {"success": True, "description": "ok", "content": content, "job": row,
            "chores": chore_list(store, now)}


def manual_wash_action(store: Any, data: dict[str, Any], object_id: str, now: float,
                       settings: Any = None) -> dict[str, Any]:
    jitter, instant = _settings(settings)
    if (store.data.get("current_location") or {}).get("location_id"):
        from maimai_daily.world_equipment import select_tools
        if not select_tools(store, ["prep"]).get("ok"):
            return {"success": False, "description": "need_kitchen",
                    "error": "碗筷要到有厨房操作台的地方洗；先回 home 的厨房再洗。",
                    "hint": "先 life_world enter scene_id=home（若在路上先等走到），再用 life_world action=wash。"}
    wid = str(data.get("id") or object_id or "").strip()
    if data.get("all"):
        ids = list((store.data.get("dirty_ware") or {}).keys())
    elif wid:
        ids = [wid]
    else:
        rows = dirty_ware_summary(store, now)
        chores = chore_list(store, now)
        text = "；".join(f"{x['id']} {x['name']}：{x['state_text']}" for x in rows)
        active = [c for c in chores if c.get("status") == "running"]
        if active:
            text += "；正在进行：" + _content(active)
        return {"success": True, "description": "ok", "content": text or "没有脏碗脏锅要洗。",
                "dirty_ware": rows, "chores": chores}
    if not ids:
        raise ValueError("nothing_to_wash")
    job = start_manual_wash(store, ids, now, jitter_ratio=jitter, instant=instant, override=data)
    return _started_result(store, job, now)


def clean_action(store: Any, data: dict[str, Any], object_id: str, now: float,
                 settings: Any = None) -> dict[str, Any]:
    jitter, instant = _settings(settings)
    sid = object_id.strip() or str(data.get("scene_id") or data.get("id") or "").strip()
    job = start_clean_scene(store, sid, now, jitter_ratio=jitter, instant=instant, override=data)
    return _started_result(store, job, now)


def hand_laundry_action(store: Any, data: dict[str, Any], now: float,
                        settings: Any = None) -> dict[str, Any]:
    jitter, instant = _settings(settings)
    job = start_hand_laundry(store, now, jitter_ratio=jitter, instant=instant, override=data)
    return _started_result(store, job, now)
