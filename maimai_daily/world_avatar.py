"""生活圈 avatar/穿着/随身/身体温度 mixin（从 world.py 拆出，行为不变）。"""
from __future__ import annotations

import copy
import re
from typing import Any

from maimai_daily.world_const import ACCESSORY_SLOTS, MAX_LAYER, WORN_SLOTS


def _text(value: Any, limit: int) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


class WorldAvatarMixin:
    def _take_scene_item(self, scene_id: str, item_id: str) -> dict[str, Any]:
        scene = self.data["scenes"].get(scene_id)
        if scene is not None:
            for obj in scene.get("objects", {}).values():
                for item in obj.get("contents", []):
                    if item.get("id") == item_id:
                        item["qty"] = int(item.get("qty", 1)) - 1
                        obj["contents"] = [i for i in obj["contents"] if int(i.get("qty", 0)) > 0]
                        return copy.deepcopy(item)
        bucket = self.data["loose_items"].get(scene_id, [])
        for item in bucket:
            if item.get("id") == item_id:
                item["qty"] = int(item.get("qty", 1)) - 1
                self.data["loose_items"][scene_id] = [i for i in bucket if int(i.get("qty", 0)) > 0]
                return copy.deepcopy(item)
        raise KeyError(item_id)

    def avatar_comfort(self) -> float:
        av = self.data["avatar"]
        wet = sum(float(w.get("attrs", {}).get("wetness", 0.0)) for w in av["worn"]) / max(1, len(av["worn"]))
        rules = self.get_rules()["comfort"]
        val = (float(rules["base"]) + float(rules["hygiene_weight"]) * float(av.get("hygiene", 0.8))
               - float(rules["wet_weight"]) * wet)
        if av["worn"]:
            quality = sum(float(w.get("attrs", {}).get("cleanliness", 1.0))
                          * (0.5 + 0.5 * float(w.get("attrs", {}).get("durability", 1.0)))
                          for w in av["worn"]) / len(av["worn"])
            val -= float(rules["quality_weight"]) * (1.0 - quality)
        av["comfort"] = round(max(0.0, min(1.0, val)), 2)
        return av["comfort"]

    def wear_item(self, item_id: str, slot: str, layer: int) -> dict[str, Any]:
        sid = self.data["current_location"].get("location_id") or ""
        if sid not in self.data["scenes"]:
            raise LookupError("no_scene")
        if slot not in WORN_SLOTS:
            raise ValueError("bad_slot")
        if not 0 <= int(layer) <= MAX_LAYER:
            raise ValueError("bad_layer")
        av = self.data["avatar"]
        if any(w.get("slot") == slot and int(w.get("layer", 0)) == int(layer) for w in av["worn"]):
            raise ValueError("layer_conflict")
        if sum(1 for w in av["worn"] if w.get("slot") == slot) >= MAX_LAYER + 1:
            raise ValueError("too_many_layers")
        item = self._take_scene_item(sid, item_id)
        worn = {"id": item.get("id", item_id), "name": item.get("name", item_id),
                "type": item.get("type", "clothing"), "slot": slot, "layer": int(layer),
                "attrs": copy.deepcopy(item.get("attrs", {}))}
        av["worn"].append(worn)
        self.avatar_comfort()
        return worn

    def remove_item(self, slot: str, layer: int) -> dict[str, Any]:
        av = self.data["avatar"]
        for idx, worn in enumerate(av["worn"]):
            if worn.get("slot") == slot and int(worn.get("layer", 0)) == int(layer):
                sid = self.data["current_location"].get("location_id") or ""
                self._add_loose(sid, {"id": worn["id"], "name": worn["name"], "type": worn["type"],
                                  "qty": 1, "attrs": worn.get("attrs", {})})
                av["worn"].pop(idx)
                self.avatar_comfort()
                return worn
        raise KeyError(slot)

    def shower(self) -> dict[str, Any]:
        av = self.data["avatar"]
        for worn in av["worn"]:
            worn.setdefault("attrs", {})["wetness"] = 1.0
        av["hygiene"] = 1.0
        return {"hygiene": 1.0, "comfort": self.avatar_comfort(), "worn": len(av["worn"])}

    def apply_sweat(self, minutes: int, kind: str = "exercise",
                    now: float | None = None) -> dict[str, Any]:
        """运动出汗：卫生下降一点，贴身衣物变潮、变脏；不直接扣健康。"""
        av = self.data["avatar"]
        minutes = max(0, min(240, int(minutes)))
        if minutes <= 0:
            return {"hygiene": av.get("hygiene"), "wetness": 0.0, "minutes": 0}
        rate = 0.0008 if str(kind) == "exercise" else 0.0004
        loss = round(rate * minutes, 4)
        av["hygiene"] = round(max(0.0, float(av.get("hygiene", 0.8)) - loss), 6)
        wet_add = round(0.0018 * minutes, 3)
        for worn in av["worn"]:
            attrs = worn.setdefault("attrs", {})
            attrs["wetness"] = round(min(1.0, float(attrs.get("wetness", 0.0)) + wet_add), 3)
            attrs["cleanliness"] = round(max(
                0.0, float(attrs.get("cleanliness", 1.0)) - loss * 0.5), 3)
        if now is not None:
            av["last_sweat_at"] = float(now)
        return {"hygiene": av["hygiene"], "wetness": wet_add, "minutes": minutes,
                "comfort": self.avatar_comfort()}

    def wash_worn(self) -> dict[str, Any]:
        av = self.data["avatar"]
        if not av["worn"]:
            raise ValueError("nothing_worn")
        for worn in av["worn"]:
            worn.setdefault("attrs", {})["cleanliness"] = 1.0
        return {"count": len(av["worn"]), "comfort": self.avatar_comfort()}

    def avatar_status(self) -> dict[str, Any]:
        av = self.data["avatar"]
        return {"worn": copy.deepcopy(av["worn"]), "held": av.get("held", {}),
                "pockets": av.get("pockets", []), "bag": av.get("bag", ""),
                "accessories": copy.deepcopy(av.get("accessories", {})),
                "hygiene": av.get("hygiene"), "comfort": av.get("comfort"),
                "body_temp_c": av.get("body_temp_c")}

    def wear_accessory(self, item_id: str, slot: str) -> dict[str, Any]:
        if slot not in ACCESSORY_SLOTS:
            raise ValueError("bad_accessory_slot")
        av = self.data["avatar"]
        acc = av.setdefault("accessories", {})
        if acc.get(slot):
            raise ValueError("accessory_slot_occupied")
        sid = self.data["current_location"].get("location_id") or ""
        item = self._take_scene_item(sid, item_id)
        worn = {"id": item.get("id", item_id), "name": item.get("name", item_id),
                "type": item.get("type", "accessory"), "attrs": copy.deepcopy(item.get("attrs", {}))}
        acc[slot] = worn
        return {"slot": slot, **worn}

    def remove_accessory(self, slot: str) -> dict[str, Any]:
        av = self.data["avatar"]
        acc = av.setdefault("accessories", {})
        item = acc.pop(slot, None)
        if item is None:
            raise KeyError(slot)
        sid = self.data["current_location"].get("location_id") or ""
        self._add_loose(sid, {"id": item["id"], "name": item["name"], "type": item["type"],
                              "qty": 1, "attrs": item.get("attrs", {})})
        return item

    def hold_item(self, item_id: str, hand: str = "left") -> dict[str, Any]:
        if hand not in ("left", "right"):
            raise ValueError("bad_hand")
        av = self.data["avatar"]
        if av["held"].get(hand):
            raise ValueError("hand_occupied")
        sid = self.data["current_location"].get("location_id") or ""
        item = self._take_scene_item(sid, item_id)
        av["held"][hand] = item
        return item

    def release_item(self, hand: str = "left") -> dict[str, Any]:
        if hand not in ("left", "right"):
            raise ValueError("bad_hand")
        av = self.data["avatar"]
        item = av["held"].get(hand)
        if not item:
            raise ValueError("hand_empty")
        sid = self.data["current_location"].get("location_id") or ""
        self._add_loose(sid, item)
        av["held"][hand] = ""
        return item

    def pocket_capacity(self) -> int:
        av = self.data["avatar"]
        bonus = sum(int(w.get("attrs", {}).get("pocket_slots", 0) or 0) for w in av["worn"])
        return min(8, 2 + bonus)

    def put_in_pocket(self, item_id: str) -> dict[str, Any]:
        av = self.data["avatar"]
        if len(av["pockets"]) >= self.pocket_capacity():
            raise ValueError("pockets_full")
        item = None
        for hand in ("left", "right"):
            held_item = av["held"].get(hand)
            if isinstance(held_item, dict) and held_item.get("id") == item_id:
                item = av["held"].pop(hand)
                av["held"][hand] = ""
                break
        if item is None:
            sid = self.data["current_location"].get("location_id") or ""
            item = self._take_scene_item(sid, item_id)
        av["pockets"].append(item)
        return item

    def take_from_pocket(self, item_id: str, hand: str = "left") -> dict[str, Any]:
        if hand not in ("left", "right"):
            raise ValueError("bad_hand")
        av = self.data["avatar"]
        if av["held"].get(hand):
            raise ValueError("hand_occupied")
        for idx, item in enumerate(av["pockets"]):
            if item.get("id") == item_id:
                av["pockets"].pop(idx)
                av["held"][hand] = item
                return item
        raise KeyError(item_id)

    def _take_carried_item(self, item_id: str) -> dict[str, Any]:
        av = self.data["avatar"]
        for hand in ("left", "right"):
            held_item = av["held"].get(hand)
            if isinstance(held_item, dict) and held_item.get("id") == item_id:
                av["held"][hand] = ""
                return held_item
        for idx, item in enumerate(av["pockets"]):
            if item.get("id") == item_id:
                return av["pockets"].pop(idx)
        sid = self.data["current_location"].get("location_id") or ""
        return self._take_scene_item(sid, item_id)

    def equip_bag(self, item_id: str, mode: str = "back") -> dict[str, Any]:
        if mode not in ("back", "hand"):
            raise ValueError("bad_bag_mode")
        av = self.data["avatar"]
        if av.get("bag"):
            raise ValueError("bag_equipped")
        sid = self.data["current_location"].get("location_id") or ""
        item = self._take_scene_item(sid, item_id)
        attrs = item.get("attrs", {})
        is_bag = "bag" in str(item.get("type", "")).lower() or "包" in str(item.get("name", ""))
        if not is_bag and not attrs.get("is_bag"):
            self._add_loose(sid, {**item, "qty": 1})
            raise ValueError("not_a_bag")
        cap = int(attrs.get("capacity", attrs.get("bag_capacity", 4)))
        av["bag"] = {"id": item["id"], "name": item.get("name", item_id),
                     "type": item.get("type", "bag"), "mode": mode,
                     "capacity": max(1, min(20, cap)), "attrs": attrs, "contents": []}
        return av["bag"]

    def put_in_bag(self, item_id: str) -> dict[str, Any]:
        av = self.data["avatar"]
        bag = av.get("bag")
        if not bag:
            raise ValueError("no_bag")
        if len(bag["contents"]) >= bag["capacity"]:
            raise ValueError("bag_full")
        item = self._take_carried_item(item_id)
        bag["contents"].append(item)
        return item

    def take_from_bag(self, item_id: str, hand: str = "left") -> dict[str, Any]:
        if hand not in ("left", "right"):
            raise ValueError("bad_hand")
        av = self.data["avatar"]
        bag = av.get("bag")
        if not bag:
            raise ValueError("no_bag")
        if av["held"].get(hand):
            raise ValueError("hand_occupied")
        for idx, item in enumerate(bag["contents"]):
            if item.get("id") == item_id:
                bag["contents"].pop(idx)
                av["held"][hand] = item
                return item
        raise KeyError(item_id)

    def remove_bag(self) -> dict[str, Any]:
        av = self.data["avatar"]
        bag = av.get("bag")
        if not bag:
            raise ValueError("no_bag")
        if bag["contents"]:
            raise ValueError("bag_not_empty")
        entry = {"id": bag["id"], "name": bag["name"], "type": bag["type"],
                 "qty": 1, "attrs": bag.get("attrs", {})}
        self._add_loose(self.data["current_location"].get("location_id") or "", entry)
        av["bag"] = None
        return bag

    def save_outfit(self, name: str) -> dict[str, Any]:
        clean_name = _text(name, 24)
        if not clean_name:
            raise ValueError("empty_outfit_name")
        if clean_name not in self.data["outfits"] and len(self.data["outfits"]) >= 20:
            raise ValueError("too_many_outfits")
        worn = self.data["avatar"]["worn"]
        if not worn:
            raise ValueError("empty_outfit")
        self.data["outfits"][clean_name] = {
            "name": clean_name,
            "worn": [{"id": w["id"], "name": w["name"], "slot": w["slot"],
                      "layer": w["layer"]} for w in worn]}
        return self.data["outfits"][clean_name]

    def list_outfits(self) -> list[dict[str, Any]]:
        return [{"name": n, "items": len(v.get("worn", []))}
                for n, v in self.data["outfits"].items()]

    def delete_outfit(self, name: str) -> bool:
        if name not in self.data["outfits"]:
            raise KeyError(name)
        del self.data["outfits"][name]
        return True

    def wear_outfit(self, name: str) -> dict[str, Any]:
        outfit = self.data["outfits"].get(name)
        if outfit is None:
            raise KeyError(name)
        sid = self.data["current_location"].get("location_id") or ""
        scene = self.data["scenes"].get(sid)
        if scene is None:
            raise LookupError("no_scene")
        available = {w["id"] for w in self.data["avatar"]["worn"]}
        for obj in scene.get("objects", {}).values():
            available.update(str(i.get("id")) for i in obj.get("contents", []))
        available.update(str(i.get("id")) for i in self.data["loose_items"].get(sid, []))
        missing = [x["id"] for x in outfit["worn"] if x["id"] not in available]
        if missing:
            raise ValueError("outfit_missing:" + ",".join(missing))
        for w in list(self.data["avatar"]["worn"]):
            self.remove_item(w["slot"], int(w["layer"]))
        for x in outfit["worn"]:
            self.wear_item(x["id"], x["slot"], int(x["layer"]))
        return {"name": name, "worn": self.data["avatar"]["worn"]}

    def advance_avatar(self, now: float, month: int, hour: int) -> dict[str, Any]:
        """按规则+天气+exposure+时间懒结算：湿衣、沙尘、体温；不调模型。"""
        av = self.data["avatar"]
        rules = self.get_rules()
        tick = rules["tick"]
        hours = max(0.0, min((now - float(av.get("last_update", now))) / 3600.0,
                             float(tick["max_hours"])))
        if hours > 0:
            lid = self.data["current_location"].get("location_id") or ""
            exposure = self.data["scenes"].get(lid, {}).get("exposure", "indoor")
            factor = float(rules["exposure_factor"].get(exposure, 0.0))
            weather = self.data.get("weather") or {}
            text = str(weather.get("text", ""))
            kind = str(weather.get("kind") or "").strip().lower()
            if not kind:
                kind = ("rain" if "雨" in text else "snow" if "雪" in text
                        else "dust" if "沙尘" in text else "clear")
            effects = weather.get("effects") or {}
            if not isinstance(effects, dict):
                effects = {}
            effect_temp = 0.0
            wet = rules["wet"]
            if factor and kind in ("rain", "snow"):
                add = (float(wet["rain_rate"]) * factor * hours
                       * (float(wet["rain_factor"]) if kind == "rain" else float(wet["snow_factor"])))
                for worn in av["worn"]:
                    attrs = worn.setdefault("attrs", {})
                    attrs["wetness"] = round(min(1.0, float(attrs.get("wetness", 0.0)) + add), 3)
            if factor and kind == "dust":
                av["hygiene"] = round(max(0.0, float(av.get("hygiene", 0.8))
                                          - float(wet["dust_hygiene"]) * factor * hours), 6)
                for worn in av["worn"]:
                    attrs = worn.setdefault("attrs", {})
                    attrs["cleanliness"] = round(max(0.0,
                        float(attrs.get("cleanliness", 1.0))
                        - float(wet["dust_cleanliness"]) * factor * hours), 3)
            if factor and effects:
                wet_add = float(effects.get("wetness_per_hour", 0.0)) * factor * hours
                if wet_add:
                    for worn in av["worn"]:
                        attrs = worn.setdefault("attrs", {})
                        attrs["wetness"] = round(min(1.0, float(attrs.get("wetness", 0.0)) + wet_add), 3)
                if effects.get("hygiene_per_hour"):
                    hygiene = float(av.get("hygiene", 0.8)) + float(effects["hygiene_per_hour"]) * factor * hours
                    av["hygiene"] = round(max(0.0, min(1.0, hygiene)), 6)
                if effects.get("cleanliness_per_hour"):
                    for worn in av["worn"]:
                        attrs = worn.setdefault("attrs", {})
                        val = (float(attrs.get("cleanliness", 1.0))
                               + float(effects["cleanliness_per_hour"]) * factor * hours)
                        attrs["cleanliness"] = round(max(0.0, min(1.0, val)), 3)
                effect_temp = float(effects.get("body_temp_per_hour", 0.0)) * factor * hours
            humidity = self.effective_humidity(lid, weather.get("humidity"))
            ambient = self.ambient_temp(lid, month, hour, weather.get("temp_c"))
            dry = rules["dry"]
            hum_factor = max(float(dry["hum_min"]), min(float(dry["hum_max"]),
                float(dry["hum_base"]) - humidity / float(dry["hum_span"])))
            if exposure == "indoor":
                dry_rate = float(dry["indoor_rate"]) * max(0.3, min(1.5, hum_factor / 0.7))
            elif exposure in ("semi_open", "outdoor") and kind not in ("rain", "snow"):
                temp_factor = max(float(dry["temp_min"]), min(float(dry["temp_max"]),
                    0.6 + (ambient - float(dry["temp_offset"])) / float(dry["temp_span"])))
                dry_rate = (float(dry["outdoor_base"]) * temp_factor * hum_factor
                            * (float(dry["semi_open_factor"]) if exposure == "semi_open" else 1.0))
            else:
                dry_rate = 0.0
            if "dry_multiplier" in effects:
                dry_rate *= float(effects["dry_multiplier"])
            wear = rules["wear"]
            for worn in av["worn"]:
                attrs = worn.setdefault("attrs", {})
                attrs["wear_hours"] = round(float(attrs.get("wear_hours", 0.0)) + hours, 2)
                attrs["durability"] = round(max(0.0, float(attrs.get(
                    "durability", float(wear["initial_durability"])))
                    - float(wear["durability_per_hour"]) * hours), 4)
                attrs["cleanliness"] = round(max(0.0, float(attrs.get(
                    "cleanliness", float(wear["initial_cleanliness"])))
                    - float(wear["cleanliness_per_hour"]) * hours), 4)
                if dry_rate > 0 and float(attrs.get("wetness", 0.0)) > 0:
                    attrs["wetness"] = round(max(0.0, float(attrs["wetness"]) - dry_rate * hours), 3)
            bt = rules["body_temp"]
            temp_c = float(av.get("body_temp_c", float(bt["normal"])))
            scene = self.data["scenes"].get(lid) or {}
            env = scene.get("environment") or {}
            from maimai_daily.thermoregulation import (
                clothing_clo, estimate_air_speed, step_core_temperature,
            )
            air_speed = env.get("air_speed_mps")
            if air_speed is None:
                air_speed = estimate_air_speed(
                    exposure=exposure, env=env,
                    wind_kmh=float(weather.get("wind_kmh") or 0.0),
                    wind_channel_factor=float(scene.get("wind_channel_factor") or 1.0))
            thermal = step_core_temperature(
                temp_c, ambient_c=ambient, humidity=float(humidity or 50.0),
                air_speed_mps=float(air_speed),
                clothing_clo=clothing_clo(av.get("worn") or []), hours=hours)
            temp_c = thermal["core_temp_c"]
            temp_c += effect_temp
            av["body_temp_c"] = round(max(float(bt["min"]), min(float(bt["max"]), temp_c)), 2)
            av["hygiene"] = round(max(0.0, float(av.get("hygiene", 0.8))
                                      - float(tick["hygiene_decay_per_hour"]) * hours), 6)
            if self.data.get("health_effects"):
                self.health_apply({"ambient_temp_c": ambient, "humidity": humidity,
                                   "exposure": exposure, "weather_text": text}, hours, now)
            self.avatar_comfort()
        av["last_update"] = now
        return self.avatar_status()
