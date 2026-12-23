"""动态五感：场景/物件的 smell/sound/taste/touch 描述与条件 effects（纯数据，不调模型）。"""
from __future__ import annotations

from typing import Any

SENSE_KINDS = ("smell", "sound", "taste", "touch")
SENSE_EFFECT_LIMITS = {
    "satiety_per_hour": (-0.05, 0.05), "energy_per_hour": (-0.05, 0.05),
    "mood_per_hour": (-0.05, 0.05), "social_battery_per_hour": (-0.05, 0.05),
    "stress_per_hour": (-0.05, 0.05), "health_per_hour": (-0.05, 0.05),
}
_WHEN_LISTS = ("time", "weather", "activity")
_WHEN_NUMBERS = ("cleanliness", "satiety", "stress", "energy", "hydration", "dehydration",
                 "bowel_irritation")
_WHEN_OPS = ("_below", "_above")


def _short_text(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit]


def _when_list(value: Any) -> list[str] | None:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not 1 <= len(value) <= 4:
        return None
    out = []
    for x in value:
        text = _short_text(x, 16)
        if not text:
            return None
        out.append(text)
    return out


def _clean_when(raw: Any) -> dict[str, Any]:
    if raw is None:
        return {}
    if not isinstance(raw, dict) or len(raw) > 8:
        raise ValueError("bad_sense_when")
    out: dict[str, Any] = {}
    for key, value in raw.items():
        if key in _WHEN_LISTS:
            cleaned = _when_list(value)
            if cleaned is None:
                raise ValueError("bad_sense_when")
            out[key] = cleaned
        elif isinstance(key, str) and key.endswith(_WHEN_OPS) and key.rsplit("_", 1)[0] in _WHEN_NUMBERS:
            if type(value) not in (int, float) or not (0.0 <= float(value) <= 2.0):
                raise ValueError("bad_sense_when")
            out[key] = round(float(value), 3)
        else:
            raise ValueError("unknown_sense_when")
    return out


def _clean_effects(raw: Any) -> dict[str, float]:
    if raw is None:
        return {}
    if not isinstance(raw, dict) or len(raw) > len(SENSE_EFFECT_LIMITS):
        raise ValueError("bad_sense_effects")
    out: dict[str, float] = {}
    for key, value in raw.items():
        if key not in SENSE_EFFECT_LIMITS:
            raise ValueError("unknown_sense_effect")
        if type(value) not in (int, float) or float(value) != float(value):
            raise ValueError("bad_sense_effect_value")
        low, high = SENSE_EFFECT_LIMITS[key]
        if not low <= float(value) <= high:
            raise ValueError("sense_effect_out_of_bounds")
        out[key] = round(float(value), 4)
    return out


def normalize_senses(raw: Any, max_entries: int = 24) -> list[dict[str, Any]]:
    """校验并规范 senses。每个条目 = {kind,text,when?,effects?}。"""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > max_entries:
        raise ValueError("bad_senses")
    out: list[dict[str, Any]] = []
    for entry in raw:
        if not isinstance(entry, dict) or len(entry) > 4:
            raise ValueError("bad_sense")
        kind = str(entry.get("kind") or "").strip().lower()
        if kind not in SENSE_KINDS:
            raise ValueError("bad_sense_kind")
        raw_text = " ".join(str(entry.get("text") or "").split())
        if not raw_text or len(raw_text) > 120:
            raise ValueError("empty_sense_text")
        text = raw_text
        row: dict[str, Any] = {"kind": kind, "text": text}
        when = _clean_when(entry.get("when"))
        if when:
            row["when"] = when
        effects = _clean_effects(entry.get("effects"))
        if effects:
            row["effects"] = effects
        out.append(row)
    return out


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def sense_context(*, hour: int, time_label: str, weather: str, activity: str,
                  cleanliness: float | None = None, state: Any = None) -> dict[str, Any]:
    """构造条件上下文。state 可为 LifeState 或 dict。"""
    def val(name: str, default: float | None = None) -> float | None:
        if state is None:
            return default
        if isinstance(state, dict):
            return _number(state.get(name, default))
        return _number(getattr(state, name, default))

    return {"time": time_label, "weather": str(weather or "").lower(),
            "activity": activity or "idle", "cleanliness": cleanliness,
            "satiety": val("satiety"), "stress": val("stress"), "energy": val("energy"),
            "hydration": val("hydration"), "dehydration": val("dehydration"),
            "bowel_irritation": val("bowel_irritation")}


def sense_matches(entry: dict[str, Any], ctx: dict[str, Any]) -> bool:
    """when 为空=总是匹配；多个条件取 AND。"""
    when = entry.get("when") or {}
    if not isinstance(when, dict):
        return False
    for key, expected in when.items():
        if key in _WHEN_LISTS:
            actual = str(ctx.get(key) or "").lower()
            values = [str(x).lower() for x in expected] if isinstance(expected, list) else [str(expected).lower()]
            if actual not in values:
                return False
            continue
        if not isinstance(key, str) or not key.endswith(_WHEN_OPS):
            return False
        field, op = key.rsplit("_", 1)
        actual = _number(ctx.get(field))
        if actual is None:
            return False
        limit = _number(expected)
        if limit is None:
            return False
        if op == "below" and not actual < limit:
            return False
        if op == "above" and not actual > limit:
            return False
    return True


def active_senses(entries: Any, ctx: dict[str, Any]) -> list[dict[str, Any]]:
    """筛选并 prioritise 更具体的条件（条件数多者）；在相同优先级下保持原顺序。"""
    if not isinstance(entries, list):
        return []
    rows = [(idx, e) for idx, e in enumerate(entries)
            if isinstance(e, dict) and sense_matches(e, ctx)]
    rows.sort(key=lambda pair: (-len(pair[1].get("when") or {}), pair[0]))
    return [e for _, e in rows]


def sum_sense_effects(active: list[dict[str, Any]]) -> dict[str, float]:
    total: dict[str, float] = {}
    for entry in active:
        effects = entry.get("effects") or {}
        if not isinstance(effects, dict):
            continue
        for key, value in effects.items():
            if key in SENSE_EFFECT_LIMITS:
                total[key] = round(total.get(key, 0.0) + float(value), 4)
    return {k: max(-0.2, min(0.2, v)) for k, v in total.items()}


class WorldSensesMixin:
    """给 WorldStore 增加当前场景的五感读取（不额外落盘）。"""

    def weather_kind(self) -> str:
        weather = self.data.get("weather") or {}
        kind = str(weather.get("kind") or "").strip().lower()
        if kind:
            return kind
        text = str(weather.get("text") or "")
        if "雨" in text:
            return "rain"
        if "雪" in text:
            return "snow"
        if "沙尘" in text or "尘" in text:
            return "dust"
        return "clear" if weather else ""

    def _senses_context(self, now: float, hour: int, state: Any = None) -> dict[str, Any]:
        from maimai_daily.world_utils import time_label
        lid = self.data["current_location"].get("location_id") or ""
        clean = self.cleanliness_now(lid, now) if lid in self.data["scenes"] else None
        if state is None:
            activity = "idle"
        elif isinstance(state, dict):
            quiet = state.get("sleep_stage") not in (None, "awake")
            activity = "sleep" if quiet else str(state.get("activity_kind") or "idle")
        else:
            asleep = str(getattr(getattr(state, "sleep", None), "stage", "awake")) != "awake"
            act = getattr(state, "activity", None)
            activity = "sleep" if asleep else str(getattr(act, "kind", "") or "idle")
        return sense_context(hour=int(hour), time_label=time_label(int(hour)),
                             weather=self.weather_kind(), activity=activity,
                             cleanliness=clean, state=state)

    def current_sensory(self, now: float, hour: int, state: Any = None,
                        limit: int = 10) -> dict[str, Any]:
        """当前场景+所有物件中匹配条件的感官描述；limit 仅作用于描述列表，effects 用全量。"""
        lid = self.data["current_location"].get("location_id") or ""
        scene = self.data["scenes"].get(lid)
        ctx = self._senses_context(now, hour, state)
        if not scene:
            return {"scene_id": lid, "time": ctx["time"], "weather": ctx["weather"],
                    "items": [], "effects": {}}
        active: list[dict[str, Any]] = []
        for entry in active_senses(scene.get("senses") or [], ctx):
            active.append(entry)
        for oid, obj in (scene.get("objects") or {}).items():
            for entry in active_senses(obj.get("senses") or [], ctx):
                item = dict(entry)
                item["object_id"] = oid
                item["source"] = obj.get("name", oid)
                active.append(item)
        effects = sum_sense_effects(active)
        items = []
        for entry in active[:max(1, int(limit))]:
            row = {"kind": entry.get("kind"), "text": entry.get("text")}
            if entry.get("source"):
                row["source"] = entry["source"]
            if entry.get("object_id"):
                row["object_id"] = entry["object_id"]
            items.append(row)
        return {"scene_id": lid, "time": ctx["time"], "weather": ctx["weather"],
                "items": items, "effects": effects}

    def current_sensory_effects(self, now: float, hour: int, state: Any = None) -> dict[str, float]:
        return dict(self.current_sensory(now, hour, state, limit=999)["effects"])

    def advance_world(self, now: float, month: int, hour: int) -> None:
        """一次低开销世界推进：天气/植物/租赁/avatar 衣物体温；调用方按需 save。"""
        self.advance_weather(now)
        from maimai_daily.world_environment import advance_environments
        advance_environments(self, now, month, hour)
        self.grow_plants(now)
        self.advance_rentals(now)
        self.advance_avatar(now, month, hour)
        from maimai_daily.world_chores import advance_chores
        advance_chores(self, now)
        from maimai_daily.world_pricing import advance_prices
        advance_prices(self, now)
        from maimai_daily.world_stock import advance_stock_market
        advance_stock_market(self, now)
