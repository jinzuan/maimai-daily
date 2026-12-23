"""做饭熟练度与耗时：原料先消耗，到点再收菜；做得多，火候更稳、味道更好。"""
from __future__ import annotations

import copy
from typing import Any

from maimai_daily.world_food import MAX_FOOD_ITEMS, clean_cooking_steps
from maimai_daily.world_equipment import clean_tool_types, select_tools
from maimai_daily.world_condition import dirty_tools, wear_tools


class WorldCookingMixin:
    COOKING_GLOBAL_RATE = 0.0025
    COOKING_GLOBAL_CAP = 0.08

    def _cook_odor(self, amount: float, note: str) -> None:
        from maimai_daily.world_environment import add_odor
        sid = (self.data.get("current_location") or {}).get("location_id") or ""
        env = ((self.data.get("scenes") or {}).get(sid) or {}).get("environment")
        if isinstance(env, dict):
            add_odor(env, amount, note)

    def cooking_proficiency(self, recipe_id: str) -> dict[str, Any]:
        """每道菜自己的熟练度 + 总做菜次数给所有菜的小加成（不回写单菜值）。"""
        skills = self.data.setdefault("cooking_recipe_skills", {})
        try:
            raw = float(skills.get(recipe_id, 0.0) or 0.0)
        except (TypeError, ValueError):
            raw = 0.0
        raw = round(max(0.0, min(1.0, raw)), 3)
        counts = self.data.setdefault("cooking_counts", {})
        try:
            count = int(counts.get(recipe_id, 0) or 0)
        except (TypeError, ValueError):
            count = 0
        total = sum(int(v or 0) for v in counts.values())
        bonus = round(min(self.COOKING_GLOBAL_CAP, total * self.COOKING_GLOBAL_RATE), 4)
        return {"recipe_id": recipe_id, "recipe_skill": raw, "global_bonus": bonus,
                "effective_skill": round(min(1.0, raw + bonus), 3),
                "cooking_count": count, "total_cooking_count": total}

    def cooking_skill(self, recipe_id: str) -> float:
        return float(self.cooking_proficiency(recipe_id)["effective_skill"])

    def _consume_recipe_inputs(self, recipe: dict[str, Any], now: float) -> list[dict[str, Any]]:
        foods = self.data.get("foods", {})
        if len(foods) >= MAX_FOOD_ITEMS:
            raise ValueError("too_many_foods")
        required: dict[str, float] = {}
        for req in recipe.get("inputs", []):
            required[req["food_id"]] = required.get(req["food_id"], 0.0) + float(req["amount"])
        for fid, amount in required.items():
            available = sum(float(x.get("remaining", 0)) for x in foods.values()
                            if x.get("def_id") == fid and self.food_view(x, now)["edible"])
            if available + 1e-9 < amount:
                raise ValueError("missing_ingredient")
        consumed: list[dict[str, Any]] = []
        for fid, amount in required.items():
            need = amount
            candidates = sorted((x for x in foods.values() if x.get("def_id") == fid
                                 and self.food_view(x, now)["edible"]),
                                key=lambda x: float(x.get("expires_at", 0)))
            for record in candidates:
                take = min(need, float(record.get("remaining", 0.0)))
                self._mark_opened(record, now)
                record["remaining"] = round(float(record["remaining"]) - take, 4)
                consumed.append({"id": record["id"], "def_id": fid, "amount": round(take, 4)})
                need -= take
                if record["remaining"] <= 1e-9:
                    foods.pop(record["id"], None)
                if need <= 1e-9:
                    break
        return consumed

    def food_cook_step(self, recipe_id: str, now: float,
                       ambient_temp_c: float | None = None,
                       ambient_humidity: float | None = None) -> dict[str, Any]:
        recipe = self.data.get("recipes", {}).get(recipe_id)
        if recipe is None:
            raise KeyError(recipe_id)
        self.food_advance(now, ambient_temp_c, ambient_humidity)
        jobs = self.data.setdefault("cook_jobs", {})
        job = jobs.get(recipe_id)
        if job is None:
            other = next((v for v in jobs.values() if isinstance(v, dict)), None)
            if other is not None or self.data.get("improv_job"):
                return {"state": "busy", "recipe": copy.deepcopy(recipe),
                        "cooking_recipe_id": other.get("recipe_id") if other else "improvise"}
            tool_types = list(recipe.get("tool_types") or [])
            tool_check = select_tools(self, tool_types)
            if not tool_check.get("ok"):
                return {"state": "missing_tools", "recipe": copy.deepcopy(recipe),
                        "missing_tools": tool_check.get("missing", []),
                        "tools": tool_check.get("tools", [])}
            consumed = self._consume_recipe_inputs(recipe, now)
            base_minutes = max(1, min(240, int(recipe.get("minutes") or 20)))
            eff = float(tool_check.get("efficiency", 1.0) or 1.0)
            minutes = max(1, min(240, int(round(base_minutes / max(0.5, min(2.0, eff))))))
            job = {"recipe_id": recipe_id, "started_at": now,
                   "ready_at": now + minutes * 60, "minutes": minutes,
                   "base_minutes": base_minutes, "tool_types": tool_types,
                   "tools": copy.deepcopy(tool_check.get("tools", [])),
                   "tool_efficiency": round(eff, 3),
                   "tool_quality": float(tool_check.get("quality", 1.0) or 1.0)}
            jobs[recipe_id] = job
            wear_tools(self, job["tools"], "cook", now)
            job["dirty_ware"] = dirty_tools(self, job["tools"], "cookware", now)
            self._cook_odor(0.18, "热锅和食材的香味")
            return {"state": "started", "job": copy.deepcopy(job), "received": consumed,
                    "recipe": copy.deepcopy(recipe), "base_minutes": base_minutes,
                    "minutes": minutes, "tool_types": tool_types,
                    "tool_efficiency": job["tool_efficiency"],
                    "tool_quality": job["tool_quality"],
                    "tools": tool_check.get("tools", []),
                    "proficiency": self.cooking_proficiency(recipe_id)}
        ready_at = float(job.get("ready_at", 0) or 0)
        if now < ready_at:
            return {"state": "cooking", "recipe": copy.deepcopy(recipe),
                    "remaining_minutes": max(1, int((ready_at - now + 59) // 60))}
        proficiency = self.cooking_proficiency(recipe_id)
        skill = float(proficiency["effective_skill"])
        tool_quality = float(job.get("tool_quality", 1.0) or 1.0)
        quality = round(min(1.0, max(0.0, 0.5 + 0.5 * skill
                                       + 0.15 * (tool_quality - 1.0))), 3)
        dish = self._new_food(recipe["output_food_id"], now)
        dish["cook_quality"] = quality
        dish["cook_recipe"] = recipe_id
        extras = copy.deepcopy(job.get("extra_inputs") or [])
        if extras:
            dish["cook_extras"] = extras
        raw_before = float(proficiency["recipe_skill"])
        gained = round(0.004 + 0.035 * (1.0 - raw_before), 3)
        self.data.setdefault("cooking_recipe_skills", {})[recipe_id] = round(
            min(1.0, raw_before + gained), 3)
        counts = self.data.setdefault("cooking_counts", {})
        counts[recipe_id] = int(counts.get(recipe_id, 0)) + 1
        jobs.pop(recipe_id, None)
        self._cook_odor(0.4, "饭菜香")
        after = self.cooking_proficiency(recipe_id)
        return {"state": "done", "food": self.food_view(dish, now),
                "recipe": copy.deepcopy(recipe), "quality": quality,
                "skill": after["effective_skill"], "skill_before": skill,
                "recipe_skill": after["recipe_skill"], "global_bonus": after["global_bonus"],
                "cooking_count": after["cooking_count"],
                "total_cooking_count": after["total_cooking_count"],
                "tool_quality": tool_quality}

    def _improvise_ingredient_names(self, inputs: list[dict[str, Any]]) -> list[str]:
        defs = self.data.get("food_defs", {})
        out = []
        for x in inputs:
            name = defs.get(str(x.get("food_id")), {}).get("name", x.get("food_id"))
            out.append(f"{name}×{float(x.get('amount', 0)):g}")
        return out

    def _improvise_analysis(self, payload: dict[str, Any]) -> dict[str, Any]:
        keys = ("flavor_notes", "flavor_profile", "nutrition", "preference",
                "satiety_per_serving", "satiety_hours", "glycemic_index", "tasting")
        out = {k: copy.deepcopy(payload[k]) for k in keys
               if k in payload and payload[k] is not None}
        notes = out.get("flavor_notes")
        if isinstance(notes, str):
            cleaned = notes.replace("，", ",").replace("、", ",").replace("；", ",").replace(";", ",")
            out["flavor_notes"] = [x.strip() for x in cleaned.split(",") if x.strip()][:10]
        return out

    def food_improvise_step(self, payload: dict[str, Any], now: float,
                            ambient_temp_c: float | None = None,
                            ambient_humidity: float | None = None) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("bad_payload")
        self.food_advance(now, ambient_temp_c, ambient_humidity)
        job = self.data.get("improv_job")
        if job is None:
            return self._improvise_start(payload, now)
        analysis = self._improvise_analysis(payload)
        if analysis:
            job.setdefault("analysis", {}).update(analysis)
        ready_at = float(job.get("ready_at", 0) or 0)
        if now < ready_at:
            inputs = job.get("ingredients", [])
            out = {"state": "cooking", "name": job.get("name", ""),
                   "remaining_minutes": max(1, int((ready_at - now + 59) // 60)),
                   "ingredients": copy.deepcopy(inputs),
                   "ingredient_names": self._improvise_ingredient_names(inputs),
                   "analysis_saved": bool(analysis),
                   "has_analysis": bool(job.get("analysis"))}
            if analysis:
                out["analysis"] = copy.deepcopy(job.get("analysis"))
            return out
        return self._improvise_finish(job, now, ambient_temp_c, ambient_humidity)

    def _improvise_start(self, payload: dict[str, Any], now: float) -> dict[str, Any]:
        jobs = self.data.get("cook_jobs", {})
        if jobs:
            key = next(iter(jobs))
            return {"state": "busy", "cooking_recipe_id": key}
        based_on = str(payload.get("based_on") or "").strip()
        base = self.data.get("recipes", {}).get(based_on) if based_on else None
        if based_on and base is None:
            raise ValueError("unknown_base_recipe")
        name = " ".join(str(payload.get("name") or "").split())[:40]
        if not name and base is not None:
            name = (str(base.get("name") or "菜") + "·改版")[:40]
        if not name:
            raise ValueError("improvise_requires_name")
        raw = payload.get("ingredients")
        if raw is None and base is not None:
            raw = copy.deepcopy(base.get("inputs") or [])
        if not isinstance(raw, list) or not 1 <= len(raw) <= 8:
            raise ValueError("bad_ingredients")
        inputs = []
        for req in raw:
            if not isinstance(req, dict):
                raise ValueError("bad_ingredient")
            fid = str(req.get("food_id") or req.get("def_id") or "").strip()
            if fid not in self.data.get("food_defs", {}):
                raise ValueError("unknown_ingredient")
            try:
                amount = float(1 if req.get("amount") is None else req.get("amount"))
            except (TypeError, ValueError):
                raise ValueError("bad_ingredient_amount")
            if not 0 < amount <= 100000:
                raise ValueError("bad_ingredient_amount")
            inputs.append({"food_id": fid, "amount": round(amount, 4)})
        minutes = payload.get("minutes") or (10 + 5 * len(inputs))
        try:
            minutes = int(minutes)
        except (TypeError, ValueError):
            raise ValueError("bad_minutes")
        if not 1 <= minutes <= 240:
            raise ValueError("bad_minutes")
        steps = clean_cooking_steps(payload.get("steps") or payload.get("techniques"))
        explicit_tools = payload.get("tool_types") or payload.get("required_tools") or payload.get("tools")
        tool_types = clean_tool_types(explicit_tools)
        if not explicit_tools and base is not None:
            tool_types = list(base.get("tool_types") or [])
        for step in steps:
            if step.get("tool") and step["tool"] not in tool_types:
                tool_types.append(step["tool"])
        if not tool_types:
            # 没写步骤/工具的即兴菜也默认要厨房基础设施，避免空要求绕过场景约束。
            tool_types = ["prep", "stove"]
        tool_check = select_tools(self, tool_types)
        if not tool_check.get("ok"):
            return {"state": "missing_tools", "name": name,
                    "ingredient_names": self._improvise_ingredient_names(inputs),
                    "requirements": tool_types,
                    "missing_tools": tool_check.get("missing", []),
                    "tools": tool_check.get("tools", [])}
        base_minutes = int(minutes)
        eff = float(tool_check.get("efficiency", 1.0) or 1.0)
        minutes = max(1, min(240, int(round(base_minutes / max(0.5, min(2.0, eff))))))
        consumed = self._consume_recipe_inputs({"inputs": inputs}, now)
        job = {"name": name, "ingredients": inputs, "started_at": now,
               "ready_at": now + minutes * 60, "minutes": minutes,
               "base_minutes": base_minutes, "steps": steps, "tool_types": tool_types,
               "tools": copy.deepcopy(tool_check.get("tools", [])),
               "tool_efficiency": round(eff, 3),
               "tool_quality": float(tool_check.get("quality", 1.0) or 1.0)}
        if base is not None:
            job["based_on"] = based_on
            job["based_on_name"] = str(base.get("name") or based_on)
            base_tasting = base.get("tasting") or self.data.get("food_defs", {}).get(
                base.get("output_food_id"), {}).get("tasting") or {}
            if base_tasting:
                job["based_on_tasting"] = copy.deepcopy(base_tasting)
        analysis = self._improvise_analysis(payload)
        if analysis:
            job["analysis"] = analysis
        self.data["improv_job"] = job
        wear_tools(self, job["tools"], "cook", now)
        job["dirty_ware"] = dirty_tools(self, job["tools"], "cookware", now)
        self._cook_odor(0.18, "热锅和食材的香味")
        return {"state": "started", "name": name, "job": copy.deepcopy(job),
                "received": consumed, "minutes": minutes,
                "analysis_saved": bool(analysis),
                "based_on": job.get("based_on"), "based_on_name": job.get("based_on_name"),
                "steps": copy.deepcopy(steps), "base_minutes": base_minutes,
                "tool_types": tool_types, "tool_efficiency": job["tool_efficiency"],
                "tool_quality": job["tool_quality"], "tools": tool_check.get("tools", []),
                "ingredient_names": self._improvise_ingredient_names(inputs)}

    def _improvise_finish(self, job: dict[str, Any], now: float,
                          ambient_temp_c: float | None = None,
                          ambient_humidity: float | None = None) -> dict[str, Any]:
        inputs = job.get("ingredients", [])
        names = self._improvise_ingredient_names(inputs)
        data = dict(job.get("analysis") or {})
        if not data:
            base_note = (f"这是基于「{job.get('based_on_name')}」的改版。" if job.get("based_on")
                         else "")
            prompt = (f"{base_note}到时间了，{job.get('name', '新菜')}已经出锅成形。你放了："
                      f"{'、'.join(names)}。现在根据这些食材和做法，用你的味觉经验分析它："
                      "给 flavor_notes（2-6个味道/口感短词，数组）、flavor_profile"
                      "（sweet/sour/bitter/spicy/salty/umami 各0~1）、preference、可选 nutrition、"
                      "satiety_per_serving；还要给 tasting：smell（气味）、taste（味觉）、"
                      "temperature_c（刚出锅温度）、evolution（列表，每项 after_minutes/"
                      "temperature_c/smell/taste，至少给 0 分钟和 20 分钟两段，写清随时间"
                      "怎么变凉、变味）。带这些再调用一次 improvise；不用重复放食材。")
            return {"state": "needs_analysis", "name": job.get("name", ""),
                    "ingredients": copy.deepcopy(inputs), "ingredient_names": names,
                    "based_on": job.get("based_on"),
                    "based_on_tasting": copy.deepcopy(job.get("based_on_tasting")),
                    "prompt": prompt}
        name = " ".join(str(data.get("name") or job.get("name") or "即兴小炒").split())[:40]
        name = name or "即兴小炒"
        seq = int(self.data.get("invent_seq", 0) or 0)
        while True:
            seq += 1
            rid, did = f"invent_{seq}", f"invent_dish_{seq}"
            if (rid not in self.data.get("recipes", {})
                    and did not in self.data.get("food_defs", {})):
                break
        self.data["invent_seq"] = seq
        def_payload = {"id": did, "name": name, "category": "homemade", "unit": "份",
                       "pack_size": 1.0, "serving_size": 1.0, "shelf_life_hours": 12.0,
                       "preference": "neutral", "satiety_per_serving": 0.3,
                       "flavor_profile": {}, "flavor_notes": [], "nutrition": {},
                       "note": ("麦麦即兴原创菜；食材：" + "、".join(names))[:200]}
        for key in ("preference", "flavor_profile", "flavor_notes", "nutrition",
                    "glycemic_index", "satiety_hours", "satiety_per_serving",
                    "shelf_life_hours", "package_text", "tasting"):
            if key in data and data[key] is not None:
                def_payload[key] = data[key]
        self.food_define(def_payload, now)
        self.food_recipe_define({
            "id": rid, "name": name, "inputs": job.get("ingredients", []),
            "output_food_id": did,
            "minutes": int(job.get("base_minutes", job.get("minutes", 20)) or 20),
            "steps": job.get("steps") or [], "tool_types": job.get("tool_types") or [],
            "note": "麦麦即兴发明的原创新菜；下次可以直接 cook。"})
        self.data["recipes"][rid]["improvised"] = True
        self.data["recipes"][rid]["tasting"] = copy.deepcopy(
            self.data["food_defs"][did].get("tasting") or {})
        self.data["food_defs"][did]["improvised"] = True
        if job.get("based_on"):
            base_id = job["based_on"]
            base_row = self.data.get("recipes", {}).get(base_id, {})
            version = int(base_row.get("version", 1) or 1) + 1
            for target in (self.data["recipes"][rid], self.data["food_defs"][did]):
                target["based_on"] = base_id
                target["based_on_name"] = job.get("based_on_name", "")
                target["version"] = version
            self.data["recipes"][rid]["base_tasting"] = copy.deepcopy(
                job.get("based_on_tasting") or {})
        self.data.setdefault("cook_jobs", {})[rid] = {
            "recipe_id": rid, "started_at": job.get("started_at", now),
            "ready_at": now, "minutes": int(job.get("minutes", 20) or 20),
            "tool_quality": float(job.get("tool_quality", 1.0) or 1.0)}
        self.data.pop("improv_job", None)
        done = self.food_cook_step(rid, now, ambient_temp_c, ambient_humidity)
        done["recipe_id"] = rid
        done["invented"] = True
        done["ingredient_names"] = names
        return done

    def _active_cooking(self) -> tuple[str, str, dict[str, Any] | None]:
        job = self.data.get("improv_job")
        if isinstance(job, dict):
            return "improvise", "", job
        for rid, row in self.data.get("cook_jobs", {}).items():
            if isinstance(row, dict):
                return "recipe", str(rid), row
        return "", "", None

    def _cooking_inputs(self, kind: str, rid: str, job: dict[str, Any]) -> list[dict[str, Any]]:
        if kind == "improvise":
            return copy.deepcopy(job.get("ingredients", []))
        recipe = self.data.get("recipes", {}).get(rid, {})
        return copy.deepcopy(recipe.get("inputs", [])) + copy.deepcopy(job.get("extra_inputs", []))

    def _cooking_name(self, kind: str, rid: str, job: dict[str, Any]) -> str:
        if kind == "improvise":
            return str(job.get("name") or "即兴创作")
        return str(self.data.get("recipes", {}).get(rid, {}).get("name") or rid)

    def _cooking_taste_snapshot(self, kind: str, rid: str,
                                job: dict[str, Any], now: float) -> dict[str, Any]:
        started = float(job.get("started_at", now) or now)
        ready = float(job.get("ready_at", now) or now)
        progress = round(max(0.0, min(1.0, (now - started) / max(1.0, ready - started))), 2)
        inputs = self._cooking_inputs(kind, rid, job)
        defs = self.data.get("food_defs", {})
        names = "、".join(str(defs.get(x["food_id"], {}).get("name", x["food_id"]))
                          for x in inputs) or "锅里的食材"
        if progress < 0.2:
            heat = "刚下锅，火候还浅，锅边刚热起来"
            smell = f"还带一点生，{names}的气味刚被热锅逼出来"
            taste = "尝起来还偏生、偏淡，只有食材原来的味道"
            texture = "还偏硬、偏脆"
        elif progress < 0.5:
            heat = "火候正走着，香味开始冒头"
            smell = f"{names}的香混在一起，已经闻出锅气了"
            taste = "开始有底味了，咸淡可能还没吃进去，可以少量补"
            texture = "开始变软，还没完全入味"
        elif progress < 0.8:
            heat = "过半了，正到调味的关键时候"
            smell = "香味更厚了，隐约有一点收汁的焦香"
            taste = "味道基本定型，先尝尝咸辣够不够"
            texture = "口感快好了，留意别煮过头"
        elif progress < 1.0:
            heat = "快成菜了，火候收尾，别过"
            smell = "香气都拢住了，再烧可能糊"
            taste = "味道已经满了，补料容易过量"
            texture = "口感到位了，该起锅"
        else:
            heat = "到点了，该关火了"
            smell = "香气正足"
            taste = "味道已定"
            texture = "可以出锅"
        steps = copy.deepcopy(job.get("steps") or [])
        out = {"progress": progress, "heat": heat, "smell": smell, "taste": taste,
               "texture": texture, "temperature_text": "热气腾腾，还烫嘴",
               "steps": steps, "techniques": [x.get("technique") for x in steps if x.get("technique")],
               "tool_types": copy.deepcopy(job.get("tool_types") or []),
               "tools": copy.deepcopy(job.get("tools") or []),
               "ingredient_names": self._improvise_ingredient_names(inputs)}
        expected = (job.get("analysis") or {}).get("tasting")
        if expected:
            out["expected_tasting"] = copy.deepcopy(expected)
        return out

    def cooking_taste(self, now: float) -> dict[str, Any]:
        kind, rid, job = self._active_cooking()
        if job is None:
            raise ValueError("现在没在做什么菜，没得尝。")
        if kind != "improvise":
            raise ValueError("尝味只在即兴创作时开放；常规菜谱不反复尝，省 token。")
        ready_at = float(job.get("ready_at", 0) or 0)
        name = self._cooking_name(kind, rid, job)
        if now >= ready_at:
            return {"state": "ready", "kind": kind, "recipe_id": rid or None,
                    "name": name, "remaining_minutes": 0, "ingredients": [],
                    "ingredient_names": []}
        inputs = self._cooking_inputs(kind, rid, job)
        names = self._improvise_ingredient_names(inputs)
        prompt = ("你舀了一小口尝了尝——现在还是半成品。按锅里这些食材和火候，自己判断"
                  "咸淡、酸辣、口感怎么样；想补料/加调料就用 cook_add（ingredients 列表，"
                  "food_id+amount），改了料之前的预判会作废，需要重新分析。")
        return {"state": "tasted", "kind": kind, "recipe_id": rid or None,
                "name": name, "ingredients": inputs, "ingredient_names": names,
                "remaining_minutes": max(1, int((ready_at - now + 59) // 60)),
                "has_analysis": bool(job.get("analysis")), "taste_prompt": prompt,
                **self._cooking_taste_snapshot(kind, rid, job, now)}

    def cooking_add(self, payload: dict[str, Any], now: float,
                    ambient_temp_c: float | None = None,
                    ambient_humidity: float | None = None) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("bad_payload")
        kind, rid, job = self._active_cooking()
        if job is None:
            raise ValueError("现在没在做什么菜，不能加料。")
        if kind != "improvise":
            raise ValueError("烹饪中加料只在即兴创作时开放；常规菜谱按配方做，省 token。")
        if now >= float(job.get("ready_at", 0) or 0):
            raise ValueError("已经到点出锅了，不能再往锅里加。")
        raw = payload.get("ingredients")
        if raw is None and payload.get("food_id"):
            raw = [payload]
        if not isinstance(raw, list) or not 1 <= len(raw) <= 8:
            raise ValueError("bad_ingredients")
        inputs = []
        for req in raw:
            if not isinstance(req, dict):
                raise ValueError("bad_ingredient")
            fid = str(req.get("food_id") or req.get("def_id") or "").strip()
            if fid not in self.data.get("food_defs", {}):
                raise ValueError("unknown_ingredient")
            try:
                amount = float(1 if req.get("amount") is None else req.get("amount"))
            except (TypeError, ValueError):
                raise ValueError("bad_ingredient_amount")
            if not 0 < amount <= 100000:
                raise ValueError("bad_ingredient_amount")
            inputs.append({"food_id": fid, "amount": round(amount, 4)})
        self.food_advance(now, ambient_temp_c, ambient_humidity)
        consumed = self._consume_recipe_inputs({"inputs": inputs}, now)
        reset = False
        if kind == "improvise":
            job.setdefault("ingredients", []).extend(inputs)
            if job.get("analysis"):
                job.pop("analysis", None)
                reset = True
        else:
            job.setdefault("extra_inputs", []).extend(inputs)
        all_inputs = self._cooking_inputs(kind, rid, job)
        out = {"state": "added", "kind": kind, "recipe_id": rid or None,
               "name": self._cooking_name(kind, rid, job), "added": inputs,
               "added_names": self._improvise_ingredient_names(inputs),
               "received": consumed, "ingredients": all_inputs,
               "ingredient_names": self._improvise_ingredient_names(all_inputs),
               "remaining_minutes": max(1, int((float(job["ready_at"]) - now + 59) // 60)),
               "analysis_reset": reset}
        out.update(self._cooking_taste_snapshot(kind, rid, job, now))
        return out
