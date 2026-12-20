"""食物营养字段、每日摄入和营养储备（生活软模拟，不是医疗/营养诊断）。

底座：``NUTRIENT_SPECS`` 是唯一注册表。新增营养只需加一条 NutrientSpec，
字段校验、报告、储备增减、缺乏感觉和观察页都会自动跟进。
参考摄入取成年女性的公开 DRI 近似值（中国 DRIs 2023 / NIH / WHO），
只给生活模拟用，不用于个体化营养建议或诊断。
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any


@dataclass(frozen=True)
class NutrientSpec:
    key: str
    name: str
    unit: str
    group: str
    reference: float | None = None
    upper: float | None = None
    reserve: bool = False
    decay_per_day: float = 0.0
    symptom: str = ""


NUTRIENT_SPECS: tuple[NutrientSpec, ...] = (
    NutrientSpec("calories_kcal", "热量", "kcal", "macro"),
    NutrientSpec("protein_g", "蛋白质", "g", "macro", reference=55.0, reserve=True,
                 decay_per_day=0.021, symptom="没什么力气，恢复也慢，容易饿"),
    NutrientSpec("fat_g", "脂肪", "g", "macro"),
    NutrientSpec("saturated_fat_g", "饱和脂肪", "g", "macro", upper=22.0),
    NutrientSpec("carb_g", "碳水", "g", "macro"),
    NutrientSpec("sugar_g", "糖", "g", "macro", upper=50.0),
    NutrientSpec("fiber_g", "膳食纤维", "g", "macro", reference=25.0),
    NutrientSpec("salt_mg", "盐", "mg", "mineral", upper=5000.0),
    NutrientSpec("sodium_mg", "钠", "mg", "mineral", upper=2000.0),
    NutrientSpec("potassium_mg", "钾", "mg", "mineral", reference=2000.0, reserve=True,
                 decay_per_day=0.09, symptom="没劲、肌肉发软，偶尔心慌"),
    NutrientSpec("caffeine_mg", "咖啡因", "mg", "other", upper=400.0),
    NutrientSpec("water_ml", "水", "ml", "other"),
    NutrientSpec("vitamin_a_ug", "维生素A", "μg", "vitamin", reference=700.0, upper=3000.0,
                 reserve=True, decay_per_day=0.0075, symptom="眼睛发干，晚上看东西有点费劲，皮肤也干"),
    NutrientSpec("vitamin_c_mg", "维生素C", "mg", "vitamin", reference=100.0, upper=2000.0,
                 reserve=True, decay_per_day=0.015, symptom="容易累，牙龈有点不舒服，小伤口好得慢"),
    NutrientSpec("vitamin_d_ug", "维生素D", "μg", "vitamin", reference=10.0, upper=100.0,
                 reserve=True, decay_per_day=0.015, symptom="提不起劲、心情低，晒不到太阳时更明显"),
    NutrientSpec("vitamin_e_mg", "维生素E", "mg", "vitamin", reference=14.0, upper=700.0,
                 reserve=True, decay_per_day=0.00375, symptom="容易累，皮肤干干的"),
    NutrientSpec("vitamin_k_ug", "维生素K", "μg", "vitamin", reference=80.0,
                 reserve=True, decay_per_day=0.021, symptom="容易青一块紫一块，恢复得慢"),
    NutrientSpec("vitamin_b1_mg", "维生素B1", "mg", "vitamin", reference=1.2,
                 reserve=True, decay_per_day=0.03, symptom="容易累、没胃口，注意力不太集中"),
    NutrientSpec("vitamin_b2_mg", "维生素B2", "mg", "vitamin", reference=1.2,
                 reserve=True, decay_per_day=0.02, symptom="嘴角发干、口腔不舒服"),
    NutrientSpec("niacin_mg", "烟酸（B3）", "mg", "vitamin", reference=12.0, upper=35.0,
                 reserve=True, decay_per_day=0.015, symptom="胃口差、有点烦躁，没精神"),
    NutrientSpec("vitamin_b6_mg", "维生素B6", "mg", "vitamin", reference=1.2, upper=100.0,
                 reserve=True, decay_per_day=0.015, symptom="容易烦躁、犯困，注意力散"),
    NutrientSpec("folate_ug", "叶酸", "μg", "vitamin", reference=400.0, upper=1000.0,
                 reserve=True, decay_per_day=0.03, symptom="容易累、脸色淡，精神头不足"),
    NutrientSpec("vitamin_b12_ug", "维生素B12", "μg", "vitamin", reference=2.4,
                 reserve=True, decay_per_day=0.0012, symptom="没精神、记性差，手脚偶尔发麻"),
    NutrientSpec("calcium_mg", "钙", "mg", "mineral", reference=800.0, upper=2500.0,
                 reserve=True, decay_per_day=0.005, symptom="小腿容易抽筋、骨头酸，睡不太踏实"),
    NutrientSpec("iron_mg", "铁", "mg", "mineral", reference=18.0, upper=45.0,
                 reserve=True, decay_per_day=0.005, symptom="脸色淡、头晕乏力，爬两层楼就喘"),
    NutrientSpec("zinc_mg", "锌", "mg", "mineral", reference=7.5, upper=40.0,
                 reserve=True, decay_per_day=0.01, symptom="胃口差、伤口好得慢，容易着凉"),
    NutrientSpec("magnesium_mg", "镁", "mg", "mineral", reference=330.0,
                 reserve=True, decay_per_day=0.015, symptom="肌肉抽筋、眼皮跳，心里有点烦"),
    NutrientSpec("iodine_ug", "碘", "μg", "mineral", reference=120.0, upper=600.0,
                 reserve=True, decay_per_day=0.005, symptom="怕冷、没精神，脑子转得慢"),
    NutrientSpec("selenium_ug", "硒", "μg", "mineral", reference=60.0, upper=400.0,
                 reserve=True, decay_per_day=0.0075, symptom="容易累，觉得抵抗力差"),
    NutrientSpec("phosphorus_mg", "磷", "mg", "mineral", reference=700.0, upper=3500.0,
                 reserve=True, decay_per_day=0.021, symptom="没力气，浑身酸软"),
    NutrientSpec("omega3_g", "Omega-3", "g", "macro", reference=1.1,
                 symptom="皮肤干、注意力不太稳"),
)

NUTRIENT_BY_KEY: dict[str, NutrientSpec] = {s.key: s for s in NUTRIENT_SPECS}
# kept as (name, unit) for older callers
NUTRIENT_FIELDS: dict[str, tuple[str, str]] = {
    s.key: (s.name, s.unit) for s in NUTRIENT_SPECS
}
RESERVE_SPECS: tuple[NutrientSpec, ...] = tuple(s for s in NUTRIENT_SPECS if s.reserve)
RESERVE_KEYS: tuple[str, ...] = tuple(s.key for s in RESERVE_SPECS)
DEFAULT_RESERVE = 0.85
LOW_RESERVE = 0.40
DEPLETED_RESERVE = 0.20
RESERVE_GAIN_PER_RDA = 0.35
RESERVE_GAIN_CAP = 0.50
NUTRIENT_NOTE = "生活软模拟，参考成年女性摄入量，不是医疗/营养诊断"


def clean_nutrition(raw: Any) -> dict[str, float]:
    if raw is None:
        return {}
    if not isinstance(raw, dict) or len(raw) > len(NUTRIENT_FIELDS):
        raise ValueError("bad_nutrition")
    out: dict[str, float] = {}
    for key, value in raw.items():
        if key not in NUTRIENT_FIELDS:
            raise ValueError("unknown_nutrient")
        if type(value) not in (int, float) or not math.isfinite(float(value)):
            raise ValueError("bad_nutrition_value")
        if not 0.0 <= float(value) <= 100000.0:
            raise ValueError("bad_nutrition_value")
        out[key] = round(float(value), 3)
    return out


def default_nutrition_reserves() -> dict[str, float]:
    return {key: DEFAULT_RESERVE for key in RESERVE_KEYS}


def ensure_nutrition_reserves(state: Any) -> dict[str, float]:
    """Fill missing reserve keys in place; old saves start with a normal reserve."""
    reserves = getattr(state, "nutrition_reserves", None)
    if not isinstance(reserves, dict):
        reserves = {}
        setattr(state, "nutrition_reserves", reserves)
    for key in RESERVE_KEYS:
        try:
            value = float(reserves.get(key, DEFAULT_RESERVE))
        except (TypeError, ValueError):
            value = DEFAULT_RESERVE
        if not math.isfinite(value):
            value = DEFAULT_RESERVE
        reserves[key] = round(max(0.0, min(1.0, value)), 6)
    return reserves


def boost_nutrition_reserves(state: Any, intake: dict[str, float]) -> None:
    reserves = ensure_nutrition_reserves(state)
    for spec in RESERVE_SPECS:
        if not spec.reference or spec.reference <= 0:
            continue
        try:
            amount = float(intake.get(spec.key, 0.0) or 0.0)
        except (TypeError, ValueError):
            continue
        if amount <= 0 or not math.isfinite(amount):
            continue
        gain = min(RESERVE_GAIN_CAP, amount / spec.reference * RESERVE_GAIN_PER_RDA)
        reserves[spec.key] = round(min(1.0, float(reserves[spec.key]) + gain), 6)


def drift_nutrition_reserves(state: Any, dt_hours: float) -> None:
    if dt_hours <= 0:
        return
    reserves = ensure_nutrition_reserves(state)
    for spec in RESERVE_SPECS:
        if spec.decay_per_day <= 0:
            continue
        drop = spec.decay_per_day * float(dt_hours) / 24.0
        reserves[spec.key] = round(max(0.0, float(reserves[spec.key]) - drop), 6)


def reserve_state(value: float) -> str:
    if value < DEPLETED_RESERVE:
        return "depleted"
    if value < LOW_RESERVE:
        return "low"
    if value < 0.60:
        return "watch"
    return "ok"


def reserve_label(value: float) -> str:
    return {"depleted": "明显不足", "low": "偏低", "watch": "有点不足", "ok": "正常"}.get(
        reserve_state(value), "正常")


def nutrition_feelings(reserves: Any) -> list[str]:
    if not isinstance(reserves, dict):
        return []
    out = []
    for spec in RESERVE_SPECS:
        try:
            value = float(reserves.get(spec.key, DEFAULT_RESERVE))
        except (TypeError, ValueError):
            continue
        if value < LOW_RESERVE and spec.symptom:
            out.append(spec.symptom)
    return out


def deficiency_crossing_notes(old: Any, new: Any) -> list[str]:
    """Only emit a note when a reserve crosses a threshold, not every drift tick."""
    if not isinstance(old, dict) or not isinstance(new, dict):
        return []
    out = []
    for spec in RESERVE_SPECS:
        try:
            before = float(old.get(spec.key, DEFAULT_RESERVE))
            after = float(new.get(spec.key, before))
        except (TypeError, ValueError):
            continue
        if not spec.symptom:
            continue
        if before >= LOW_RESERVE > after:
            out.append(f"最近{spec.name}有点跟不上：{spec.symptom}")
        elif before >= DEPLETED_RESERVE > after:
            out.append(f"{spec.name}缺得有点明显：{spec.symptom}")
    return out


def nutrition_effects(reserves: Any) -> dict[str, Any]:
    """Aggregate mild effects from low reserve (not from one specific food)."""
    if not isinstance(reserves, dict):
        return {"severity": 0.0, "energy_drain_multiplier": 1.0,
                "mood_target_bonus": 0.0, "health_recovery_multiplier": 1.0}
    severity = 0.0
    low = 0
    for spec in RESERVE_SPECS:
        try:
            value = float(reserves.get(spec.key, DEFAULT_RESERVE))
        except (TypeError, ValueError):
            continue
        if value < LOW_RESERVE:
            low += 1
            severity += (LOW_RESERVE - value) / LOW_RESERVE
    return {
        "severity": round(severity, 3),
        "low_count": low,
        "energy_drain_multiplier": round(1.0 + min(0.18, severity * 0.022), 3),
        "mood_target_bonus": round(-min(0.09, severity * 0.007), 3),
        "health_recovery_multiplier": round(max(0.65, 1.0 - min(0.35, severity * 0.03)), 3),
        "cognition_penalty": round(min(0.16, severity * 0.012), 3),
        "cognition_recovery_multiplier": round(
            max(0.70, 1.0 - min(0.30, severity * 0.02)), 3),
        "sleep_quality_penalty": round(min(0.12, severity * 0.01), 3),
    }


def nutrition_warnings(totals: dict[str, Any]) -> list[str]:
    warnings = []
    if float(totals.get("sugar_g", 0)) >= 50:
        warnings.append("今天的糖偏多，下一顿清淡点")
    if float(totals.get("salt_mg", 0)) >= 5000 or float(totals.get("sodium_mg", 0)) >= 2000:
        warnings.append("今天的盐/钠偏多，记得喝水")
    if float(totals.get("fat_g", 0)) >= 70 or float(totals.get("saturated_fat_g", 0)) >= 22:
        warnings.append("今天的脂肪偏多")
    if float(totals.get("calories_kcal", 0)) >= 2500:
        warnings.append("今天的总热量偏高")
    for key in ("vitamin_a_ug", "vitamin_c_mg", "vitamin_d_ug", "calcium_mg", "iron_mg",
                "zinc_mg", "iodine_ug", "selenium_ug"):
        spec = NUTRIENT_BY_KEY[key]
        if spec.upper is not None and float(totals.get(key, 0)) > spec.upper:
            warnings.append(f"今天{spec.name}摄入超过参考上限，别再额外补了")
    return warnings


def nutrition_report(totals: dict[str, Any], reserves: Any = None) -> dict[str, Any]:
    items = []
    for spec in NUTRIENT_SPECS:
        value = float(totals.get(spec.key, 0) or 0)
        if value > 0:
            item = {"key": spec.key, "name": spec.name, "value": round(value, 1),
                    "unit": spec.unit, "group": spec.group}
            if spec.reference:
                item["reference"] = spec.reference
                item["percent"] = round(value / spec.reference * 100)
            items.append(item)
    if not isinstance(reserves, dict) or not reserves:
        reserves = default_nutrition_reserves()
    reserve_rows = []
    deficient = []
    for spec in RESERVE_SPECS:
        try:
            value = float(reserves.get(spec.key, DEFAULT_RESERVE))
        except (TypeError, ValueError):
            value = DEFAULT_RESERVE
        state = reserve_state(value)
        row = {"key": spec.key, "name": spec.name, "unit": spec.unit,
               "percent": round(value * 100), "state": state, "state_label": reserve_label(value)}
        reserve_rows.append(row)
        if state in ("low", "depleted"):
            deficient.append({**row, "symptom": spec.symptom})
    effects = nutrition_effects(reserves)
    feelings = nutrition_feelings(reserves)
    return {"items": items, "warnings": nutrition_warnings(totals),
            "reserves": reserve_rows, "deficient": deficient,
            "feelings": feelings, "effects": effects,
            "reference_note": NUTRIENT_NOTE, "note": "生活记录，不是医疗/营养诊断"}
