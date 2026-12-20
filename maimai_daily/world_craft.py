"""通用制作域：工作台/工具 + 步骤，把食材或散落材料做成可用 loose item。"""
from __future__ import annotations

import copy
import json
from typing import Any

from maimai_daily.world_equipment import clean_tool_types, select_tools
from maimai_daily.world_food import clean_cooking_steps
from maimai_daily.world_condition import dirty_tools, wear_tools
from maimai_daily.world_utils import ID_RE, _text, _validate_attrs


class WorldCraftMixin:
    def _craft_output(self, payload: dict[str, Any]) -> dict[str, Any]:
        raw = payload.get("output") if isinstance(payload.get("output"), dict) else {}
        otype = _text(raw.get("type") or payload.get("output_type"), 32)
        name = _text(raw.get("name") or payload.get("output_name"), 40) or otype
        if not otype:
            raise ValueError("bad_craft_output")
        return {"id": _text(raw.get("id"), 32) or "", "name": name, "type": otype,
                "attrs": _validate_attrs(raw.get("attrs") or {})}

    def craft_recipe_define(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("bad_payload")
        rid = _text(payload.get("id"), 32)
        recipes = self.data.setdefault("craft_recipes", {})
        if not ID_RE.match(rid) or (rid not in recipes and len(recipes) >= 200):
            raise ValueError("bad_craft_recipe_id")
        raw_inputs = payload.get("inputs") or []
        if not isinstance(raw_inputs, list) or not raw_inputs or len(raw_inputs) > 8:
            raise ValueError("bad_craft_inputs")
        clean: list[dict[str, Any]] = []
        for req in raw_inputs:
            if not isinstance(req, dict):
                raise ValueError("bad_craft_input")
            food_id = _text(req.get("food_id"), 32)
            item_type = _text(req.get("item_type") or req.get("type"), 32)
            item_id = _text(req.get("item_id"), 32)
            if sum(1 for x in (food_id, item_type, item_id) if x) != 1:
                raise ValueError("bad_craft_input")
            try:
                amount = float(req.get("amount", 1))
            except (TypeError, ValueError):
                raise ValueError("bad_craft_amount")
            if not 0.0001 <= amount <= 100000:
                raise ValueError("bad_craft_amount")
            if food_id:
                if food_id not in self.data.get("food_defs", {}):
                    raise ValueError("unknown_craft_input_food")
                clean.append({"kind": "food", "food_id": food_id, "amount": amount})
            else:
                if abs(amount - round(amount)) > 1e-9:
                    raise ValueError("bad_craft_amount")
                clean.append({"kind": "item", "match": "id" if item_id else "type",
                              "key": item_id or item_type, "amount": int(round(amount))})
        try:
            minutes = int(float(payload.get("minutes", 20)))
        except (TypeError, ValueError):
            raise ValueError("bad_craft_minutes")
        if not 1 <= minutes <= 240:
            raise ValueError("bad_craft_minutes")
        steps = clean_cooking_steps(payload.get("steps") or payload.get("techniques"))
        tool_types = clean_tool_types(payload.get("tool_types") or payload.get("required_tools")
                                      or payload.get("tools"))
        for step in steps:
            if step.get("tool") and step["tool"] not in tool_types:
                tool_types.append(step["tool"])
        recipe = {"id": rid, "name": _text(payload.get("name"), 40) or rid,
                  "inputs": clean, "output": self._craft_output(payload),
                  "minutes": minutes, "steps": steps, "tool_types": tool_types,
                  "note": _text(payload.get("note"), 200)}
        recipes[rid] = recipe
        return copy.deepcopy(recipe)

    def _take_craft_inputs(self, recipe: dict[str, Any], now: float) -> list[dict[str, Any]]:
        sid = self.data.get("current_location", {}).get("location_id") or ""
        foods = self.data.get("foods", {})
        food_inputs = [x for x in recipe["inputs"] if x["kind"] == "food"]
        for req in food_inputs:
            available = sum(float(x.get("remaining", 0)) for x in foods.values()
                            if x.get("def_id") == req["food_id"]
                            and self.food_view(x, now)["edible"])
            if available + 1e-9 < req["amount"]:
                raise ValueError("missing_craft_material")
        bucket = self.data.setdefault("loose_items", {}).get(sid, [])
        left = [int(x.get("qty", 1) or 0) for x in bucket]
        plan: list[tuple[int, int]] = []
        for req in (x for x in recipe["inputs"] if x["kind"] == "item"):
            need = int(req["amount"])
            for i, item in enumerate(bucket):
                if left[i] <= 0 or need <= 0:
                    continue
                match = (str(item.get("id")) == req["key"] if req["match"] == "id"
                         else str(item.get("type")) == req["key"])
                if not match:
                    continue
                take = min(need, left[i])
                plan.append((i, take))
                left[i] -= take
                need -= take
                if need <= 0:
                    break
            if need > 0:
                raise ValueError("missing_craft_material")
        consumed: list[dict[str, Any]] = []
        if food_inputs:
            consumed += self._consume_recipe_inputs(
                {"inputs": [{"food_id": x["food_id"], "amount": x["amount"]} for x in food_inputs]}, now)
        for i, take in plan:
            consumed.append({"id": bucket[i].get("id"), "type": bucket[i].get("type"),
                             "amount": take, "kind": "item"})
        if plan:
            for i in range(len(bucket)):
                bucket[i]["qty"] = left[i]
            self.data["loose_items"][sid] = [x for i, x in enumerate(bucket) if left[i] > 0]
        return consumed

    def crafting_proficiency(self, recipe_id: str) -> dict[str, Any]:
        raw = float(self.data.setdefault("crafting_recipe_skills", {}).get(recipe_id, 0.0))
        counts = self.data.setdefault("crafting_counts", {})
        total = sum(int(v) for v in counts.values())
        bonus = round(min(0.08, total * 0.0025), 4)
        return {"recipe_id": recipe_id, "recipe_skill": round(raw, 3),
                "global_bonus": bonus, "effective_skill": round(min(1.0, raw + bonus), 3),
                "crafting_count": int(counts.get(recipe_id, 0)), "total_crafting_count": total}

    def craft_step(self, recipe_id: str, now: float) -> dict[str, Any]:
        recipe = self.data.get("craft_recipes", {}).get(recipe_id)
        if recipe is None:
            raise KeyError(recipe_id)
        self.food_advance(now)
        jobs = self.data.setdefault("craft_jobs", {})
        job = jobs.get(recipe_id)
        if job is not None and now < float(job.get("ready_at", 0) or 0):
            return {"state": "working", "recipe": copy.deepcopy(recipe),
                    "remaining_minutes": max(1, int((float(job["ready_at"]) - now + 59) // 60))}
        if job is not None:
            proficiency = self.crafting_proficiency(recipe_id)
            skill = float(proficiency["effective_skill"])
            tq = float(job.get("tool_quality", 1.0) or 1.0)
            quality = round(min(1.0, max(0.0, 0.5 + 0.5 * skill + 0.15 * (tq - 1.0))), 3)
            attrs = copy.deepcopy(recipe["output"].get("attrs") or {})
            attrs.update({"craft_quality": quality, "craft_recipe": recipe_id})
            got = self.acquire_item({"id": recipe["output"].get("id") or recipe_id,
                                     "name": recipe["output"]["name"],
                                     "type": recipe["output"]["type"], "attrs": attrs},
                                    "produced", now, amount=0, note=f"craft:{recipe_id}")
            raw_before = float(proficiency["recipe_skill"])
            self.data.setdefault("crafting_recipe_skills", {})[recipe_id] = round(
                min(1.0, raw_before + 0.004 + 0.035 * (1.0 - raw_before)), 3)
            counts = self.data.setdefault("crafting_counts", {})
            counts[recipe_id] = int(counts.get(recipe_id, 0)) + 1
            jobs.pop(recipe_id, None)
            after = self.crafting_proficiency(recipe_id)
            return {"state": "done", "item": got["item"], "recipe": copy.deepcopy(recipe),
                    "quality": quality, "skill": after["effective_skill"],
                    "skill_before": skill, "recipe_skill": after["recipe_skill"],
                    "global_bonus": after["global_bonus"], "crafting_count": after["crafting_count"],
                    "tool_quality": tq}
        other = next((v for v in jobs.values() if isinstance(v, dict)), None)
        if other is not None:
            return {"state": "busy", "recipe": copy.deepcopy(recipe),
                    "crafting_recipe_id": other.get("recipe_id")}
        tool_check = select_tools(self, list(recipe.get("tool_types") or []))
        if not tool_check.get("ok"):
            return {"state": "missing_tools", "recipe": copy.deepcopy(recipe),
                    "missing_tools": tool_check.get("missing", []),
                    "tools": tool_check.get("tools", [])}
        consumed = self._take_craft_inputs(recipe, now)
        base_minutes = max(1, min(240, int(recipe.get("minutes") or 20)))
        eff = float(tool_check.get("efficiency", 1.0) or 1.0)
        minutes = max(1, min(240, int(round(base_minutes / max(0.5, min(2.0, eff))))))
        job = {"recipe_id": recipe_id, "started_at": now, "ready_at": now + minutes * 60,
               "minutes": minutes, "base_minutes": base_minutes,
               "tool_types": list(recipe.get("tool_types") or []),
               "tools": copy.deepcopy(tool_check.get("tools", [])),
               "tool_efficiency": round(eff, 3),
               "tool_quality": float(tool_check.get("quality", 1.0) or 1.0)}
        jobs[recipe_id] = job
        wear_tools(self, job["tools"], "craft", now)
        job["dirty_ware"] = dirty_tools(self, job["tools"], "workshop", now)
        return {"state": "started", "recipe": copy.deepcopy(recipe), "job": copy.deepcopy(job),
                "received": consumed, "minutes": minutes, "base_minutes": base_minutes,
                "tool_efficiency": job["tool_efficiency"], "tools": tool_check.get("tools", []),
                "proficiency": self.crafting_proficiency(recipe_id)}


def craft_action(store: Any, action: str, payload: str, now: float) -> dict[str, Any]:
    """life_world craft_define / craft_step 的工具层适配（不依赖 MaiBot）。"""
    data = json.loads(payload or "{}")
    if action == "craft_define":
        recipe = store.craft_recipe_define(data)
        store.save()
        return {"success": True, "description": "ok",
                "content": f"记下了制作配方「{recipe['name']}」：{recipe['minutes']}分钟，"
                           f"需要设施 {'/'.join(recipe['tool_types']) or '无'}。", "recipe": recipe}
    info = store.craft_step(str(data.get("recipe_id") or data.get("id") or ""), now)
    store.save()
    state = info.get("state")
    if state == "started":
        return {"success": True, "description": "ok",
                "content": f"开始制作「{info['recipe']['name']}」，约 {info['minutes']} 分钟。", **info}
    if state == "done":
        return {"success": True, "description": "ok",
                "content": f"做好了「{info['item']['name']}」，品质 {info['quality']}。", **info}
    if state == "working":
        return {"success": True, "description": "working",
                "content": f"「{info['recipe']['name']}」还在制作，约剩 "
                           f"{info['remaining_minutes']} 分钟。", **info}
    if state == "missing_tools":
        return {"success": False, "description": "missing_tools",
                "error": f"缺少设施：{info.get('missing_tools', [])}；还没有扣材料。", **info}
    if state == "busy":
        return {"success": False, "description": "busy",
                "error": f"手头还有制作：{info.get('crafting_recipe_id', '')}。", **info}
    return {"success": False, "description": str(state), **info}
