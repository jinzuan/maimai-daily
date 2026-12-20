"""world 共享小工具：有界文本、JSON attrs 校验、ID 正则。"""
from __future__ import annotations

import json
import math
import re
from typing import Any

from maimai_daily.world_senses import normalize_senses

ID_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")


def finite_price(value: Any, code: str = "bad_price") -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(code)
    if not math.isfinite(number) or number < 0:
        raise ValueError(code)
    return number


def _text(value: Any, limit: int) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _validate_attrs(value: Any) -> dict[str, Any]:
    """任意 JSON 状态：只允许有界基础类型，深度≤3、序列化≤2KB。"""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("attrs_not_object")

    def walk(v: Any, depth: int) -> None:
        if depth > 3:
            raise ValueError("attrs_too_deep")
        if isinstance(v, dict):
            if len(v) > 20:
                raise ValueError("attrs_too_many_keys")
            for k, item in v.items():
                if not isinstance(k, str) or not (1 <= len(k) <= 40):
                    raise ValueError("bad_attr_key")
                walk(item, depth + 1)
        elif isinstance(v, list):
            if len(v) > 30:
                raise ValueError("attrs_list_too_long")
            for item in v:
                walk(item, depth + 1)
        elif isinstance(v, str):
            if len(v) > 300:
                raise ValueError("attrs_string_too_long")
        elif isinstance(v, bool) or v is None or isinstance(v, int):
            pass
        elif isinstance(v, float):
            if not math.isfinite(v):
                raise ValueError("attrs_not_finite")
        else:
            raise ValueError("attrs_bad_type")

    walk(value, 0)
    if len(json.dumps(value, ensure_ascii=False)) > 2048:
        raise ValueError("attrs_too_large")
    return value

FESTIVALS = {(1, 1): "元旦", (5, 1): "劳动节", (10, 1): "国庆节", (12, 25): "圣诞节"}
MONTH_BASE_TEMP = [-3, 1, 7, 14, 20, 25, 27, 26, 21, 14, 6, 0]


def _normalize_object(raw: dict[str, Any]) -> dict[str, Any]:
    oid = _text(raw.get("id"), 32)
    if not ID_RE.match(oid):
        raise ValueError("bad_object_id")
    oname = _text(raw.get("name"), 40)
    if not oname:
        raise ValueError("empty_object_name")
    try:
        capacity = int(raw.get("capacity") or 0)
    except (TypeError, ValueError):
        raise ValueError("bad_capacity")
    if capacity < 0 or capacity > 20:
        raise ValueError("bad_capacity")
    raw_contents = raw.get("contents") or []
    if not isinstance(raw_contents, list) or len(raw_contents) > capacity:
        raise ValueError("too_many_contents")
    contents = []
    seen = set()
    for c in raw_contents:
        if not isinstance(c, dict):
            raise ValueError("bad_content")
        cid = _text(c.get("id"), 32)
        if not cid or cid in seen:
            raise ValueError("bad_content_id")
        seen.add(cid)
        try:
            qty = int(c.get("qty", 1))
        except (TypeError, ValueError):
            raise ValueError("bad_content_qty")
        if not 1 <= qty <= 99:
            raise ValueError("bad_content_qty")
        contents.append({"id": cid, "name": _text(c.get("name"), 40) or cid,
                         "type": _text(c.get("type"), 32) or "item", "qty": qty,
                         "attrs": _validate_attrs(c.get("attrs"))})
    otype = _text(raw.get("type"), 32) or "object"
    attrs = _validate_attrs(raw.get("attrs"))
    if otype not in ("food", "snack", "meal"):
        attrs.setdefault("durability", 1.0)
    return {"name": oname, "hint": _text(raw.get("hint"), 80),
            "detail": _text(raw.get("detail"), 300), "type": otype,
            "attrs": attrs, "capacity": capacity,
            "contents": contents, "senses": normalize_senses(raw.get("senses"), 8)}

def time_label(hour: int) -> str:
    hour = int(hour) % 24
    if 5 <= hour < 8:
        return "清晨"
    if 8 <= hour < 12:
        return "上午"
    if 12 <= hour < 14:
        return "中午"
    if 14 <= hour < 18:
        return "下午"
    if 18 <= hour < 20:
        return "傍晚"
    if 20 <= hour < 23:
        return "晚上"
    return "深夜"

def season(month: int) -> str:
    month = int(month) % 12 or 12
    if month in (3, 4, 5):
        return "春"
    if month in (6, 7, 8):
        return "夏"
    if month in (9, 10, 11):
        return "秋"
    return "冬"

def festival(month: int, day: int) -> str:
    return FESTIVALS.get((int(month), int(day)), "")

def ambient(scene_id: str, hour: int) -> str:
    hour = int(hour) % 24
    if hour < 5 or hour >= 23:
        return "很安静，只留着夜灯"
    if hour < 8:
        return "清晨的光刚照进窗边"
    if hour < 12:
        return "上午的光线明亮"
    if hour < 14:
        return "午后的屋里有点慵懒"
    if hour < 18:
        return "下午的光斜着落在地板上"
    if hour < 20:
        return "傍晚的灯亮起来了"
    return "晚上屋里安静下来"

def people_count(scene_id: str, hour: int) -> int:
    """纯代码人数规则：固定 0 或 1 的在家提示，不涉及真实人物数据。"""
    hour = int(hour) % 24
    if (hour in (8, 9, 10, 19, 20, 21)) or (hour in (7, 12, 18, 19)):
        return 1
    return 0

def cleanliness_text(value: float) -> str:
    if value >= 0.75:
        return "挺干净"
    if value >= 0.5:
        return "有点日常的乱"
    if value >= 0.3:
        return "该收拾了"
    return "乱得明显"

def plant_state(plant: dict[str, Any]) -> str:
    water = float(plant.get("water", 0.0))
    stage = float(plant.get("stage", 0.0))
    min_water = float(plant.get("min_water", 0.25))
    if water < 0.12:
        return "快枯了"
    if water < min_water:
        return "有点缺水"
    if stage >= 1.0:
        return "成熟了"
    if stage < 0.15:
        return "刚发芽"
    return "长着"
