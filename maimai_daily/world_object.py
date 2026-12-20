"""生活圈物件动作/植物/散落物品 mixin（从 world.py 拆出，行为不变）。"""
from __future__ import annotations

import copy
from typing import Any

from maimai_daily.world_const import MAX_ACTIONS, MAX_LOOSE_ITEMS
from maimai_daily.world_utils import ID_RE, _text, _validate_attrs, plant_state



def harvest_result(store: Any, svc: Any, object_id: str, now: float) -> dict[str, Any]:
    """life_world harvest 的响应封装：失败给原因，成功写 day note 并保存。"""
    info = store.harvest_plant(object_id, now)
    if info.get("state") != "harvested":
        return {"success": False, "description": str(info.get("state")),
                "error": f"现在不能收获（{info.get('state_text', info.get('state'))}）。", **info}
    store.save()
    name = info["food"]["name"]
    svc.add_day_note(f"从{info['name']}收获了{name}。", "world_harvest")
    from maimai_daily.world_food import sanitize_food_for_tool
    return sanitize_food_for_tool({"success": True, "description": "ok",
            "content": f"从{info['name']}收获了{name}×{info['food'].get('remaining')}。", **info})


class WorldObjectMixin:
    def grow_plants(self, now: float) -> None:
        for plant in self.data["plants"].values():
            days = max(0.0, (now - float(plant.get("last_update", now))) / 86400.0)
            if days <= 0:
                continue
            plant["water"] = round(max(0.0, float(plant.get("water", 0.0))
                                       - float(plant.get("water_per_day", 0.04)) * days), 3)
            if float(plant["water"]) >= float(plant.get("min_water", 0.25)):
                plant["stage"] = round(min(1.0, float(plant.get("stage", 0.0))
                                           + days / float(plant.get("grow_days", 30))), 4)
            plant["last_update"] = now

    def move_plant(self, plant_id: str, scene_id: str, now: float) -> dict[str, Any]:
        plant = self.data["plants"].get(plant_id)
        if plant is None or scene_id not in self.data["scenes"]:
            raise KeyError(plant_id)
        self.grow_plants(now)
        plant["location"] = scene_id
        return {"id": plant_id, "name": plant["name"], "scene": self.data["scenes"][scene_id]["name"]}

    def use_action(self, action_id: str, object_id: str, now: float) -> dict[str, Any]:
        act = self.data["actions"].get(action_id)
        if act is None:
            raise KeyError(action_id)
        sid = self.data["current_location"].get("location_id") or ""
        scene = self.data["scenes"].get(sid)
        if scene is None:
            raise LookupError("no_scene")
        target = scene.get("objects", {}).get(object_id)
        if target is None:
            raise LookupError(object_id)
        if act.get("target_type") and target.get("type") != act["target_type"]:
            raise ValueError("wrong_target_type")
        contents = copy.deepcopy(target.get("contents", []))
        loose_buckets = copy.deepcopy(self.data["loose_items"])
        consumed: list[dict[str, Any]] = []
        for spec in act["inputs"]:
            qty = spec["qty"]
            left = qty
            for item in contents:
                if item.get("type") != spec["type"] or left <= 0:
                    continue
                take = min(int(item.get("qty", 1)), left)
                item["qty"] = int(item.get("qty", 1)) - take
                left -= take
                consumed.append({"name": item.get("name", ""), "type": item.get("type", ""), "qty": take})
            contents = [item for item in contents if int(item.get("qty", 0)) > 0]
            if left > 0:
                raise ValueError("insufficient_input")
        produced: list[dict[str, Any]] = []
        for spec in act["outputs"]:
            if spec["destination"] == "same":
                if len(contents) >= int(target.get("capacity", 0)):
                    raise ValueError("container_full")
                nid = spec["id"]
                existing = {str(item.get("id")) for item in contents}
                suffix = 2
                while nid in existing:
                    nid = f"{spec['id']}_{suffix}"
                    suffix += 1
                contents.append({"id": nid, "name": spec["name"], "type": spec["type"],
                                 "qty": spec["qty"], "attrs": spec["attrs"]})
                produced.append({"id": nid, "name": spec["name"], "qty": spec["qty"]})
            else:
                bucket = loose_buckets.setdefault(sid, [])
                if len(bucket) >= MAX_LOOSE_ITEMS:
                    raise ValueError("too_many_loose_items")
                nid = spec["id"]
                existing = {str(item.get("id")) for item in bucket}
                suffix = 2
                while nid in existing:
                    nid = f"{spec['id']}_{suffix}"
                    suffix += 1
                bucket.append({"id": nid, "name": spec["name"], "type": spec["type"],
                               "qty": spec["qty"], "attrs": spec["attrs"]})
                produced.append({"id": nid, "name": spec["name"], "qty": spec["qty"]})
        target["contents"] = contents
        self.data["loose_items"] = loose_buckets
        cur = float(self.data["cleanliness"].get(sid, 0.8))
        self.data["cleanliness"][sid] = round(max(0.0, min(1.0, cur + act["cleanliness_delta"])), 2)
        from maimai_daily.world_condition import wear_tools
        wear_tools(self, [{"id": object_id}], "use", now)
        return {"action": action_id, "consumed": consumed, "produced": produced,
                "cleanliness": self.data["cleanliness"][sid], "note": act.get("note", "")}

    def water_plant(self, plant_id: str, now: float) -> dict[str, Any]:
        plant = self.data["plants"].get(plant_id)
        if plant is None:
            raise KeyError(plant_id)
        self.grow_plants(now)
        plant["water"] = 1.0
        return {"id": plant_id, "name": plant["name"], "species": plant["species"],
                "state": plant_state(plant), "water": 1.0}

    def harvest_plant(self, plant_id: str, now: float) -> dict[str, Any]:
        plant = self.data["plants"].get(plant_id)
        if plant is None:
            raise KeyError(plant_id)
        self.grow_plants(now)
        yield_food_id = str(plant.get("yield_food_id") or "")
        base = {"id": plant_id, "name": plant.get("name", plant_id),
                "state_text": plant_state(plant), "stage_percent": round(float(plant.get("stage", 0)) * 100)}
        if not yield_food_id:
            return {**base, "state": "no_yield"}
        if float(plant.get("stage", 0.0)) < 1.0:
            return {**base, "state": "not_ready"}
        if float(plant.get("water", 0.0)) < float(plant.get("min_water", 0.25)):
            return {**base, "state": "too_dry"}
        if yield_food_id not in self.data.get("food_defs", {}):
            raise ValueError("unknown_yield_food")
        food = self._new_food(yield_food_id, now, amount=float(plant.get("yield_amount", 1.0)))
        plant["stage"] = 0.0
        plant["water"] = round(max(0.0, float(plant.get("water", 0.0)) - 0.1), 3)
        plant["harvest_count"] = int(plant.get("harvest_count", 0)) + 1
        plant["last_update"] = now
        return {**base, "state": "harvested", "food": self.food_view(food, now),
                "harvest_count": plant["harvest_count"], "stage_percent": 0.0}

    def _add_loose(self, scene_id: str, item: dict[str, Any]) -> None:
        bucket = self.data["loose_items"].setdefault(scene_id, [])
        if len(bucket) >= MAX_LOOSE_ITEMS:
            raise ValueError("too_many_loose_items")
        bucket.append(copy.deepcopy(item))

    def plants_in(self, scene_id: str, now: float) -> list[dict[str, Any]]:
        self.grow_plants(now)
        return [{"id": pid, "name": p["name"], "hint": f"{p['species']} · {plant_state(p)}"}
                for pid, p in self.data["plants"].items() if p.get("location") == scene_id]

    def set_action(self, payload: dict[str, Any]) -> dict[str, Any]:
        """声明一个通用动作：消耗容器 contents 的 inputs，产出 outputs。"""
        if not isinstance(payload, dict):
            raise ValueError("bad_payload")
        aid = _text(payload.get("id"), 32)
        if not ID_RE.match(aid):
            raise ValueError("bad_action_id")
        if aid not in self.data["actions"] and len(self.data["actions"]) >= MAX_ACTIONS:
            raise ValueError("too_many_actions")
        inputs = payload.get("inputs") or []
        outputs = payload.get("outputs") or []
        if not isinstance(inputs, list) or len(inputs) > 4:
            raise ValueError("bad_inputs")
        if not isinstance(outputs, list) or len(outputs) > 4:
            raise ValueError("bad_outputs")
        norm_in = []
        for spec in inputs:
            if not isinstance(spec, dict):
                raise ValueError("bad_input")
            try:
                qty = int(spec.get("qty", 1))
            except (TypeError, ValueError):
                raise ValueError("bad_input_qty")
            if not 1 <= qty <= 20:
                raise ValueError("bad_input_qty")
            item_type = _text(spec.get("type"), 32)
            if not item_type:
                raise ValueError("bad_input_type")
            norm_in.append({"type": item_type, "qty": qty})
        norm_out = []
        for spec in outputs:
            if not isinstance(spec, dict):
                raise ValueError("bad_output")
            try:
                qty = int(spec.get("qty", 1))
            except (TypeError, ValueError):
                raise ValueError("bad_output_qty")
            if not 1 <= qty <= 20:
                raise ValueError("bad_output_qty")
            norm_out.append({"id": _text(spec.get("id"), 32) or "item",
                             "name": _text(spec.get("name"), 40) or "产物",
                             "type": _text(spec.get("type"), 32) or "waste",
                             "qty": qty,
                             "destination": "same" if spec.get("destination") == "same" else "scene",
                             "attrs": _validate_attrs(spec.get("attrs"))})
        try:
            delta = float(payload.get("cleanliness_delta", 0))
        except (TypeError, ValueError):
            raise ValueError("bad_cleanliness_delta")
        delta = max(-0.5, min(0.5, delta))
        action = {"id": aid, "target_type": _text(payload.get("target_type"), 32),
                  "inputs": norm_in, "outputs": norm_out, "cleanliness_delta": delta,
                  "note": _text(payload.get("note"), 100)}
        self.data["actions"][aid] = action
        return {"id": aid, "inputs": len(norm_in), "outputs": len(norm_out)}
