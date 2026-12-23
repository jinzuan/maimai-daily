"""通用食物：模型定义食物/配方，包装剩余、过期、开封变质、味道/偏好/包装反馈。"""
from __future__ import annotations

import copy
import math
from datetime import datetime
from typing import Any
from maimai_daily.timeutil import local_dt

from maimai_daily.world_utils import ID_RE, _text
from maimai_daily.nutrition import clean_nutrition, nutrition_report
from maimai_daily.world_equipment import clean_tool_types

MAX_FOOD_DEFS = 100
MAX_FOOD_ITEMS = 200
MAX_RECIPES = 60
FOOD_FLAVORS = ("sweet", "salty", "sour", "spicy", "bitter", "umami")
PREFERENCES = ("like", "neutral", "dislike")
DESICCANT_SLOW = 0.55

DEFAULT_SPOIL_SIGNS = [
    {"at": 0.35, "sense": "smell", "text": "凑近闻，香气比刚做好时淡了些"},
    {"at": 0.60, "sense": "smell", "text": "有股酸馊或哈喇味，不太对劲"},
    {"at": 0.85, "sense": "touch", "text": "摸着有点发黏、发软"},
    {"at": 1.00, "sense": "sight", "text": "表面起了细小的灰绿霉点，像一层绒毛"},
]
SENSE_LABEL = {"sight": "看起来", "smell": "闻起来", "touch": "摸着", "taste": "尝起来"}


def _num(value: Any, code: str, low: float, high: float) -> float:
    if type(value) not in (int, float) or not math.isfinite(float(value)):
        raise ValueError(code)
    if not low <= float(value) <= high:
        raise ValueError(code)
    return float(value)


def _flavor_profile(value: Any) -> dict[str, float]:
    if value is None:
        return {}
    if not isinstance(value, dict) or len(value) > 12:
        raise ValueError("bad_flavor_profile")
    out: dict[str, float] = {}
    for key, raw in value.items():
        if key not in FOOD_FLAVORS:
            raise ValueError("unknown_flavor")
        out[key] = _num(raw, "bad_flavor", 0.0, 1.0)
    return out


def _temp_factor(ambient: float | None) -> float:
    temp = 20.0 if ambient is None else float(ambient)
    return max(0.25, min(3.0, 1.0 + (temp - 20.0) / 20.0))


def _env_factor(ambient: float | None, humidity: float | None = None) -> float:
    hum = 50.0 if humidity is None else max(0.0, min(100.0, float(humidity)))
    return _temp_factor(ambient) * max(0.5, min(1.5, 0.5 + hum / 100.0))


def _signs(raw: Any) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > 20:
        raise ValueError("bad_spoil_signs")
    out = []
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("bad_spoil_sign")
        text = _text(item.get("text"), 80)
        if not text:
            raise ValueError("empty_spoil_sign")
        out.append({"at": _num(item.get("at", 0.25), "bad_sign_at", 0.0, 1.0),
                    "sense": _text(item.get("sense"), 16) or "sight", "text": text})
    return out


def clean_tasting(raw: Any) -> dict[str, Any]:
    """可复用菜谱档案：刚出锅气味/味道/温度，以及随时间变化的阶段。"""
    if raw is None:
        return {}
    if not isinstance(raw, dict) or len(raw) > 6:
        raise ValueError("bad_tasting")
    out: dict[str, Any] = {}
    for key in ("smell", "taste", "summary"):
        text = _text(raw.get(key), 160)
        if text:
            out[key] = text
    if raw.get("temperature_c") is not None:
        out["temperature_c"] = _num(raw["temperature_c"], "bad_tasting_temperature", 0.0, 120.0)
    evo = raw.get("evolution")
    if evo is not None:
        if not isinstance(evo, list) or len(evo) > 8:
            raise ValueError("bad_tasting_evolution")
        rows = []
        for item in evo:
            if not isinstance(item, dict):
                raise ValueError("bad_tasting_evolution")
            row: dict[str, Any] = {}
            if item.get("after_minutes") is not None:
                row["after_minutes"] = _num(item["after_minutes"], "bad_tasting_after", 0.0, 2880.0)
            for key in ("smell", "taste"):
                text = _text(item.get(key), 160)
                if text:
                    row[key] = text
            if item.get("temperature_c") is not None:
                row["temperature_c"] = _num(item["temperature_c"], "bad_tasting_temperature",
                                            0.0, 120.0)
            if row:
                rows.append(row)
        rows.sort(key=lambda x: float(x.get("after_minutes", 0)))
        out["evolution"] = rows
    return out


def clean_cooking_steps(raw: Any) -> list[dict[str, Any]]:
    """多步烹饪工艺：每步可指定 technique、food_ids（这部分食材）、minutes、note。"""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > 8:
        raise ValueError("bad_cooking_steps")
    out = []
    for item in raw:
        if isinstance(item, str):
            item = {"technique": item}
        if not isinstance(item, dict) or len(item) > 6:
            raise ValueError("bad_cooking_step")
        technique = _text(item.get("technique"), 16)
        if not technique:
            raise ValueError("bad_cooking_step")
        row: dict[str, Any] = {"technique": technique}
        ids = item.get("food_ids")
        if ids is None and item.get("food_id"):
            ids = [item["food_id"]]
        if ids is not None:
            if isinstance(ids, str):
                ids = [ids]
            if not isinstance(ids, list) or len(ids) > 8:
                raise ValueError("bad_cooking_step_food")
            cleaned = [_text(x, 32) for x in ids if _text(x, 32)]
            if not cleaned or len(cleaned) != len(ids):
                raise ValueError("bad_cooking_step_food")
            row["food_ids"] = cleaned
        if item.get("minutes") is not None:
            row["minutes"] = _num(item["minutes"], "bad_cooking_step_minutes", 0.1, 240.0)
        note = _text(item.get("note"), 80)
        if note:
            row["note"] = note
        tool = _text(item.get("tool") or item.get("tool_type"), 32)
        if tool:
            row["tool"] = tool
        out.append(row)
    return out


def _effective_signs(record: dict[str, Any], definition: dict[str, Any]) -> list[dict[str, Any]]:
    signs = copy.deepcopy(record.get("signs") or definition.get("spoil_signs") or [])
    if not signs:
        signs = copy.deepcopy(DEFAULT_SPOIL_SIGNS)
    if not any(float(x.get("at", 0.0)) >= 0.95 for x in signs if isinstance(x, dict)):
        signs.append({"at": 1.0, "sense": "sight",
                      "text": "表面起了细小的灰绿霉点，像一层绒毛"})
    return signs


def food_sensory_text(view: dict[str, Any]) -> str:
    groups: dict[str, list[str]] = {}
    for sign in view.get("visible_signs") or []:
        sense = str(sign.get("sense") or "sight")
        text = str(sign.get("text") or "").strip()
        if text:
            groups.setdefault(sense, []).append(text)
    if not groups:
        return "看起来、闻起来、摸着都没有明显异样"
    order = ("sight", "smell", "touch", "taste")
    return "；".join(f"{SENSE_LABEL.get(k, k)}：{'，'.join(groups[k][:3])}"
                     for k in order if k in groups)


def sanitize_food_for_tool(value: Any) -> Any:
    """麦麦不读腐败度：去掉 spoil_level/spoiled/edible 与感官阈值 at，只留可感线索。"""
    if isinstance(value, dict):
        out = {k: sanitize_food_for_tool(v) for k, v in value.items()
               if k not in ("spoil_level", "spoiled", "edible")}
        if "sense" in out and "text" in out:
            out.pop("at", None)
        return out
    if isinstance(value, list):
        return [sanitize_food_for_tool(x) for x in value]
    return value


def food_badness(view: dict[str, Any]) -> bool:
    return bool(view.get("spoiled") or float(view.get("spoil_level", 0.0)) >= 0.25
                or view.get("visible_signs"))


def food_illness_risk(view: dict[str, Any], amount_ratio: float = 1.0) -> float:
    if not food_badness(view):
        return 0.0
    level = float(view.get("spoil_level", 0.0))
    risk = 0.05 + max(0.0, level - 0.25) * 0.10
    if view.get("spoiled"):
        risk += 0.45 + min(0.25, max(0.0, level - 1.0) * 0.25)
    ratio = max(0.1, min(1.5, float(amount_ratio)))
    return round(min(0.95, risk * ratio), 2)


class WorldFoodMixin:
    def food_define(self, payload: dict[str, Any], now: float) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("bad_payload")
        defs = self.data.setdefault("food_defs", {})
        did = _text(payload.get("id"), 32)
        if not ID_RE.match(did) or (did not in defs and len(defs) >= MAX_FOOD_DEFS):
            raise ValueError("bad_food_def_id")
        name = _text(payload.get("name"), 40)
        if not name:
            raise ValueError("empty_food_name")
        pack = _num(payload.get("pack_size", 1.0), "bad_pack_size", 0.001, 100000.0)
        serving = _num(payload.get("serving_size", pack), "bad_serving_size", 0.001, 100000.0)
        if serving > pack:
            raise ValueError("serving_exceeds_pack")
        shelf = _num(payload.get("shelf_life_hours", 168.0), "bad_shelf_life", 0.1, 87600.0)
        opened = _num(payload.get("opened_shelf_life_hours", min(24.0, shelf)),
                      "bad_opened_shelf_life", 0.05, 87600.0)
        resealable = bool(payload.get("resealable", False))
        resealed_hours = _num(payload.get("resealed_shelf_life_hours",
                                          min(shelf, 72.0, max(opened, opened * 2.0))),
                              "bad_resealed_shelf_life", 0.05, 87600.0)
        if resealed_hours > shelf:
            raise ValueError("reseal_life_exceeds_original")
        pref = _text(payload.get("preference"), 16) or "neutral"
        if pref not in PREFERENCES:
            raise ValueError("bad_preference")
        flavor_notes = payload.get("flavor_notes") or []
        if not isinstance(flavor_notes, list) or len(flavor_notes) > 10:
            raise ValueError("bad_flavor_notes")
        gi_raw = payload.get("glycemic_index")
        glycemic_index = None if gi_raw is None else _num(gi_raw, "bad_glycemic_index", 0.0, 100.0)
        hours_raw = payload.get("satiety_hours")
        satiety_hours = None if hours_raw is None else _num(hours_raw, "bad_satiety_hours", 0.5, 72.0)
        entry = {"id": did, "name": name, "category": _text(payload.get("category"), 20) or "food",
                 "unit": _text(payload.get("unit"), 10) or "份", "pack_size": pack,
                 "serving_size": serving, "shelf_life_hours": shelf,
                 "opened_shelf_life_hours": opened,
                 "resealable": resealable, "resealed_shelf_life_hours": resealed_hours,
                 "satiety_per_serving": _num(payload.get("satiety_per_serving", 0.25),
                                              "bad_satiety_per_serving", 0.0, 1.0),
                 "price": _num(payload.get("price", 0.0), "bad_price", 0.0, 100000.0),
                 "preference": pref, "flavor_profile": _flavor_profile(payload.get("flavor_profile")),
                 "flavor_notes": [_text(x, 24) for x in flavor_notes if _text(x, 24)],
                 "spoil_signs": _signs(payload.get("spoil_signs") or []),
                 "nutrition": clean_nutrition(payload.get("nutrition") or {}),
                 "glycemic_index": glycemic_index, "satiety_hours": satiety_hours,
                 "self_heating": bool(payload.get("self_heating", False)),
                 "package_text": _text(payload.get("package_text"), 200),
                 "note": _text(payload.get("note"), 200),
                 "tasting": clean_tasting(payload.get("tasting"))}
        defs[did] = entry
        return copy.deepcopy(entry)

    def food_recipe_define(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("bad_payload")
        rid = _text(payload.get("id"), 32)
        if not ID_RE.match(rid) or (rid not in self.data.setdefault("recipes", {})
                                    and len(self.data["recipes"]) >= MAX_RECIPES):
            raise ValueError("bad_recipe_id")
        defs = self.data.get("food_defs", {})
        out_def = _text(payload.get("output_food_id"), 32)
        if out_def not in defs:
            raise ValueError("unknown_output_food")
        inputs = payload.get("inputs") or []
        if not isinstance(inputs, list) or not inputs or len(inputs) > 8:
            raise ValueError("bad_recipe_inputs")
        clean = []
        for req in inputs:
            if not isinstance(req, dict):
                raise ValueError("bad_recipe_input")
            fid = _text(req.get("food_id"), 32)
            if fid not in defs:
                raise ValueError("unknown_input_food")
            amount = _num(req.get("amount"), "bad_input_amount", 0.0001, 100000.0)
            clean.append({"food_id": fid, "amount": amount})
        minutes = int(_num(payload.get("minutes", 20), "bad_recipe_minutes", 1, 240))
        steps = clean_cooking_steps(payload.get("steps") or payload.get("techniques"))
        tool_types = clean_tool_types(payload.get("tool_types") or payload.get("required_tools")
                                      or payload.get("tools"))
        for step in steps:
            if step.get("tool") and step["tool"] not in tool_types:
                tool_types.append(step["tool"])
        recipe = {"id": rid, "name": _text(payload.get("name"), 40) or rid,
                  "inputs": clean, "output_food_id": out_def, "steps": steps,
                  "tool_types": tool_types,
                  "note": _text(payload.get("note"), 200), "minutes": minutes,
                  "domain": _text(payload.get("domain") or payload.get("recipe_domain"), 20) or "meal",
                  "effect_note": _text(payload.get("effect_note"), 200)}
        self.data.setdefault("recipes", {})[rid] = recipe
        return copy.deepcopy(recipe)

    def _next_food_id(self) -> str:
        self.data["food_seq"] = int(self.data.get("food_seq", 0)) + 1
        return f"food_{self.data['food_seq']}"

    def _new_food(self, def_id: str, now: float, amount: float | None = None) -> dict[str, Any]:
        definition = self.data["food_defs"][def_id]
        if len(self.data.setdefault("foods", {})) >= MAX_FOOD_ITEMS:
            raise ValueError("too_many_foods")
        remaining = float(definition["pack_size"]) if amount is None else float(amount)
        fid = self._next_food_id()
        record = {"id": fid, "def_id": def_id, "name": definition["name"],
                  "location_id": self.data.get("current_location", {}).get("location_id") or "",
                  "remaining": round(remaining, 4), "opened": False, "opened_at": None,
                  "resealed": False, "resealed_at": None, "reseal_count": 0,
                  "desiccant": False, "desiccant_at": None,
                  "signs": copy.deepcopy(definition.get("spoil_signs", [])),
                  "created_at": now,
                  "expires_at": now + float(definition["shelf_life_hours"]) * 3600.0,
                  "spoil_level": 0.0, "last_spoil_at": now}
        self.data.setdefault("foods", {})[fid] = record
        return record

    @staticmethod
    def _mark_opened(record: dict[str, Any], now: float) -> None:
        if not record.get("opened"):
            record["opened"] = True
            record["opened_at"] = now
        if record.get("resealed"):
            record["resealed"] = False
        record["last_spoil_at"] = now

    def food_advance(self, now: float, ambient_temp_c: float | None = None,
                     ambient_humidity: float | None = None) -> None:
        defs = self.data.get("food_defs", {})
        for record in self.data.get("foods", {}).values():
            if float(record.get("remaining", 0)) <= 0:
                record["last_spoil_at"] = now
                continue
            elapsed_h = max(0.0, (now - float(record.get("last_spoil_at", now))) / 3600.0)
            definition = defs.get(record.get("def_id"), {})
            loc = record.get("location_id") or ""
            temp, hum = ambient_temp_c, ambient_humidity
            if loc in self.data.get("scenes", {}):
                dt = local_dt(now)
                weather = self.data.get("weather") or {}
                fresh = now - float(weather.get("fetched_at", 0)) < 3600
                wt = weather.get("temp_c") if fresh and weather.get("temp_c") is not None else None
                wh = weather.get("humidity") if fresh and weather.get("humidity") is not None else None
                temp = self.ambient_temp(loc, dt.month, dt.hour, wt)
                hum = self.effective_humidity(loc, wh)
            factor = _env_factor(temp, hum)
            sid = record.get("storage_id")
            if sid:
                obj = (((self.data.get("scenes") or {}).get(loc) or {}).get("objects") or {}).get(sid)
                attrs = (obj or {}).get("attrs") or {}
                if isinstance(obj, dict) and attrs.get("cold_storage"):
                    mult = max(1.0, min(20.0, float(attrs.get("preserve_multiplier", 1.0) or 1.0)))
                    if mult > 1.0:
                        factor = factor / mult
                else:
                    record.pop("storage_id", None)
                    record.pop("stored_at", None)
            if record.get("opened"):
                hours = (definition.get("resealed_shelf_life_hours")
                         if record.get("resealed") else definition.get("opened_shelf_life_hours"))
                hours = max(0.05, float(hours or 24.0))
                if record.get("desiccant"):
                    hours = hours / DESICCANT_SLOW
            else:
                # 包装上的 shelf_life_hours 只是标签；真实的密封腐败窗口更长，且照常受环境。
                hours = max(0.05, float(definition.get("shelf_life_hours") or 168.0) * 1.35)
            record["spoil_level"] = round(min(2.0, float(record.get("spoil_level", 0.0))
                                              + elapsed_h / hours * factor), 4)
            record["last_spoil_at"] = now

    def food_store(self, item_id: str, storage_id: str, now: float) -> dict[str, Any]:
        record = self.data.get("foods", {}).get(item_id)
        if not isinstance(record, dict):
            raise KeyError(item_id)
        loc = record.get("location_id") or ""
        obj = (((self.data.get("scenes") or {}).get(loc) or {}).get("objects") or {}).get(storage_id)
        attrs = (obj or {}).get("attrs") or {}
        if not isinstance(obj, dict) or not attrs.get("cold_storage"):
            raise ValueError("not_cold_storage")
        record["storage_id"] = storage_id
        record["stored_at"] = float(now)
        record["last_spoil_at"] = float(now)
        return self.food_view(record, now)

    def food_unstore(self, item_id: str, now: float) -> dict[str, Any]:
        record = self.data.get("foods", {}).get(item_id)
        if not isinstance(record, dict):
            raise KeyError(item_id)
        record.pop("storage_id", None)
        record.pop("stored_at", None)
        record["last_spoil_at"] = float(now)
        return self.food_view(record, now)

    def food_buy(self, def_id: str, qty: int, now: float) -> list[dict[str, Any]]:
        if def_id not in self.data.get("food_defs", {}):
            raise KeyError(def_id)
        qty = int(qty)
        if qty < 1 or qty > 10:
            raise ValueError("bad_qty")
        if len(self.data.setdefault("foods", {})) + qty > MAX_FOOD_ITEMS:
            raise ValueError("too_many_foods")
        return [self.food_view(self._new_food(def_id, now), now) for _ in range(qty)]

    def shop_food_checkout(self, entry, item_id, qty, total, svc, now):
        """world_shop 的食品结账：生成有限 foods、减货架 stock、扣钱、写同一 ledger。"""
        food_id = str(entry.get("food_id") or "").strip()
        if not food_id:
            return None
        if int(entry.get("stock") or 0) < qty:
            raise ValueError("insufficient_stock")
        if food_id not in (self.data.get("food_defs") or {}):
            raise KeyError(food_id)
        if len(self.data.setdefault("foods", {})) + qty > MAX_FOOD_ITEMS:
            raise ValueError("too_many_foods")
        foods = self.food_buy(food_id, qty, now)
        self.shop_take(item_id, qty)
        svc.engine.state.money = round(float(svc.engine.state.money) - total, 2)
        svc.save()
        self.add_ledger("food_bought", food_id, qty, total, now,
                        str(entry.get("name") or food_id))
        self.save()
        return {"success": True, "description": "ok",
                "content": f"买了{entry['name']}×{qty}，共 {total}，余额 "
                           f"{svc.engine.state.money}；已放进食物库存。",
                "foods": foods}

    def food_view(self, record: dict[str, Any], now: float) -> dict[str, Any]:
        definition = self.data.get("food_defs", {}).get(record.get("def_id"), {})
        expired = now > float(record.get("expires_at", 0))
        spoiled = float(record.get("spoil_level", 0.0)) >= 1.0
        left = round(float(record.get("remaining", 0.0)), 4)
        signs = _effective_signs(record, definition)
        visible_signs = [s for s in signs
                         if float(s.get("at", 0.0)) <= float(record.get("spoil_level", 0.0))]
        out = {"id": record["id"], "def_id": record.get("def_id"), "name": record.get("name"),
               "remaining": left, "unit": definition.get("unit", "份"),
               "opened": bool(record.get("opened")),
               "resealed": bool(record.get("resealed")),
               "desiccant": bool(record.get("desiccant", False)),
               "visible_signs": copy.deepcopy(visible_signs),
               "resealable": bool(definition.get("resealable", False)),
               "resealed_shelf_life_hours": definition.get("resealed_shelf_life_hours"),
               "expired": bool(expired), "spoiled": bool(spoiled),
               "edible": bool(not spoiled and left > 0),
               "expires_at": record.get("expires_at"), "opened_at": record.get("opened_at"),
               "storage_id": record.get("storage_id"), "stored_at": record.get("stored_at"),
               "spoil_level": record.get("spoil_level", 0.0),
               "self_heating": bool(definition.get("self_heating", False)),
               "package_text": definition.get("package_text", ""),
               "flavor_notes": definition.get("flavor_notes", []),
               "flavor_profile": definition.get("flavor_profile", {}),
               "nutrition": definition.get("nutrition", {}),
               "glycemic_index": definition.get("glycemic_index"),
               "satiety_hours": definition.get("satiety_hours"),
               "preference": definition.get("preference", "neutral"),
               "serving_size": definition.get("serving_size"),
               "satiety_per_serving": definition.get("satiety_per_serving", 0.25),
               "cook_quality": record.get("cook_quality"),
               "cook_recipe": record.get("cook_recipe")}
        tasting = definition.get("tasting") or {}
        if tasting:
            out["tasting"] = copy.deepcopy(tasting)
            age_min = max(0.0, (now - float(record.get("created_at", now))) / 60.0)
            evolution = sorted(tasting.get("evolution") or [],
                               key=lambda x: float(x.get("after_minutes", 0)))
            stage = None
            for row in evolution:
                if float(row.get("after_minutes", 0)) <= age_min:
                    stage = row
            if stage is None and evolution:
                stage = evolution[0]
            current = copy.deepcopy(stage) if stage else {}
            for key in ("smell", "taste", "temperature_c"):
                if key not in current and key in tasting:
                    current[key] = tasting[key]
            current["after_minutes"] = round(age_min, 1)
            out["tasting_now"] = current
        return copy.deepcopy(out)

    def food_list(self, now: float, ambient_temp_c: float | None = None,
                  ambient_humidity: float | None = None) -> list[dict[str, Any]]:
        self.food_advance(now, ambient_temp_c, ambient_humidity)
        return [self.food_view(x, now) for x in self.data.get("foods", {}).values()]

    def food_inspect(self, item_id: str, now: float,
                     ambient_temp_c: float | None = None,
                     ambient_humidity: float | None = None) -> dict[str, Any]:
        self.food_advance(now, ambient_temp_c, ambient_humidity)
        record = self.data.get("foods", {}).get(item_id)
        if record is None:
            raise KeyError(item_id)
        return self.food_view(record, now)

    def food_add_desiccant(self, item_id: str, now: float) -> dict[str, Any]:
        record = self.data.get("foods", {}).get(item_id)
        if record is None:
            raise KeyError(item_id)
        record["desiccant"] = True
        record["desiccant_at"] = now
        return self.food_view(record, now)

    def food_add_sign(self, item_id: str, sign: dict[str, Any], now: float) -> dict[str, Any]:
        record = self.data.get("foods", {}).get(item_id)
        if record is None:
            raise KeyError(item_id)
        clean = _signs([sign])[0]
        signs = record.setdefault("signs", [])
        if len(signs) >= 20:
            raise ValueError("too_many_spoil_signs")
        signs.append(clean)
        signs.sort(key=lambda s: float(s.get("at", 0.0)))
        return self.food_view(record, now)

    def food_taste(self, item_id: str, now: float,
                   ambient_temp_c: float | None = None,
                   ambient_humidity: float | None = None) -> dict[str, Any]:
        self.food_advance(now, ambient_temp_c, ambient_humidity)
        record = self.data.get("foods", {}).get(item_id)
        if record is None:
            raise KeyError(item_id)
        view = self.food_view(record, now)
        bad = food_badness(view)
        self.data["mouth"] = {"food_id": item_id, "name": record["name"],
                              "bad": bad, "at": now}
        return {"food": view, "bad_taste": bad}

    def food_spit(self) -> dict[str, Any]:
        mouth = self.data.pop("mouth", None) or {}
        return {"spat": bool(mouth), "bad_was": bool(mouth.get("bad"))}

    def food_rinse(self) -> dict[str, Any]:
        mouth = self.data.pop("mouth", None) or {}
        return {"rinsed": True, "bad_was": bool(mouth.get("bad"))}

    def food_open(self, item_id: str, now: float) -> dict[str, Any]:
        record = self.data.get("foods", {}).get(item_id)
        if record is None:
            raise KeyError(item_id)
        if not record.get("opened"):
            record["opened"] = True
            record["opened_at"] = now
            record["last_spoil_at"] = now
        elif record.get("resealed"):
            record["resealed"] = False
            record["last_spoil_at"] = now
        return self.food_view(record, now)

    def food_seal(self, item_id: str, now: float) -> dict[str, Any]:
        record = self.data.get("foods", {}).get(item_id)
        if record is None:
            raise KeyError(item_id)
        definition = self.data.get("food_defs", {}).get(record.get("def_id"), {})
        if not definition.get("resealable"):
            raise ValueError("package_not_resealable")
        if not record.get("opened"):
            raise ValueError("not_opened")
        record["resealed"] = True
        record["resealed_at"] = now
        record["last_spoil_at"] = now
        record["reseal_count"] = int(record.get("reseal_count", 0)) + 1
        return self.food_view(record, now)

    def food_take(self, item_id: str, amount: float, now: float,
                  ambient_temp_c: float | None = None,
                  ambient_humidity: float | None = None) -> dict[str, Any]:
        self.food_advance(now, ambient_temp_c, ambient_humidity)
        record = self.data["foods"].get(item_id) if item_id in self.data.get("foods", {}) else None
        if record is None:
            raise KeyError(item_id)
        amount = _num(amount, "bad_take_amount", 0.0001, 100000.0)
        if amount > float(record.get("remaining", 0)) + 1e-9:
            raise ValueError("not_enough_food")
        if len(self.data.get("foods", {})) >= MAX_FOOD_ITEMS and amount < float(record["remaining"]) - 1e-9:
            raise ValueError("too_many_foods")
        self._mark_opened(record, now)
        part = {"id": self._next_food_id(), "def_id": record["def_id"], "name": record["name"],
                "location_id": record.get("location_id", ""),
                "remaining": round(amount, 4), "opened": True, "opened_at": now,
                "resealed": False, "resealed_at": None, "reseal_count": 0,
                "desiccant": False, "desiccant_at": None,
                "signs": copy.deepcopy(record.get("signs", [])),
                "created_at": now, "expires_at": record.get("expires_at"),
                "spoil_level": record.get("spoil_level", 0.0), "last_spoil_at": now}
        record["remaining"] = round(float(record["remaining"]) - amount, 4)
        if record["remaining"] <= 1e-9:
            del self.data["foods"][item_id]
        self.data["foods"][part["id"]] = part
        return self.food_view(part, now)

    def food_cook(self, recipe_id: str, now: float,
                  ambient_temp_c: float | None = None,
                  ambient_humidity: float | None = None) -> dict[str, Any]:
        recipe = self.data.get("recipes", {}).get(recipe_id)
        if recipe is None:
            raise KeyError(recipe_id)
        self.food_advance(now, ambient_temp_c, ambient_humidity)
        foods = self.data.get("foods", {})
        if len(foods) >= MAX_FOOD_ITEMS:
            raise ValueError("too_many_foods")
        required: dict[str, float] = {}
        for req in recipe["inputs"]:
            required[req["food_id"]] = required.get(req["food_id"], 0.0) + float(req["amount"])
        for fid, amount in required.items():
            available = sum(float(x.get("remaining", 0)) for x in foods.values()
                            if x.get("def_id") == fid
                            and self.food_view(x, now)["edible"])
            if available + 1e-9 < amount:
                raise ValueError("missing_ingredient")
        consumed = []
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
        dish = self._new_food(recipe["output_food_id"], now)
        return {"food": self.food_view(dish, now), "consumed": consumed, "recipe": copy.deepcopy(recipe)}

    def food_eat(self, item_id: str, amount: float | None, now: float,
                 ambient_temp_c: float | None = None,
                 ambient_humidity: float | None = None) -> dict[str, Any]:
        self.food_advance(now, ambient_temp_c, ambient_humidity)
        record = self.data.get("foods", {}).get(item_id)
        if record is None:
            raise KeyError(item_id)
        view = self.food_view(record, now)
        definition = self.data.get("food_defs", {}).get(record.get("def_id"), {})
        serving = float(definition.get("serving_size", 1.0))
        amount = serving if amount is None else _num(amount, "bad_eat_amount", 0.0001, 100000.0)
        if amount > view["remaining"] + 1e-9:
            raise ValueError("not_enough_food")
        self._mark_opened(record, now)
        record["remaining"] = round(view["remaining"] - amount, 4)
        view["remaining"] = record["remaining"]
        view["edible"] = bool(record["remaining"] > 1e-9 and view["edible"])
        if record["remaining"] <= 1e-9:
            del self.data["foods"][item_id]
        ratio = amount / max(0.0001, serving)
        gain = min(1.0, float(definition.get("satiety_per_serving", 0.25)) * ratio)
        nutrition = {k: round(float(v) * ratio, 3)
                     for k, v in definition.get("nutrition", {}).items()}
        gi = definition.get("glycemic_index")
        glycemic_load = None if gi is None else round(
            float(nutrition.get("carb_g", 0.0)) * float(gi) / 100.0, 1)
        log = self.data.setdefault("food_intake", [])
        log.append({"at": now, "def_id": record.get("def_id"), "name": record.get("name"),
                    "amount": amount, "nutrition": nutrition,
                    "glycemic_load": glycemic_load,
                    "satiety_hours": definition.get("satiety_hours")})
        if len(log) > 500:
            del log[:len(log) - 500]
        bad = food_badness(view)
        return {"food": view, "amount": amount,
                "satiety_gain": round(gain, 3),
                "flavors": definition.get("flavor_profile", {}),
                "flavor_notes": definition.get("flavor_notes", []),
                "preference": definition.get("preference", "neutral"),
                "package_text": definition.get("package_text", ""),
                "nutrition": nutrition, "glycemic_index": gi,
                "glycemic_load": glycemic_load,
                "satiety_hours": definition.get("satiety_hours"),
                "bad": bad,
                "tasting": view.get("tasting"), "tasting_now": view.get("tasting_now"),
                "sickness_risk": food_illness_risk(view, ratio)}

    def food_discard(self, item_id: str) -> bool:
        return self.data.setdefault("foods", {}).pop(item_id, None) is not None

    def food_nutrition_summary(self, now: float, reserves: Any = None) -> dict[str, Any]:
        day = local_dt(now).strftime("%Y-%m-%d")
        totals: dict[str, float] = {}
        count = 0
        glycemic_load = 0.0
        for row in self.data.get("food_intake", []):
            if local_dt(float(row.get("at", 0.0))).strftime("%Y-%m-%d") != day:
                continue
            count += 1
            for key, value in (row.get("nutrition") or {}).items():
                totals[key] = round(totals.get(key, 0.0) + float(value), 3)
            glycemic_load += float(row.get("glycemic_load") or 0.0)
        return {"date": day, "totals": totals, "entry_count": count,
                "glycemic_load": round(glycemic_load, 1),
                **nutrition_report(totals, reserves)}
