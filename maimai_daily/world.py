"""生活圈：可编辑场景/物件/盆栽 + 纯代码时间、季节、清洁、人数规则（不调模型）。"""
from __future__ import annotations

from datetime import datetime
import copy
import logging
import json
import math
from pathlib import Path
import re
from typing import Any

logger = logging.getLogger(__name__)

from maimai_daily.world_economy import WorldEconomyMixin
from maimai_daily.world_location import WorldLocationMixin
from maimai_daily.world_object import WorldObjectMixin
from maimai_daily.world_utils import (ID_RE, _normalize_object, _text, _validate_attrs, ambient,
    cleanliness_text, festival, people_count, plant_state, season, time_label)
from maimai_daily.sync_lock import STATE_LOCK
from maimai_daily.world_catalog import WorldCatalogMixin
from maimai_daily.world_avatar import WorldAvatarMixin
from maimai_daily.world_const import ACCESSORY_SLOTS, MAX_LAYER, WORN_SLOTS
from maimai_daily.world_rules import WorldRulesMixin
from maimai_daily.world_weather import WorldWeatherMixin
from maimai_daily.world_health import WorldHealthMixin
from maimai_daily.world_people import WorldPeopleMixin
from maimai_daily.world_food import WorldFoodMixin
from maimai_daily.world_medical import WorldMedicalMixin
from maimai_daily.world_condition import ensure_condition
from maimai_daily.world_senses import WorldSensesMixin
from maimai_daily.world_cooking import WorldCookingMixin
from maimai_daily.world_craft import WorldCraftMixin
from maimai_daily.world_travel import WorldTravelMixin
from maimai_daily.world_food_timing import WorldFoodTimingMixin


class WorldStore(WorldCraftMixin, WorldTravelMixin, WorldCookingMixin, WorldFoodTimingMixin,
                 WorldSensesMixin, WorldAvatarMixin,
                 WorldCatalogMixin, WorldEconomyMixin, WorldLocationMixin, WorldObjectMixin,
                 WorldRulesMixin, WorldWeatherMixin, WorldHealthMixin,
                 WorldPeopleMixin, WorldFoodMixin, WorldMedicalMixin):
    """世界的少量持久状态：场景/物件/盆栽、当前场景、清洁度。初始为空。"""

    def _quarantine_corrupt_world(self, now: float) -> Path | None:
        base = self.path.with_name(self.path.name + f".corrupt-{int(now)}")
        target, n = base, 2
        while target.exists():
            target = base.with_name(base.name + f"-{n}")
            n += 1
        try:
            self.path.replace(target)
            return target
        except OSError:
            return None

    def __init__(self, path: str | Path, now: float):
        self.path = Path(path)
        try:
            self.data: dict[str, Any] = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self.data = {}
        except (OSError, ValueError):
            self.data = None  # type: ignore[assignment]
        if not isinstance(self.data, dict):
            if self.path.exists():
                backup = self._quarantine_corrupt_world(now)
                logger.warning("world json corrupt/unreadable; quarantined to %s", backup)
            self.data = {}
        version = self.data.get("schema_version", 1)
        if type(version) is not int or version != 1:
            raise ValueError("world_schema_unsupported")
        for key in ("scenes", "plants", "cleanliness", "clean_at", "actions",
                    "loose_items", "outfits", "catalog", "craft_recipes", "craft_jobs"):
            self.data.setdefault(key, {})
        self.data.setdefault("schema_version", 1)
        self.data.setdefault("ledger", [])
        self.data.setdefault("ledger_seq", 0)
        self.data.setdefault("orders", {})
        self.data.setdefault("order_seq", 0)
        self.data.setdefault("packs", {})
        self.data.setdefault("market_listings", {})
        self.data.setdefault("rentals", {})
        self.data.setdefault("rental_seq", 0)
        rules = self.get_rules()
        avatar = self.data.get("avatar")
        if not isinstance(avatar, dict):
            avatar = {}
        avatar.setdefault("worn", [])
        avatar.setdefault("held", {"left": "", "right": ""})
        avatar.setdefault("pockets", [])
        avatar.setdefault("accessories", {})
        avatar.setdefault("bag", None)
        if avatar.get("bag") == "":
            avatar["bag"] = None
        avatar.setdefault("hygiene", float(rules["avatar"]["initial_hygiene"]))
        avatar.setdefault("body_temp_c", float(rules["avatar"]["initial_body_temp_c"]))
        avatar.setdefault("comfort", float(rules["avatar"]["initial_comfort"]))
        avatar.setdefault("last_update", float(now))
        self.data["avatar"] = avatar
        loc = self.data.get("current_location")
        if not isinstance(loc, dict):
            loc = {}
        for key in ("location_id", "object_id", "pose"):
            loc.setdefault(key, "")
        self.data["current_location"] = loc
        old_current = self.data.pop("current_scene", "")
        if old_current and not loc.get("location_id"):
            loc["location_id"] = old_current
        ensure_condition(self)

    def save(self) -> None:
        with STATE_LOCK:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, separators=(",", ":")),
                           encoding="utf-8")
            tmp.replace(self.path)
