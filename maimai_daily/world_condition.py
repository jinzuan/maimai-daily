"""物件耐久/修理 + 脏锅碗清洗/霉变 + 一次性餐具（v0.20 软模拟）。

麦麦看不到食物腐败数字；“看/闻/摸”的线索由 world_food 提供。
本模块只存内部状态（durability / dirt_level），对外给耐用状态与家务提示。
"""
from __future__ import annotations

import json
import math
from typing import Any

WEAR_BY_KIND = {"cook": 0.004, "craft": 0.004, "repair": 0.006, "use": 0.002}
DIRTY_START = {"cookware": 0.35, "tableware": 0.20, "workshop": 0.25}
DIRTY_PER_HOUR = {"cookware": 0.025, "tableware": 0.012, "workshop": 0.008}
MOLD_AT = 1.0
DISPOSABLE_BOWL = "disposable_bowl"
DISPOSABLE_CHOPSTICKS = "disposable_chopsticks"
DISPOSABLE_TYPES = (DISPOSABLE_BOWL, DISPOSABLE_CHOPSTICKS)
REPAIR_TYPES = ("repair", "workbench")


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, round(float(value), 4)))


def object_durability(obj: dict[str, Any]) -> float:
    try:
        value = float((obj.get("attrs") or {}).get("durability", 1.0))
    except (TypeError, ValueError):
        return 1.0
    return _clamp(value if math.isfinite(value) else 1.0)


def durability_text(value: float) -> str:
    if value >= 0.9:
        return "几乎全新"
    if value >= 0.65:
        return "有正常使用的磨损，还顺手"
    if value >= 0.4:
        return "有点旧了，用着还算稳"
    if value >= 0.15:
        return "明显松动/卡顿，该修了"
    if value > 0.0:
        return "快散架了，再用可能坏"
    return "已经坏了，用不了；得先修"


def ensure_condition(store: Any) -> None:
    """旧数据迁移：每个场景物件都有 0..1 的耐久，并准备好脏具篮子。"""
    store.data.setdefault("dirty_ware", {})
    store.data.setdefault("ware_seq", 0)
    for scene in (store.data.get("scenes") or {}).values():
        for obj in (scene.get("objects") or {}).values():
            if not isinstance(obj, dict):
                continue
            attrs = obj.setdefault("attrs", {})
            if not isinstance(attrs, dict):
                attrs = {}
                obj["attrs"] = attrs
            attrs["durability"] = object_durability(obj)


def current_scene(store: Any) -> dict[str, Any] | None:
    sid = str(store.data.get("current_location", {}).get("location_id") or "")
    return store.data.get("scenes", {}).get(sid)


def _scene_id(store: Any) -> str:
    return str(store.data.get("current_location", {}).get("location_id") or "")


def wear_tools(store: Any, tools: list[dict[str, Any]], kind: str, now: float) -> list[dict[str, Any]]:
    """按使用次数扣选中工具耐久（同一物件只扣一次）。"""
    scene = current_scene(store)
    amount = float(WEAR_BY_KIND.get(kind, WEAR_BY_KIND["use"]))
    if not scene:
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for tool in tools or []:
        oid = str(tool.get("id") or "")
        if not oid or oid in seen:
            continue
        seen.add(oid)
        obj = (scene.get("objects") or {}).get(oid)
        if not isinstance(obj, dict):
            continue
        before = object_durability(obj)
        attrs = obj.setdefault("attrs", {})
        after = _clamp(before - amount)
        attrs["durability"] = after
        attrs["last_wear_at"] = now
        out.append({"id": oid, "name": obj.get("name", oid), "durability": after,
                    "durability_text": durability_text(after), "worn": round(before - after, 4),
                    "broken": after <= 0.0})
    return out


def dirty_tools(store: Any, tools: list[dict[str, Any]], kind: str,
                now: float) -> list[dict[str, Any]]:
    """把刚用过的锅具/工作台记脏（同一物件去重，之后重复用会累加）。"""
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for tool in tools or []:
        oid = str(tool.get("id") or "")
        if not oid or oid in seen:
            continue
        seen.add(oid)
        rec = add_dirty_ware(store, "用过的" + str(tool.get("name") or oid), kind, now, oid)
        out.append(dirty_public(rec))
    return out


def add_dirty_ware(store: Any, name: str, kind: str, now: float,
                   source_object_id: str = "") -> dict[str, Any]:
    """做一顿饭/吃一餐留下脏锅碗；同一锅再弄脏会累加，不重复建。"""
    wares = store.data.setdefault("dirty_ware", {})
    if source_object_id:
        for rec in wares.values():
            if rec.get("source_object_id") == source_object_id and rec.get("kind") == kind:
                rec["dirt_level"] = _clamp(float(rec.get("dirt_level", 0.0)) + 0.16, 0.0, 3.0)
                rec["last_dirt_at"] = now
                return rec
    if len(wares) >= 40:
        oldest = min(wares, key=lambda k: float(wares[k].get("created_at", 0) or 0))
        wares.pop(oldest, None)
    seq = int(store.data.get("ware_seq", 0)) + 1
    store.data["ware_seq"] = seq
    rec = {"id": f"ware_{seq}", "name": name, "kind": kind, "created_at": now,
           "last_dirt_at": now, "dirt_level": float(DIRTY_START.get(kind, 0.25)),
           "wash_count": 0}
    if source_object_id:
        rec["source_object_id"] = source_object_id
    wares[rec["id"]] = rec
    return rec


def advance_dirty(store: Any, now: float) -> None:
    for rec in (store.data.get("dirty_ware") or {}).values():
        level = float(rec.get("dirt_level", 0.0))
        elapsed_h = max(0.0, (now - float(rec.get("last_dirt_at", now))) / 3600.0)
        if elapsed_h <= 0:
            continue
        rate = float(DIRTY_PER_HOUR.get(str(rec.get("kind") or ""), 0.01))
        rec["dirt_level"] = _clamp(level + rate * elapsed_h, 0.0, 3.0)
        rec["last_dirt_at"] = now


def _dirt_state(level: float) -> tuple[str, str]:
    if level >= 1.5:
        return "very_moldy", "厚厚的霉斑已经长成一片，发黑发绿，看着就难受"
    if level >= MOLD_AT:
        return "moldy", "已经发霉长毛了，黏着干硬的残渣，很难刷"
    if level >= 0.7:
        return "hard", "油垢干结了，越拖越难洗"
    if level >= 0.4:
        return "greasy", "油腻腻的，还没洗"
    if level > 0.06:
        return "slightly_dirty", "有点脏，泡着还没洗"
    return "clean", "干干净净"


def dirty_public(rec: dict[str, Any], level: float | None = None) -> dict[str, Any]:
    d = float(rec.get("dirt_level", 0.0) if level is None else level)
    state, text = _dirt_state(d)
    return {"id": rec.get("id"), "name": rec.get("name"), "kind": rec.get("kind"),
            "state": state, "state_text": text, "moldy": d >= MOLD_AT,
            "needs_wash": d > 0.06, "wash_count": int(rec.get("wash_count", 0))}


def dirty_ware_summary(store: Any, now: float) -> list[dict[str, Any]]:
    advance_dirty(store, now)
    wares = (store.data.get("dirty_ware") or {}).values()
    rows = [dirty_public(rec) for rec in wares if float(rec.get("dirt_level", 0)) > 0.06]
    return sorted(rows, key=lambda r: (0 if r["moldy"] else 1, r["id"] or ""))


def wash_ware(store: Any, ware_id: str, now: float) -> dict[str, Any]:
    """刷一次。越脏每刷一次去掉的越少；要多次才干净；会真的刷掉/治愈霉斑。"""
    advance_dirty(store, now)
    wares = store.data.setdefault("dirty_ware", {})
    rec = wares.get(ware_id)
    if rec is None:
        raise KeyError(ware_id)
    before = float(rec.get("dirt_level", 0.0))
    before_view = dirty_public(rec, before)
    power = 0.32 / (1.0 + max(0.0, before - 0.25) * 1.6)
    after = _clamp(before - power, 0.0, 3.0)
    rec["wash_count"] = int(rec.get("wash_count", 0)) + 1
    rec["last_dirt_at"] = now
    if after <= 0.06:
        wares.pop(ware_id, None)
        return {"cleaned": True, "state": "clean", "ware": before_view,
                "state_text": "终于洗干净了，可以接着用", "wash_count": rec["wash_count"]}
    rec["dirt_level"] = after
    after_view = dirty_public(rec, after)
    return {"cleaned": False, "state": after_view["state"], "ware": before_view,
            "state_text": after_view["state_text"], "wash_count": rec["wash_count"]}


def discard_ware(store: Any, ware_id: str, now: float) -> dict[str, Any]:
    """把用过的脏碗锅直接扔掉，不复用；不是洗，不返还。"""
    advance_dirty(store, now)
    wares = store.data.setdefault("dirty_ware", {})
    rec = wares.pop(ware_id, None)
    if rec is None:
        raise KeyError(ware_id)
    info = dirty_public(rec)
    return {"id": ware_id, "name": rec.get("name"), "discarded": True,
            "state": "discarded", "state_text": info["state_text"]}


def _repair_tool(store: Any, tool_id: str, target_id: str) -> dict[str, Any]:
    scene = current_scene(store)
    if not scene:
        raise LookupError("no_scene")
    if tool_id:
        obj = (scene.get("objects") or {}).get(tool_id)
        if obj is None:
            raise KeyError(tool_id)
        from maimai_daily.world_equipment import object_tool_types
        if not any(t in REPAIR_TYPES for t in object_tool_types(obj)):
            raise ValueError("not_a_repair_tool")
        if object_durability(obj) <= 0.0:
            raise ValueError("repair_tool_broken")
        return {"id": tool_id, "name": obj.get("name", tool_id), "obj": obj}
    from maimai_daily.world_equipment import available_tools
    candidates = [x for x in available_tools(store)
                  if any(t in REPAIR_TYPES for t in x.get("tool_types", []))
                  and x.get("durability", 0.0) > 0.0 and x.get("id") != target_id]
    if not candidates:
        raise ValueError("missing_repair_tool")
    best = max(candidates, key=lambda x: x.get("quality", 1.0) * x.get("efficiency", 1.0))
    return {"id": best["id"], "name": best["name"], "obj": (scene.get("objects") or {})[best["id"]]}


def repair_object(store: Any, object_id: str, now: float, tool_id: str = "") -> dict[str, Any]:
    """用带 repair/workbench 的物件修理当前场景的另一件物件。"""
    scene = current_scene(store)
    if not scene:
        raise LookupError("no_scene")
    target = (scene.get("objects") or {}).get(object_id)
    if target is None or object_id in (store.data.get("plants") or {}):
        raise KeyError(object_id)
    before = object_durability(target)
    if before >= 0.999:
        raise ValueError("not_damaged")
    tool = _repair_tool(store, tool_id, object_id)
    if tool["id"] == object_id:
        raise ValueError("cannot_repair_itself")
    tattrs = target.setdefault("attrs", {})
    quality = min(2.0, max(0.0, float(tool["obj"].get("attrs", {}).get("quality", 1.0) or 1.0)))
    restored = min(1.0, before + 0.18 + 0.24 * quality)
    tattrs["durability"] = _clamp(restored)
    tattrs["last_repaired_at"] = now
    tattrs["repair_count"] = int(tattrs.get("repair_count", 0)) + 1
    used = wear_tools(store, [tool], "repair", now)
    after_tool = object_durability(tool["obj"])
    return {"state": "repaired", "object_id": object_id, "name": target.get("name", object_id),
            "durability": tattrs["durability"], "durability_text": durability_text(tattrs["durability"]),
            "before": before, "restored": round(tattrs["durability"] - before, 4),
            "repair_tool": tool["id"], "repair_tool_name": tool["name"],
            "repair_tool_durability": after_tool, "repair_tool_text": durability_text(after_tool),
            "minutes": max(5, int(round((tattrs["durability"] - before) * 40))),
            "worn": used}


def disposable_counts(store: Any) -> dict[str, int]:
    counts = {DISPOSABLE_BOWL: 0, DISPOSABLE_CHOPSTICKS: 0}
    for bucket in (store.data.get("loose_items") or {}).values():
        for item in bucket:
            kind = item.get("type")
            if kind in counts:
                counts[kind] += int(item.get("qty", 0) or 0)
    return counts


def consume_disposable(store: Any) -> list[str]:
    """吃一餐用掉一只碗+一双筷子（可从任何 loose 堆里拿，视作随身带着）。"""
    took: list[str] = []
    for kind in DISPOSABLE_TYPES:
        found = False
        for bucket in (store.data.get("loose_items") or {}).values():
            for item in bucket:
                if item.get("type") != kind or int(item.get("qty", 0) or 0) <= 0:
                    continue
                item["qty"] = int(item["qty"]) - 1
                took.append(str(item.get("name") or kind))
                found = True
                break
            if found:
                break
        if not found:
            raise ValueError("missing_disposable_tableware")
    for bucket in list((store.data.get("loose_items") or {}).values()):
        bucket[:] = [i for i in bucket if int(i.get("qty", 0) or 0) > 0]
    return took


def tableware_choice(definition: dict[str, Any], requested: str = "") -> tuple[str, str]:
    """返回 (mode, label)：reusable 的 label 就是吃完要洗的那件容器（不一定是碗筷）。"""
    word = str(requested or "").strip().lower()
    category = str(definition.get("category") or "")
    self_heating = bool(definition.get("self_heating")) or category in (
        "self_heating", "instant_self_heating", "自热")
    if self_heating and (not word or word in ("none", "不用餐具", "免洗", "自热")):
        return "disposable", "自热食品自带盒"
    if not word:
        if category in ("meal", "soup", "medicine", "medicated_diet") or str(
                definition.get("unit") or "") in ("碗", "份", "盘"):
            return "reusable", "碗筷"
        return "none", ""
    if word in ("disposable", "一次性", "一次性碗筷"):
        return "disposable", "一次性碗筷"
    if word in ("none", "不用餐具", "免洗", "自热"):
        return "none", ""
    if word in ("reuse", "reusable", "反复用", "洗碗", "餐具"):
        return "reusable", "碗筷"
    if word in ("锅", "锅具", "pot", "锅子"):
        return "reusable", "锅"
    if word in ("盘", "盘子", "plate"):
        return "reusable", "盘子"
    if word in ("碗", "碗筷", "bowl"):
        return "reusable", "碗" if word == "碗" else "碗筷"
    if word in ("饭盒", "餐盒", "lunchbox"):
        return "reusable", "饭盒"
    if len(word) <= 20 and word.isprintable():
        return "reusable", word
    raise ValueError("bad_tableware")


def tableware_mode(definition: dict[str, Any], requested: str = "") -> str:
    return tableware_choice(definition, requested)[0]


def payload_dict(payload: str) -> dict[str, Any]:
    data = json.loads(payload or "{}")
    if not isinstance(data, dict):
        raise ValueError("bad_payload")
    return data


def condition_action(store: Any, action: str, payload: str, object_id: str,
                     now: float, settings: Any = None) -> dict[str, Any] | None:
    chore_actions = ("chore_list", "appliance_start", "chore_collect", "chore_ack",
                     "hang_clothes", "wardrobe_put", "wardrobe_take",
                     "clean", "wash_clothes")
    if action == "wash":
        from maimai_daily.world_chores import manual_wash_action
        return manual_wash_action(store, payload_dict(payload), object_id, now, settings)
    if action == "clean":
        from maimai_daily.world_chores import clean_action
        return clean_action(store, payload_dict(payload), object_id, now, settings)
    if action == "wash_clothes":
        from maimai_daily.world_chores import hand_laundry_action
        return hand_laundry_action(store, payload_dict(payload), now, settings)
    if action in chore_actions:
        from maimai_daily.world_chores import chore_action
        return chore_action(store, action, payload_dict(payload), object_id, now, settings)
    if action.startswith(("env_", "window_", "ac_", "heating_", "purifier_", "sensor_")):
        from maimai_daily.world_facilities import facility_action
        return facility_action(store, action, payload, object_id, now)
    if action not in ("repair", "discard_ware"):
        return None
    data = payload_dict(payload)
    if action == "repair":
        info = repair_object(store, object_id.strip(), now, str(data.get("tool_id") or "").strip())
        store.save()
        return {"success": True, "description": "ok",
                "content": (f"修了修{info['name']}：现在{info['durability_text']}；"
                            f"用了{info['repair_tool_name']}。"),
                "repair": info, **info}
    wid = str(data.get("id") or object_id or "").strip()
    if data.get("all"):
        ids = list((store.data.get("dirty_ware") or {}).keys())
        rows = [discard_ware(store, x, now) for x in ids]
        store.save()
        return {"success": True, "description": "ok",
                "content": f"把 {len(rows)} 件脏碗锅全扔了，不再复用。",
                "discarded": rows}
    if not wid:
        rows = dirty_ware_summary(store, now)
        text = "；".join(f"{x['id']} {x['name']}：{x['state_text']}" for x in rows) or "没有脏碗脏锅。"
        return {"success": True, "description": "ok", "content": text, "dirty_ware": rows}
    info = discard_ware(store, wid, now)
    store.save()
    return {"success": True, "description": "ok",
            "content": f"把{info['name']}扔了，不再复用。", **info}
