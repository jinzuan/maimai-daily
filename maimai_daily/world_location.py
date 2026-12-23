"""生活圈地点/坐标/温度/进入/pose 规则 mixin（从 world.py 拆出，行为不变）。"""
from __future__ import annotations

from datetime import datetime
import math
from typing import Any
from maimai_daily.timeutil import local_dt

from maimai_daily.world_const import (MAX_CAMPUS_SMALL_CHILDREN, MAX_CITY_SCENES,
    MAX_LARGE_SCENES, MAX_OBJECTS, MAX_PLANTS, MAX_ROOMS_PER_SMALL, MAX_SCENE_DEPTH,
    MAX_SCENES, MAX_SMALL_CHILDREN, SCENE_TIERS)
from maimai_daily.world_senses import normalize_senses
from maimai_daily.world_equipment import (object_volume_l, scene_capacity_l,
    scene_volume_summary, available_tools)
from maimai_daily.world_utils import (ID_RE, _normalize_object, _text,
    _validate_attrs, ambient, cleanliness_text, festival, people_count, plant_state,
    season, time_label)
from maimai_daily.world_services import normalize_service_effects

SCENE_EFFECT_LIMITS = {
    "satiety_per_hour": (-0.2, 0.2), "energy_per_hour": (-0.2, 0.2),
    "mood_per_hour": (-0.2, 0.2), "social_battery_per_hour": (-0.2, 0.2),
    "stress_per_hour": (-0.2, 0.2), "health_per_hour": (-0.1, 0.1),
}


def _display_attrs(obj: dict[str, Any]) -> dict[str, Any]:
    """食物类物品把旧 durability 字段呈现为 food_remaining（食物剩余），衣服不动。"""
    attrs = dict(obj.get("attrs") or {})
    if str(obj.get("type") or "").strip().lower() in ("food", "snack", "meal"):
        if "durability" in attrs:
            attrs.setdefault("food_remaining", attrs.pop("durability"))
    return attrs


def _floor_label(floor: int) -> str:
    if floor < 0:
        return "B%d层" % -floor
    if floor == 0:
        return "地面层"
    return "%d层" % floor


def _parse_floor_fields(payload: dict[str, Any], old: dict[str, Any] | None
                        ) -> tuple[int | None, str]:
    raw = payload.get("floor", (old or {}).get("floor"))
    floor: int | None = None
    if raw not in (None, ""):
        if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
            raise ValueError("bad_floor")
        try:
            if isinstance(raw, str) and not raw.strip().lstrip("-").isdigit():
                raise ValueError("bad_floor")
            val = float(raw)
            if not val.is_integer():
                raise ValueError("bad_floor")
            floor = int(val)
        except (TypeError, ValueError):
            raise ValueError("bad_floor")
        if not -5 <= floor <= 200:
            raise ValueError("bad_floor")
    label = _text(payload.get("floor_label"), 20) or (old or {}).get("floor_label", "")
    if floor is not None and not label:
        label = _floor_label(floor)
    return floor, label


class WorldLocationMixin:
    def clean(self, scene_id: str, now: float) -> float:
        if scene_id not in self.data["scenes"]:
            raise KeyError(scene_id)
        self.data["cleanliness"][scene_id] = 1.0
        self.data["clean_at"][scene_id] = now
        bucket = self.data["loose_items"].get(scene_id, [])
        self.data["loose_items"][scene_id] = [i for i in bucket if i.get("type") != "waste"]
        return 1.0

    def cleanliness_now(self, scene_id: str, now: float) -> float:
        base = float(self.data["cleanliness"].get(scene_id, 0.8))
        since = float(self.data["clean_at"].get(scene_id, now))
        elapsed_h = max(0.0, min(now - since, 7 * 86400.0)) / 3600.0
        return round(max(0.0, min(1.0, base - 0.012 * elapsed_h)), 2)

    def delete_scene(self, scene_id: str) -> bool:
        if scene_id not in self.data["scenes"]:
            raise KeyError(scene_id)
        if self.data["scenes"][scene_id].get("canon"):
            raise ValueError("scene_is_canon")
        if any(s.get("parent_id") == scene_id for s in self.data["scenes"].values()):
            raise ValueError("children_here")
        if any(p.get("location") == scene_id for p in self.data["plants"].values()):
            raise ValueError("plants_here")
        del self.data["scenes"][scene_id]
        self.data["cleanliness"].pop(scene_id, None)
        self.data["clean_at"].pop(scene_id, None)
        self.data.setdefault("loose_items", {}).pop(scene_id, None)
        loc = self.data["current_location"]
        if loc.get("location_id") == scene_id:
            loc["location_id"] = ""
            loc["object_id"] = ""
            loc["pose"] = ""
        return True

    def look(self, object_id: str, now: float) -> dict[str, Any]:
        scene_id = self.data["current_location"].get("location_id") or ""
        scene = self.data["scenes"].get(scene_id)
        if scene is None:
            raise LookupError("no_scene")
        self.grow_plants(now)
        plant = self.data["plants"].get(object_id)
        if plant is not None:
            if plant.get("location") != scene_id:
                raise LookupError(object_id)
            water = round(float(plant.get("water", 0.0)) * 100)
            stage = round(float(plant.get("stage", 0.0)) * 100)
            return {"name": plant["name"], "scene": scene["name"],
                    "detail": f"{plant['species']}，{plant_state(plant)}，水分 {water}%，生长 {stage}%。",
                    "cleanliness": self.cleanliness_now(scene_id, now)}
        obj = scene.get("objects", {}).get(object_id)
        if obj is None:
            raise LookupError(object_id)
        obj["use_count"] = int(obj.get("use_count", 0)) + 1
        obj["used_at"] = now
        from maimai_daily.world_condition import durability_text, object_durability
        dur = object_durability(obj)
        return {"name": obj["name"], "detail": obj.get("detail", ""), "scene": scene["name"],
                "type": obj.get("type", "object"), "attrs": _display_attrs(obj),
                "durability": dur, "durability_text": durability_text(dur),
                "capacity": obj.get("capacity", 0),
                "contents": [{**c, "attrs": _display_attrs(c)}
                             for c in obj.get("contents", [])],
                "cleanliness": self.cleanliness_now(scene_id, now)}

    def set_scene(self, payload: dict[str, Any], now: float, allow_new: bool = True) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("bad_payload")
        sid = _text(payload.get("id"), 32)
        if not ID_RE.match(sid):
            raise ValueError("bad_scene_id")
        existing_scene = self.data["scenes"].get(sid)
        if existing_scene and existing_scene.get("canon") and not payload.get("allow_canon"):
            raise ValueError("scene_is_canon")
        if sid not in self.data["scenes"] and not allow_new:
            raise ValueError("auto_expand_disabled")
        if sid not in self.data["scenes"] and len(self.data["scenes"]) >= MAX_SCENES:
            raise ValueError("too_many_scenes")
        parent_id = _text(payload.get("parent_id"), 32) or None
        kind = _text(payload.get("kind"), 24) or "room"
        tier = _text(payload.get("tier"), 12) or (existing_scene or {}).get("tier", "")
        if tier and tier not in SCENE_TIERS:
            raise ValueError("bad_tier")
        floor, floor_label = _parse_floor_fields(payload, existing_scene)
        if sid not in self.data["scenes"] and tier:
            self._check_scene_quota(tier, parent_id)
        exposure = _text(payload.get("exposure"), 16)
        if parent_id is not None and not exposure:
            exposure = self.data["scenes"].get(parent_id, {}).get("exposure", "indoor")
        exposure = exposure or "indoor"
        if exposure not in ("indoor", "outdoor", "semi_open"):
            raise ValueError("bad_exposure")
        if parent_id is not None:
            if parent_id == sid or parent_id not in self.data["scenes"]:
                raise ValueError("bad_parent")
            if self.location_depth(parent_id) + 1 > MAX_SCENE_DEPTH:
                raise ValueError("too_deep")
            cur = parent_id
            while cur:
                if cur == sid:
                    raise ValueError("cycle")
                cur = self.data["scenes"].get(cur, {}).get("parent_id")
        name = _text(payload.get("name"), 40)
        if not name:
            raise ValueError("empty_scene_name")
        raw_objects = payload.get("objects") or []
        if not isinstance(raw_objects, list) or len(raw_objects) > MAX_OBJECTS:
            raise ValueError("too_many_objects")
        objects: dict[str, dict[str, Any]] = {}
        for raw in raw_objects:
            if not isinstance(raw, dict):
                raise ValueError("bad_object")
            obj = _normalize_object(raw)
            oid = _text(raw.get("id"), 32)
            if oid in objects:
                raise ValueError("bad_object_id")
            old_obj = (existing_scene or {}).get("objects", {}).get(oid) or {}
            for marker in ("use_count", "used_at"):
                if marker in old_obj:
                    obj[marker] = old_obj[marker]
            if "senses" not in raw and old_obj.get("senses"):
                obj["senses"] = old_obj["senses"]
            objects[oid] = obj
        raw_services = payload.get("services") or []
        if not isinstance(raw_services, list) or len(raw_services) > 20:
            raise ValueError("too_many_services")
        services: dict[str, dict[str, Any]] = {}
        for raw in raw_services:
            if not isinstance(raw, dict):
                raise ValueError("bad_service")
            svc_id = _text(raw.get("id"), 32)
            if not ID_RE.match(svc_id) or svc_id in services:
                raise ValueError("bad_service_id")
            svc_name = _text(raw.get("name"), 40)
            if not svc_name:
                raise ValueError("empty_service_name")
            try:
                svc_price = float(raw.get("price", 0))
            except (TypeError, ValueError):
                raise ValueError("bad_service_price")
            if not 0 <= svc_price <= 100000:
                raise ValueError("bad_service_price")
            svc_effects = normalize_service_effects(raw.get("effects"))
            services[svc_id] = {"id": svc_id, "name": svc_name,
                                "price": round(svc_price, 2),
                                "note": _text(raw.get("note"), 100), "effects": svc_effects}
        raw_effects = payload.get("effects") or {}
        if not isinstance(raw_effects, dict):
            raise ValueError("bad_scene_effects")
        effects: dict[str, float] = {}
        for key, value in raw_effects.items():
            if key not in SCENE_EFFECT_LIMITS:
                raise ValueError("unknown_scene_effect")
            if type(value) not in (int, float) or not math.isfinite(float(value)):
                raise ValueError("bad_scene_effect_value")
            low, high = SCENE_EFFECT_LIMITS[key]
            if not low <= float(value) <= high:
                raise ValueError("scene_effect_out_of_bounds")
            effects[key] = float(value)
        canon = bool(payload.get("canon", (existing_scene or {}).get("canon", False)))
        if "senses" in payload:
            senses = normalize_senses(payload.get("senses"), 24)
        else:
            senses = normalize_senses((existing_scene or {}).get("senses") or [], 24)
        capacity_l = self._scene_capacity_l(payload, existing_scene)
        scene = {"name": name, "hint": _text(payload.get("hint"), 100),
                 "kind": kind, "parent_id": parent_id,
                 "tier": tier, "floor": floor, "floor_label": floor_label,
                 "exposure": exposure, "objects": objects,
                 "services": services, "effects": effects, "senses": senses, "canon": canon}
        used_l = self._attach_scene_capacity(scene, capacity_l, objects)
        if existing_scene:
            for marker in ("use_count", "used_at"):
                if marker in existing_scene:
                    scene[marker] = existing_scene[marker]
        self.data["scenes"][sid] = scene
        if sid not in self.data["cleanliness"]:
            self.data["cleanliness"][sid] = 0.8
            self.data["clean_at"][sid] = float(now)
        return {"id": sid, "name": name, "kind": kind, "parent_id": parent_id, "exposure": exposure,
                "tier": tier, "floor": floor, "floor_label": floor_label,
                "objects": list(objects), "services": list(services.values()),
                "effects": effects, "senses": senses, "canon": canon, "editable": True,
                "capacity_l": round(scene_capacity_l(scene), 1), "volume_used_l": used_l}

    @staticmethod
    def _scene_capacity_l(payload: dict[str, Any], existing_scene: dict[str, Any] | None):
        raw = payload.get("capacity_l", (existing_scene or {}).get("capacity_l"))
        if raw is None:
            return None
        if (type(raw) not in (int, float) or not math.isfinite(float(raw))
                or float(raw) < 0 or float(raw) > 1_000_000_000):
            raise ValueError("bad_scene_capacity")
        return float(raw)

    @staticmethod
    def _attach_scene_capacity(scene: dict[str, Any], capacity_l: float | None,
                               objects: dict[str, Any]) -> float:
        if capacity_l is not None:
            scene["capacity_l"] = capacity_l
        used_l = round(sum(object_volume_l(o) for o in objects.values()), 1)
        if used_l > scene_capacity_l(scene) + 1e-6:
            raise ValueError("scene_volume_exceeded")
        return used_l

    def _check_scene_quota(self, tier: str, parent_id: str | None) -> None:
        scenes = self.data["scenes"]
        if tier == "city":
            if sum(1 for s in scenes.values() if s.get("tier") == "city") >= MAX_CITY_SCENES:
                raise ValueError("too_many_cities")
            return
        if tier == "large":
            if sum(1 for s in scenes.values() if s.get("tier") == "large") >= MAX_LARGE_SCENES:
                raise ValueError("too_many_large_scenes")
            return
        if not parent_id or parent_id not in scenes:
            return
        if tier == "small":
            parent = scenes[parent_id]
            cap = (MAX_CAMPUS_SMALL_CHILDREN if parent.get("kind") == "campus"
                   else MAX_SMALL_CHILDREN)
            count = sum(1 for s in scenes.values()
                        if s.get("parent_id") == parent_id and s.get("tier") == "small")
            if count >= cap:
                raise ValueError("too_many_small_scenes")
        elif tier == "room":
            count = sum(1 for s in scenes.values()
                        if s.get("parent_id") == parent_id and s.get("tier") == "room")
            if count >= MAX_ROOMS_PER_SMALL:
                raise ValueError("too_many_rooms")

    def scene_effects(self, scene_id: str | None = None) -> dict[str, float]:
        sid = scene_id or self.data["current_location"].get("location_id") or ""
        return dict(self.data["scenes"].get(sid, {}).get("effects", {}))

    def location_depth(self, location_id: str) -> int:
        return len(self.location_path(location_id))

    def set_pose(self, object_id: str, pose: str, now: float) -> dict[str, Any]:
        """在当前位置里的物件上摆姿势（如床→躺着）；空 object/pose 清空。"""
        loc = self.data["current_location"]
        scene_id = loc.get("location_id") or ""
        scene = self.data["scenes"].get(scene_id)
        if scene is None:
            raise LookupError("no_scene")
        if not object_id.strip() and not pose.strip():
            loc["object_id"] = ""
            loc["pose"] = ""
            return {"location_id": scene_id, "object_id": "", "pose": "",
                    "path": self.location_path(scene_id)}
        plant = self.data["plants"].get(object_id)
        on_plant = plant is not None and plant.get("location") == scene_id
        if object_id not in scene.get("objects", {}) and not on_plant:
            raise LookupError(object_id)
        clean_pose = _text(pose, 20)
        if not clean_pose:
            raise ValueError("empty_pose")
        loc["object_id"] = object_id
        loc["pose"] = clean_pose
        return {"location_id": scene_id, "object_id": object_id, "pose": clean_pose,
                "path": self.location_path(scene_id), "at": now}

    def ambient_temp(self, scene_id: str, month: int, hour: int,
                     weather_temp: float | None = None) -> float:
        """环境温度：天气温度优先，否则季节+时段基线；按 exposure 区分室内外。"""
        env = (self.data["scenes"].get(scene_id) or {}).get("environment")
        if isinstance(env, dict) and env.get("temp_c") is not None:
            return round(float(env["temp_c"]), 1)
        rules = self.get_rules()["ambient"]
        if weather_temp is None:
            base = float(rules["month_base_temp"][(int(month) - 1) % 12])
            phase = (int(hour) - float(rules["diurnal_peak_hour"]) + 6.0) / 24.0 * 2 * math.pi
            outdoor = round(base + float(rules["diurnal_amplitude"]) * math.sin(phase), 1)
        else:
            outdoor = float(weather_temp)
        exposure = self.data["scenes"].get(scene_id, {}).get("exposure", "indoor")
        target = float(rules["indoor_target_c"])
        indoor = round(target + (outdoor - target) * float(rules["indoor_mix"]), 1)
        if exposure == "outdoor":
            return outdoor
        if exposure == "semi_open":
            return round(indoor + (outdoor - indoor) * float(rules["semi_open_mix"]), 1)
        return indoor

    def ambient_humidity(self, scene_id: str, humidity: float | None = None) -> float:
        """环境湿度：天气湿度→按 exposure 混入室内；没有天气数据用规则默认。"""
        env = (self.data["scenes"].get(scene_id) or {}).get("environment")
        if isinstance(env, dict) and env.get("humidity") is not None:
            return round(float(env["humidity"]), 1)
        rules = self.get_rules()["ambient"]
        outdoor = float(humidity) if humidity is not None else float(
            rules.get("outdoor_humidity_default", 55.0))
        outdoor = max(0.0, min(100.0, outdoor))
        exposure = self.data["scenes"].get(scene_id, {}).get("exposure", "indoor")
        target = float(rules.get("indoor_humidity_target", 50.0))
        mix = float(rules.get("indoor_humidity_mix", 0.2))
        indoor = round(target + (outdoor - target) * mix, 1)
        if exposure == "outdoor":
            return round(outdoor, 1)
        if exposure == "semi_open":
            semi = float(rules.get("semi_open_humidity_mix", 0.5))
            return round(indoor + (outdoor - indoor) * semi, 1)
        return indoor

    def has_dehumidifier(self, scene_id: str) -> bool:
        """场景物件/内容/散落物品 attrs.dehumidifier 为真即视为有除湿袋/除湿器。"""
        scene = self.data["scenes"].get(scene_id) or {}
        for obj in scene.get("objects", {}).values():
            if obj.get("attrs", {}).get("dehumidifier"):
                return True
            for item in obj.get("contents", []):
                if item.get("attrs", {}).get("dehumidifier"):
                    return True
        for item in self.data.get("loose_items", {}).get(scene_id, []):
            if item.get("attrs", {}).get("dehumidifier"):
                return True
        return False

    def effective_humidity(self, scene_id: str, humidity: float | None = None) -> float:
        """用于晾干/食物变质的湿度：ambient_humidity 后再受除湿袋/除湿器 −20 影响。"""
        value = self.ambient_humidity(scene_id, humidity)
        if self.has_dehumidifier(scene_id):
            value = max(0.0, value - 20.0)
        return value

    def delete_plant(self, plant_id: str) -> bool:
        if plant_id not in self.data["plants"]:
            raise KeyError(plant_id)
        del self.data["plants"][plant_id]
        return True

    def set_plant(self, payload: dict[str, Any], now: float, allow_new: bool = True) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("bad_payload")
        pid = _text(payload.get("id"), 32)
        if not ID_RE.match(pid):
            raise ValueError("bad_plant_id")
        if pid not in self.data["plants"] and not allow_new:
            raise ValueError("auto_expand_disabled")
        if pid not in self.data["plants"] and len(self.data["plants"]) >= MAX_PLANTS:
            raise ValueError("too_many_plants")
        scene = _text(payload.get("location"), 32)
        if scene not in self.data["scenes"]:
            raise ValueError("bad_location")
        self.grow_plants(now)
        old = self.data["plants"].get(pid, {})
        species = _text(payload.get("species"), 40) or "盆栽"
        try:
            grow_days = max(1.0, min(365.0, float(payload.get("grow_days", old.get("grow_days", 30)))))
            water_per_day = max(0.001, min(0.5, float(payload.get("water_per_day", old.get("water_per_day", 0.04)))))
            min_water = max(0.05, min(0.9, float(payload.get("min_water", old.get("min_water", 0.25)))))
            stage = max(0.0, min(1.0, float(payload.get("stage", old.get("stage", 0.0)))))
            water = max(0.0, min(1.0, float(payload.get("water", old.get("water", 0.7)))))
        except (TypeError, ValueError):
            raise ValueError("bad_plant_number")
        yield_food_id = _text(payload.get("yield_food_id", old.get("yield_food_id", "")), 32)
        if yield_food_id and yield_food_id not in self.data.get("food_defs", {}):
            raise ValueError("unknown_yield_food")
        try:
            yield_amount = max(0.01, min(1000.0, float(
                payload.get("yield_amount", old.get("yield_amount", 1.0)))))
        except (TypeError, ValueError):
            raise ValueError("bad_plant_number")
        plant = {"name": _text(payload.get("name"), 40) or species, "species": species,
                 "location": scene, "stage": stage, "water": water,
                 "grow_days": grow_days, "water_per_day": water_per_day, "min_water": min_water,
                 "yield_food_id": yield_food_id, "yield_amount": yield_amount,
                 "harvest_count": int(old.get("harvest_count", 0)),
                 "last_update": float(now)}
        self.data["plants"][pid] = plant
        return {"id": pid, **plant}

    def enter(self, scene_id: str, now: float, hour: int, month: int | None = None,
              day: int | None = None) -> dict[str, Any]:
        scene = self.data["scenes"].get(scene_id)
        if scene is None:
            raise KeyError(scene_id)
        scene["use_count"] = int(scene.get("use_count", 0)) + 1
        scene["used_at"] = now
        self.data["current_location"] = {"location_id": scene_id, "object_id": "", "pose": ""}
        self.data.pop("travel", None)
        dt = local_dt(now)
        month = int(month or dt.month)
        day = int(day or dt.day)
        self.grow_plants(now)
        self.advance_weather(now)
        self.advance_rentals(now)
        self.advance_avatar(now, month, hour)
        clean = self.cleanliness_now(scene_id, now)
        weather = self.data.get("weather") or {}
        weather_temp = None
        temp_source = "seasonal_model"
        if (weather.get("temp_c") is not None and now - float(weather.get("fetched_at", 0)) < 3600):
            weather_temp = float(weather["temp_c"])
            temp_source = "weather_api"
        objects = [{"id": oid, "name": o["name"], "hint": o["hint"],
                    "type": o.get("type", "object")}
                   for oid, o in scene.get("objects", {}).items()]
        loose = [{"id": item.get("id", "item"), "name": item.get("name", ""),
                  "hint": f"{item.get('qty', 1)} 个", "type": item.get("type", "item")}
                 for item in self.data.get("loose_items", {}).get(scene_id, [])]
        children = [{"id": kid, "name": kid_scene["name"]}
                    for kid, kid_scene in self.data["scenes"].items()
                    if kid_scene.get("parent_id") == scene_id]
        return {"scene": scene["name"], "hint": scene.get("hint", ""), "time": time_label(hour),
                "kind": scene.get("kind", "room"), "path": self.location_path(scene_id),
                "children": children,
                "people": people_count(scene_id, hour), "cleanliness": clean,
                "cleanliness_text": cleanliness_text(clean),
                "ambient": ambient(scene_id, hour), "season": season(month),
                "festival": festival(month, day),
                "exposure": scene.get("exposure", "indoor"),
                "ambient_temp_c": self.ambient_temp(scene_id, month, hour, weather_temp),
                "temp_source": temp_source,
                "objects": objects + self.plants_in(scene_id, now) + loose,
                "services": list(scene.get("services", {}).values()),
                "effects": scene.get("effects", {}), "canon": bool(scene.get("canon"))}

    def index(self) -> list[dict[str, Any]]:
        cur = self.data["current_location"].get("location_id") or ""
        counts: dict[str, int] = {}
        for s in self.data["scenes"].values():
            pid = s.get("parent_id")
            if pid:
                counts[pid] = counts.get(pid, 0) + 1
        return [{"id": sid, "name": s.get("name", sid), "hint": s.get("hint", ""),
                 "kind": s.get("kind", "room"), "parent_id": s.get("parent_id"),
                 "tier": s.get("tier", ""), "floor": s.get("floor"),
                 "floor_label": s.get("floor_label", ""), "children": counts.get(sid, 0),
                 "path": self.location_path(sid), "current": sid == cur}
                for sid, s in self.data["scenes"].items()]

    def scene_children(self, parent_id: str) -> list[dict[str, Any]]:
        """列一个地点的直接子地点（1城→5大区→小场景→房间 逐层浏览）。"""
        if parent_id not in self.data["scenes"]:
            raise KeyError(parent_id)
        return [row for row in self.index() if row.get("parent_id") == parent_id]

    def floor_index(self, scene_id: str = "") -> list[dict[str, Any]]:
        """按 floor 字段给有楼层的子树做索引；没标楼层的地点不出现。"""
        scenes = self.data["scenes"]
        if scene_id and scene_id not in scenes:
            raise KeyError(scene_id)

        def belongs(sid: str) -> bool:
            if not scene_id:
                return True
            cur, seen = sid, set()
            while cur and cur in scenes and cur not in seen:
                if cur == scene_id:
                    return True
                seen.add(cur)
                cur = scenes[cur].get("parent_id") or ""
            return False

        groups: dict[int, list[dict[str, Any]]] = {}
        labels: dict[int, str] = {}
        for sid, s in scenes.items():
            if s.get("floor") is None or not belongs(sid):
                continue
            floor = int(s["floor"])
            groups.setdefault(floor, []).append(
                {"id": sid, "name": s.get("name", sid), "kind": s.get("kind", "room"),
                 "tier": s.get("tier", ""), "path": self.location_path(sid)})
            labels.setdefault(floor, s.get("floor_label") or _floor_label(floor))
        return [{"floor": floor, "label": labels[floor], "locations": groups[floor]}
                for floor in sorted(groups)]

    def snapshot(self, now: float, month: int, hour: int,
                 state: Any = None, include_environment: bool = True) -> dict[str, Any]:
        """给后台/状态面板的只读快照：当前位置、pose、温度、清洁度。"""
        loc = self.data["current_location"]
        lid = loc.get("location_id") or ""
        scene = self.data["scenes"].get(lid)
        result: dict[str, Any] = {"location_id": lid, "path": self.location_path(lid) if lid else [],
                                  "name": scene.get("name", "") if scene else "",
                                  "object_id": loc.get("object_id") or "", "pose": loc.get("pose") or "",
                                  "exposure": scene.get("exposure", "indoor") if scene else "",
                                  "ambient_temp_c": None, "temp_source": "none"}
        if scene:
            weather = self.data.get("weather") or {}
            weather_temp = None
            source = "seasonal_model"
            if (weather.get("temp_c") is not None
                    and now - float(weather.get("fetched_at", 0)) < 3600):
                weather_temp = float(weather["temp_c"])
                source = "weather_api"
            result["ambient_temp_c"] = self.ambient_temp(lid, month, hour, weather_temp)
            result["temp_source"] = source
            from maimai_daily.world_environment import environment_feel_text, environment_summary
            environment = environment_summary(self, lid, now, month, hour)
            result["environment_feel"] = environment_feel_text(environment)
            if include_environment:
                result["environment"] = environment
                if environment.get("available"):
                    result["temp_source"] = "room_environment"
            else:
                result["ambient_temp_c"] = None
            result["cleanliness"] = self.cleanliness_now(lid, now)
            result["weather"] = weather if source == "weather_api" else None
            result["sensory"] = self.current_sensory(now, hour, state)
            from maimai_daily.thermoregulation import clothing_clo
            av = self.data.get("avatar") or {}
            result["thermoregulation"] = {
                "core_temp_c": av.get("body_temp_c"),
                "clothing_clo": clothing_clo(av.get("worn") or []),
            }
            result["volume"] = scene_volume_summary(self, lid)
            result["tools"] = available_tools(self, lid)
            from maimai_daily.world_condition import dirty_ware_summary
            result["dirty_ware"] = dirty_ware_summary(self, now)
        return result

    def location_path(self, location_id: str) -> list[str]:
        """从根到当前地点的名字路径；防环、缺失返回已走部分。"""
        names: list[str] = []
        seen: set[str] = set()
        cur = location_id
        while cur and cur in self.data["scenes"] and cur not in seen:
            seen.add(cur)
            scene = self.data["scenes"][cur]
            names.append(str(scene.get("name", cur)))
            cur = str(scene.get("parent_id") or "")
        return list(reversed(names))
