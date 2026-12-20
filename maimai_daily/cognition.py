"""脑区疲劳 → 认知效率/失败率/表达/回忆（虚构生活软模拟，不是医学）。"""
from __future__ import annotations

from typing import Any

from .vitals import BRAIN_DEFAULTS, ensure_brain
from .nutrition import nutrition_effects

BRAIN_ROLES = {
    "prefrontal": "计划/自控/持续注意",
    "limbic": "情绪调节",
    "reward": "动力/兴趣/分享",
    "memory": "记忆组织与提取",
    "visual": "视觉处理（与眼疲劳联动）",
    "language": "表达流畅/寻词",
}
ACTIVE_COGNITION_KINDS = ("study", "work", "create")


def _clamp(value: Any) -> float:
    try:
        return max(0.0, min(1.0, round(float(value), 3)))
    except (TypeError, ValueError):
        return 0.0


def cognitive_status(state: Any) -> dict[str, Any]:
    regions = ensure_brain(state)
    eye = _clamp(getattr(state, "eye_strain", 0.0))
    visual = max(float(regions.get("visual", 0.0)), min(1.0, eye * 0.85))
    weights = {"prefrontal": 0.30, "limbic": 0.13, "reward": 0.12,
               "memory": 0.18, "visual": 0.12, "language": 0.15}
    fatigue = round(sum(float(regions.get(k, 0.0)) * w for k, w in weights.items()
                        if k != "visual") + visual * weights["visual"], 3)
    nutrition_penalty = float(nutrition_effects(
        getattr(state, "nutrition_reserves", {})).get("cognition_penalty", 0.0))
    fatigue = round(min(1.0, fatigue + nutrition_penalty), 3)
    exhaustion = max(0.0, fatigue - 0.20)
    efficiency = _clamp(1.0 - 0.60 * exhaustion)
    speech = _clamp(1.0 - 0.65 * max(0.0, max(float(regions.get("language", 0.0)),
                                              float(regions.get("prefrontal", 0.0)) * 0.7)
                                       - 0.15))
    recall = _clamp(1.0 - 0.65 * max(0.0, float(regions.get("memory", 0.0)) - 0.14))
    if fatigue >= 0.7:
        note = "脑子沉得像一团浆糊，话到嘴边容易串，做事老走神"
    elif fatigue >= 0.55:
        note = "脑子有点发木，复杂的话要缓一缓才捋得顺，做事容易漏步骤"
    elif fatigue >= 0.4:
        note = "注意力有点散，做一阵就想放空"
    else:
        note = "脑子还算清醒，想事情转得动"
    mood = _clamp(getattr(state, "mood", 0.6))
    irritability = _clamp(0.7 * float(regions.get("limbic", 0.0))
                          + 1.1 * max(0.0, fatigue - 0.3) - 0.05)
    dejection = _clamp(1.0 * max(0.0, fatigue - 0.3) + 0.4 * max(0.0, 0.45 - mood))
    if irritability >= 0.3:
        speech_style = "有点烦躁易怒，讲话容易没耐心、带刺"
    elif dejection >= 0.25:
        speech_style = "有点沮丧没劲，话会变少、语气发沉"
    elif fatigue >= 0.65:
        speech_style = "脑子发木，可能词不达意或胡言乱语"
    else:
        speech_style = "语气正常"
    return {"fatigue": fatigue, "efficiency": efficiency, "speech_clarity": speech,
            "recall_clarity": recall, "visual_fatigue": round(visual, 3),
            "irritability": irritability, "dejection": dejection,
            "speech_style": speech_style,
            "brain_regions": {k: float(regions.get(k, 0.0)) for k in BRAIN_ROLES},
            "roles": dict(BRAIN_ROLES), "note": note,
            "recovery": "睡一觉最有效；放空/休息次之"}


def cognitive_drift(state: Any, dt: float, asleep: bool) -> None:
    """慢漂移：高 cognitive load 升疲劳，睡眠/chill/idle 恢复；把眼疲劳带进视皮层。"""
    if dt <= 0:
        return
    regions = ensure_brain(state)
    kind = str(getattr(getattr(state, "activity", None), "kind", "") or "")
    stress = _clamp(getattr(state, "stress", 0.0))
    eye = _clamp(getattr(state, "eye_strain", 0.0))
    if asleep:
        recovery = float(nutrition_effects(
            getattr(state, "nutrition_reserves", {})).get("cognition_recovery_multiplier", 1.0))
        rate = 0.040 * recovery
        for key in regions:
            regions[key] = _clamp(max(float(BRAIN_DEFAULTS[key][1]), regions[key] - rate * dt))
    elif kind == "chill":
        for key in regions:
            regions[key] = _clamp(max(float(BRAIN_DEFAULTS[key][1]), regions[key] - 0.020 * dt))
    elif kind in ACTIVE_COGNITION_KINDS:
        regions["prefrontal"] = _clamp(regions["prefrontal"] + 0.060 * dt)
        regions["memory"] = _clamp(regions["memory"] + 0.045 * dt)
        regions["language"] = _clamp(regions["language"] + 0.030 * dt)
        if stress > 0.55:
            regions["limbic"] = _clamp(regions["limbic"] + (stress - 0.55) * 0.025 * dt)
    elif getattr(state, "activity", None) is None:
        # 发呆/放空：无活动时的安静恢复（不低于 rested baseline）
        for key in regions:
            regions[key] = _clamp(max(float(BRAIN_DEFAULTS[key][1]), regions[key] - 0.012 * dt))
    else:
        for key in regions:
            regions[key] = _clamp(max(float(BRAIN_DEFAULTS[key][1]), regions[key] - 0.004 * dt))
    if not asleep:
        if stress > 0.65:
            regions["limbic"] = _clamp(regions["limbic"] + 0.008 * dt)
        if eye > 0.5:
            target = min(1.0, eye * 0.9)
            regions["visual"] = _clamp(regions["visual"]
                                       + (target - regions["visual"]) * min(1.0, 0.06 * dt))
        if cognitive_status(state).get("irritability", 0.0) >= 0.5:
            state.stress = _clamp(float(state.stress) + 0.012 * dt)
        if stress > 0.55:
            regions["prefrontal"] = _clamp(regions["prefrontal"] + (stress - 0.55) * 0.02 * dt)


def cognitive_failure_chance(state: Any, kind: str) -> float:
    if kind not in ACTIVE_COGNITION_KINDS:
        return 0.0
    fatigue = float(cognitive_status(state).get("fatigue", 0.0))
    if fatigue <= 0.5:
        return 0.0
    return round(min(0.25, (fatigue - 0.5) * 0.5), 3)
