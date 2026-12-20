"""厨具/设施类型与体积：底座只认类型和参数，具体物件/世界背景由模型定义。"""
from __future__ import annotations

import copy
from typing import Any

from maimai_daily.world_condition import durability_text, object_durability

# 通用体积兜底（升）；模型可在 object.attrs.volume_l 覆盖。结构/户外大件按 0 计。
DEFAULT_VOLUME_L: dict[str, float] = {
    "sofa": 800.0, "bed": 900.0, "wardrobe": 500.0, "fridge": 350.0, "freezer": 400.0,
    "table": 260.0, "desk": 180.0, "chair": 45.0, "seat": 60.0, "bench": 180.0,
    "cabinet": 260.0, "bookshelf": 260.0, "shelf": 200.0, "counter": 600.0,
    "appliance": 35.0, "device": 8.0, "lamp": 12.0, "board": 30.0,
    "blackboard": 60.0, "basket": 12.0, "box": 20.0, "pot": 18.0, "machine": 180.0,
    "stall": 900.0, "shop": 1800.0, "shower": 40.0, "sink": 60.0, "faucet": 3.0,
    "mirror": 8.0, "clothesline": 5.0, "kitchen_counter": 600.0, "window": 15.0,
    "door": 80.0, "stairs": 220.0, "railing": 20.0, "sill": 4.0,
    "gate": 100.0, "entrance": 50.0, "hallway": 0.0, "landmark": 0.0, "tree": 0.0,
    "plaza": 0.0, "track": 0.0, "crossing": 0.0, "lane": 0.0, "bridge": 0.0,
    "shelter": 100.0, "hoop": 20.0, "bar": 20.0,
}
DEFAULT_SCENE_CAPACITY_L: dict[str, float] = {
    "city": 2_000_000_000.0, "large": 2_000_000.0,
    "small": 350_000.0, "room": 80_000.0,
}


def _num(value: Any) -> float | None:
    if type(value) not in (int, float):
        return None
    return float(value)


def clean_tool_types(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list) or len(raw) > 8:
        raise ValueError("bad_tool_types")
    out: list[str] = []
    for item in raw:
        text = " ".join(str(item or "").split())[:32]
        if not text:
            raise ValueError("bad_tool_type")
        if text not in out:
            out.append(text)
    return out


def object_tool_types(obj: dict[str, Any]) -> list[str]:
    attrs = obj.get("attrs") or {}
    raw = attrs.get("tool_types")
    if raw is None:
        raw = attrs.get("tool_type")
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    return [str(x).strip() for x in raw if str(x).strip()][:8]


def object_volume_l(obj: dict[str, Any]) -> float:
    attrs = obj.get("attrs") or {}
    value = _num(attrs.get("volume_l"))
    if value is not None:
        return max(0.0, min(1_000_000.0, value))
    t = str(obj.get("type") or "")
    return float(DEFAULT_VOLUME_L.get(t, 25.0))


def scene_capacity_l(scene: dict[str, Any]) -> float:
    value = _num(scene.get("capacity_l"))
    if value is not None and value >= 0:
        return value
    return DEFAULT_SCENE_CAPACITY_L.get(str(scene.get("tier") or ""), 80_000.0)


def scene_volume_summary(store: Any, scene_id: str | None = None) -> dict[str, Any]:
    sid = scene_id or str(store.data.get("current_location", {}).get("location_id") or "")
    scene = store.data.get("scenes", {}).get(sid)
    if not scene:
        return {"scene_id": sid, "capacity_l": 0.0, "used_l": 0.0,
                "free_l": 0.0, "overloaded": False, "objects": 0}
    used = sum(object_volume_l(o) for o in scene.get("objects", {}).values())
    cap = scene_capacity_l(scene)
    return {"scene_id": sid, "capacity_l": round(cap, 1), "used_l": round(used, 1),
            "free_l": round(cap - used, 1), "overloaded": used > cap + 1e-6,
            "objects": len(scene.get("objects", {}))}


def available_tools(store: Any, scene_id: str | None = None) -> list[dict[str, Any]]:
    sid = scene_id or str(store.data.get("current_location", {}).get("location_id") or "")
    scene = store.data.get("scenes", {}).get(sid, {})
    out = []
    for oid, obj in scene.get("objects", {}).items():
        types = object_tool_types(obj)
        if not types:
            continue
        attrs = obj.get("attrs") or {}
        out.append({"id": oid, "name": obj.get("name", oid), "tool_types": types,
                    "efficiency": max(0.5, min(2.0, _num(attrs.get("efficiency")) or 1.0)),
                    "quality": max(0.0, min(2.0, _num(attrs.get("quality")) or 1.0)),
                    "volume_l": object_volume_l(obj),
                    "durability": object_durability(obj),
                    "durability_text": durability_text(object_durability(obj))})
    return out


def select_tools(store: Any, tool_types: list[str], scene_id: str | None = None) -> dict[str, Any]:
    """每个 required type 选当前场景里该类型最好的一件；缺任一个→missing_tools。"""
    required = clean_tool_types(tool_types or [])
    tools = available_tools(store, scene_id)
    if not required:
        return {"ok": True, "missing": [], "tools": [], "efficiency": 1.0, "quality": 1.0}
    picked: list[dict[str, Any]] = []
    missing: list[str] = []
    for wanted in required:
        matches = [x for x in tools if any(t.casefold() == wanted.casefold()
                                           for t in x["tool_types"])
                   and x.get("durability", 1.0) > 0.0]
        if not matches:
            missing.append(wanted)
            continue
        best = max(matches, key=lambda x: (x["quality"] * x["efficiency"], x["quality"]))
        picked.append({"required": wanted, **best})
    if missing:
        return {"ok": False, "missing": missing, "tools": picked,
                "efficiency": 1.0, "quality": 1.0}
    eff = round(sum(x["efficiency"] for x in picked) / len(picked), 3)
    q = round(sum(x["quality"] for x in picked) / len(picked), 3)
    return {"ok": True, "missing": [], "tools": picked, "efficiency": eff, "quality": q}


def place_loose_item(store: Any, item_id: str, scene_id: str | None = None) -> dict[str, Any]:
    """把当前场景的 loose item（可用 catalog buy / shop 买来）摆成 scene.object。"""
    sid = scene_id or str(store.data.get("current_location", {}).get("location_id") or "")
    scene = store.data.get("scenes", {}).get(sid)
    if not scene:
        raise LookupError("bad_scene")
    bucket = store.data.setdefault("loose_items", {}).setdefault(sid, [])
    idx = next((i for i, x in enumerate(bucket) if x.get("id") == item_id), None)
    if idx is None:
        raise KeyError(item_id)
    item = bucket[idx]
    if int(item.get("qty", 1) or 0) <= 0:
        raise KeyError(item_id)
    objects = scene.setdefault("objects", {})
    if len(objects) >= 40:
        raise ValueError("too_many_objects")
    new_obj = {"name": str(item.get("name") or item_id), "type": str(item.get("type") or "object"),
               "hint": "", "detail": "", "attrs": copy.deepcopy(item.get("attrs") or {}),
               "capacity": 0, "contents": [], "senses": []}
    new_obj["attrs"].setdefault("durability", 1.0)
    v = object_volume_l(new_obj)
    used = sum(object_volume_l(o) for o in objects.values())
    if used + v > scene_capacity_l(scene) + 1e-6:
        raise ValueError("scene_volume_exceeded")
    oid = item_id
    suffix = 2
    while oid in objects:
        oid = f"{item_id}_{suffix}"
        suffix += 1
    new_obj["id"] = oid
    objects[oid] = new_obj
    item["qty"] = int(item.get("qty", 1)) - 1
    if item["qty"] <= 0:
        bucket.pop(idx)
    return {"item_id": oid, "name": new_obj["name"], "volume_l": v,
            "object": copy.deepcopy(new_obj), "volume": scene_volume_summary(store, sid)}
