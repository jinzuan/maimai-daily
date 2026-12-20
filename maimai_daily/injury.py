"""v0.23 伤害/疼痛底座：数据化事件 + 疼痛系数 + 恢复/治疗；只报实际发生。"""
from __future__ import annotations

import copy
from typing import Any

KINDS = {
    "fall": {"label": "摔倒", "severity": 0.25, "pain_coefficient": 0.9,
             "recovery_hours": 18, "treatment": "查看有没有擦破，冰敷休息"},
    "scrape": {"label": "擦伤", "severity": 0.15, "pain_coefficient": 0.7,
               "recovery_hours": 24, "treatment": "清水冲洗、消毒包扎"},
    "hit": {"label": "挨打", "severity": 0.35, "pain_coefficient": 1.15,
            "recovery_hours": 36, "treatment": "冷敷、观察淤青"},
    "traffic": {"label": "被车撞", "severity": 0.7, "pain_coefficient": 1.6,
                "recovery_hours": 120, "treatment": "尽快就医检查，固定伤处"},
}
MIN_SEVERITY = 0.01
MAX_SEVERITY = 1.0
MIN_PAIN_COEFFICIENT = 0.2
MAX_PAIN_COEFFICIENT = 2.5
MAX_RECOVERY_HOURS = 720.0
MAX_BODY_PART = 30


def _text(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]


def normalize_injury(payload: dict[str, Any], now: float) -> dict[str, Any]:
    """校验一个伤害事件；系数可由 LLM 按人设补充，但必须落在范围内。"""
    if not isinstance(payload, dict):
        raise ValueError("bad_injury")
    kind = _text(payload.get("kind"), 20).lower() or "fall"
    preset = KINDS.get(kind, {})
    body_part = _text(payload.get("body_part"), MAX_BODY_PART) or "身上"
    try:
        severity = float(payload.get("severity", preset.get("severity", 0.25)))
        coeff = float(payload.get("pain_coefficient",
                                preset.get("pain_coefficient", 0.9)))
        hours = float(payload.get("recovery_hours", preset.get("recovery_hours", 24)))
    except (TypeError, ValueError):
        raise ValueError("bad_injury_number")
    if not MIN_SEVERITY <= severity <= MAX_SEVERITY:
        raise ValueError("bad_injury_severity")
    if not MIN_PAIN_COEFFICIENT <= coeff <= MAX_PAIN_COEFFICIENT:
        raise ValueError("bad_pain_coefficient")
    if not 0.25 <= hours <= MAX_RECOVERY_HOURS:
        raise ValueError("bad_recovery_hours")
    return {"kind": kind, "label": _text(preset.get("label"), 20) or kind,
            "body_part": body_part, "severity": round(severity, 3),
            "pain_coefficient": round(coeff, 3), "recovery_hours": round(hours, 2),
            "treatment": _text(payload.get("treatment"), 120) or preset.get("treatment", "休息观察"),
            "risk": _text(payload.get("risk"), 120), "occurred_at": float(now),
            "heal_at": float(now) + hours * 3600.0, "treated_at": None}


def add_injury(state: Any, payload: dict[str, Any], now: float) -> dict[str, Any]:
    """把实际发生的伤害写进 LifeState.injuries，并扣 health；不强制死亡（由 guardian 结算）。"""
    rec = normalize_injury(payload, now)
    rec["id"] = "inj-%d" % (len(state.injuries) + 1)
    state.injuries.append(rec)
    if len(state.injuries) > 60:
        state.injuries = state.injuries[-60:]
    damage = round(rec["severity"] * 0.5, 3)
    state.health = round(max(0.0, min(1.0, float(state.health) - damage)), 3)
    rec["health_damage"] = damage
    return copy.deepcopy(rec)


def active_injuries(state: Any, now: float) -> list[dict[str, Any]]:
    return [i for i in (getattr(state, "injuries", None) or [])
            if float(i.get("heal_at") or 0) > now]


def _pain_of(inj: dict[str, Any], now: float) -> float:
    total = max(1.0, float(inj.get("heal_at") or now) - float(inj.get("occurred_at") or now))
    left = max(0.0, float(inj.get("heal_at") or now) - now)
    frac = max(0.0, min(1.0, left / total))
    return float(inj.get("severity") or 0) * float(inj.get("pain_coefficient") or 0) * (
        0.25 + 0.75 * frac)


def pain_level(state: Any, now: float) -> float:
    """0–1 的疼痛强度（加总后封顶）。"""
    return round(min(1.0, sum(_pain_of(i, now) for i in active_injuries(state, now))), 3)


def pain_band(pain: float) -> str:
    if pain >= 0.75:
        return "severe"
    if pain >= 0.4:
        return "moderate"
    if pain >= 0.12:
        return "mild"
    return "none"


def heal_injuries(state: Any, now: float) -> int:
    """到期标记 healed_at；返回本次愈合数。"""
    n = 0
    for inj in getattr(state, "injuries", None) or []:
        if inj.get("heal_at") and float(inj["heal_at"]) <= now and not inj.get("healed_at"):
            inj["healed_at"] = float(now)
            n += 1
    return n


def treat_injury(state: Any, injury_id: str, now: float) -> dict[str, Any]:
    inj = next((x for x in (getattr(state, "injuries", None) or [])
                if x.get("id") == injury_id and not x.get("treated_at")), None)
    if inj is None:
        raise KeyError(injury_id)
    remaining = max(0.0, float(inj.get("heal_at") or now) - now)
    inj["treated_at"] = float(now)
    inj["heal_at"] = float(now) + max(1800.0, remaining * 0.6)
    state.health = round(min(1.0, float(state.health) + 0.04), 3)
    return copy.deepcopy(inj)


def injury_summary(state: Any, now: float) -> dict[str, Any]:
    active = active_injuries(state, now)
    return {"pain": pain_level(state, now), "pain_band": pain_band(pain_level(state, now)),
            "injuries": [{"id": i.get("id"), "label": i.get("label"),
                          "kind": i.get("kind"), "body_part": i.get("body_part"),
                          "severity": i.get("severity"),
                          "pain_coefficient": i.get("pain_coefficient"),
                          "heal_at": i.get("heal_at"), "treated": bool(i.get("treated_at")),
                          "treatment": i.get("treatment"), "risk": i.get("risk")}
                         for i in active]}
