"""主要激素的软模拟（0–100 tone）：节律/压力/进食/活动的趋势，不是医学检测。"""
from __future__ import annotations

from datetime import datetime
import math
from typing import Any
from maimai_daily.timeutil import local_dt

HORMONE_SPECS: tuple[dict[str, Any], ...] = (
    {"id": "dopamine", "name": "多巴胺", "group": "动机/奖励预测", "baseline": 0.5,
     "low": 0.32, "high": 0.68,
     "high_text": "动机/寻赏↑，更愿意为想要的东西多走一步", "low_text": "提不起劲，不太想去争取"},
    {"id": "noradrenaline", "name": "去甲肾上腺素", "group": "警觉/专注", "baseline": 0.45,
     "low": 0.28, "high": 0.68,
     "high_text": "警觉/专注↑，心跳和血压容易上去", "low_text": "注意力钝、容易犯困"},
    {"id": "adrenaline", "name": "肾上腺素", "group": "急性应激", "baseline": 0.2,
     "low": 0.12, "high": 0.55,
     "high_text": "战或逃：心跳快、能量被调动", "low_text": "平静，没有急性应激"},
    {"id": "cortisol", "name": "皮质醇", "group": "压力/警醒", "baseline": 0.5,
     "low": 0.25, "high": 0.7,
     "high_text": "压力警觉↑，长期偏高会累", "low_text": "压力低、比较放松"},
    {"id": "serotonin", "name": "血清素", "group": "情绪/睡眠", "baseline": 0.55,
     "low": 0.32, "high": 0.72,
     "high_text": "情绪稳定、满足感↑", "low_text": "情绪容易低落或烦躁"},
    {"id": "oxytocin", "name": "催产素", "group": "亲近/信任", "baseline": 0.45,
     "low": 0.25, "high": 0.68,
     "high_text": "亲近、信任、想黏人", "low_text": "有点疏离"},
    {"id": "melatonin", "name": "褪黑素", "group": "睡眠节律", "baseline": 0.15,
     "low": 0.12, "high": 0.55,
     "high_text": "困意↑，想睡觉", "low_text": "清醒"},
    {"id": "ghrelin", "name": "胃饥饿素", "group": "饥饿/觅食", "baseline": 0.25,
     "low": 0.15, "high": 0.55,
     "high_text": "胃空、想吃东西", "low_text": "不太饿"},
    {"id": "leptin", "name": "瘦素", "group": "饱足/能量", "baseline": 0.6,
     "low": 0.35, "high": 0.75,
     "high_text": "饱足、能量充足", "low_text": "容易饿"},
    {"id": "insulin", "name": "胰岛素", "group": "餐后/血糖", "baseline": 0.45,
     "low": 0.25, "high": 0.75,
     "high_text": "餐后上升，帮助葡萄糖进入细胞", "low_text": "空腹低位"},
    {"id": "endorphin", "name": "内啡肽", "group": "愉悦/镇痛", "baseline": 0.4,
     "low": 0.25, "high": 0.65,
     "high_text": "愉悦、疼痛感变钝", "low_text": "平常水平"},
)
HORMONE_BY_ID = {s["id"]: s for s in HORMONE_SPECS}
HORMONE_TAU = {"dopamine": 0.6, "noradrenaline": 0.5, "adrenaline": 0.25,
               "cortisol": 2.5, "serotonin": 3.0, "oxytocin": 2.0,
               "melatonin": 2.5, "ghrelin": 1.0, "leptin": 3.0,
               "insulin": 0.8, "endorphin": 1.0}


def _clamp(v: float) -> float:
    return max(0.0, min(1.0, round(float(v), 3)))


def ensure_hormones(state: Any) -> dict[str, float]:
    h = getattr(state, "hormones", None)
    if not isinstance(h, dict):
        h = {}
        state.hormones = h
    for spec in HORMONE_SPECS:
        try:
            h[spec["id"]] = _clamp(h.get(spec["id"], spec["baseline"]))
        except (TypeError, ValueError):
            h[spec["id"]] = spec["baseline"]
    return h


def bump_hormones(state: Any, deltas: dict[str, float]) -> None:
    h = ensure_hormones(state)
    for key, delta in deltas.items():
        if key in HORMONE_BY_ID:
            h[key] = _clamp(h[key] + float(delta))


def dopamine_reward_delta(done: bool, failure_chance: float = 0.0) -> float:
    """简化 RPE：以 (1-failure_chance) 为预期成功，实际结果与预期的差 -> phasic 脉冲。

    不是把“完成”无条件当奖赏；超预期才有正信号，低于预期为负（上限 ±0.08 tone）。
    """
    try:
        expected = max(0.0, min(1.0, 1.0 - float(failure_chance)))
    except (TypeError, ValueError):
        expected = 1.0
    actual = 1.0 if done else 0.0
    return round(max(-0.08, min(0.08, (actual - expected) * 0.08)), 4)


def _level(spec: dict[str, Any], value: float) -> str:
    if value <= float(spec["low"]):
        return "low"
    if value >= float(spec["high"]):
        return "high"
    return "normal"


def _sleep_short_hours(state: Any) -> float:
    """最近一觉比 7 小时少多少（0–4）；无睡眠记录时不推断。"""
    logs = getattr(state, "sleep_log", None)
    if not isinstance(logs, list) or not logs:
        return 0.0
    try:
        slept = float(logs[-1].get("slept_minutes", 420.0)) / 60.0
    except (TypeError, ValueError, AttributeError):
        return 0.0
    return max(0.0, min(4.0, 7.0 - slept))


def hormone_drift(state: Any, now: float, dt: float, asleep: bool) -> None:
    """按当前状态向目标 tone 缓慢靠近；时间以小时计。"""
    h = ensure_hormones(state)
    hour = local_dt(now).hour
    mood = float(getattr(state, "mood", 0.6))
    stress = float(getattr(state, "stress", 0.25))
    satiety = float(getattr(state, "satiety", 1.0))
    activity = getattr(state, "activity", None)
    kind = str(getattr(activity, "kind", "") or "")
    social = float(getattr(state, "social_battery", 0.6))
    share = float(getattr(state, "share_urge", 0.35))
    body_fat = float(getattr(state, "body_fat", 0.25))
    health = float(getattr(state, "health", 0.8))
    energy = float(getattr(state, "energy", 0.7))
    glucose = float(getattr(state, "blood_glucose", 5.0) or 5.0)
    short = _sleep_short_hours(state)
    awake = 0.0 if asleep else 1.0
    day_wave = math.cos((hour - 8) / 24.0 * 2.0 * math.pi)
    targets = {
        # tonic 动机基调：低精力/高压力会压低它，不用 mood 反向决定“想不想动”。
        "dopamine": 0.05 + 0.45 * energy + 0.20 * (1 - stress) + 0.10 * health
                    + 0.04 * day_wave
                    + (0.08 if kind in ("exercise", "create") else 0.04 if activity else 0.0),
        "noradrenaline": 0.25 + 0.40 * stress + 0.12 * awake
                         + (0.15 if kind in ("work", "study", "exercise") else 0.05 if activity else 0.0)
                         + 0.05 * short,
        "adrenaline": 0.13 + 0.50 * max(0.0, stress - 0.35)
                      + (0.30 if kind == "exercise" else 0.08 if activity else 0.0),
        "cortisol": 0.22 + 0.55 * stress + 0.11 * awake + 0.08 * day_wave + 0.04 * short,
        "serotonin": 0.24 + 0.22 * mood + 0.16 * (1 - stress) + 0.10 * awake
                     + (0.06 if satiety >= 0.6 else 0.0) - (0.05 if health < 0.4 else 0.0),
        "oxytocin": 0.22 + 0.28 * social + 0.12 * (1 - stress) + 0.08 * mood,
        "melatonin": 0.68 if asleep else (0.52 if hour >= 23 or hour < 6 else
                                          0.50 if hour >= 21 else 0.30 if hour < 8 else 0.05),
        "ghrelin": 0.12 + 0.55 * max(0.0, 1.0 - satiety) + (0.08 if not asleep else 0.0)
                   + 0.05 * short,
        "leptin": 0.14 + 0.45 * min(1.0, satiety) + 0.20 * body_fat
                  + 0.10 * (1 - stress) - 0.04 * short,
        "insulin": 0.18 + 0.40 * min(1.0, satiety)
                   + 0.30 * max(0.0, min(1.0, (glucose - 5.0) / 3.0)),
        "endorphin": 0.30 + 0.20 * mood + 0.10 * (1 - stress)
                     + (0.20 if kind == "exercise" else 0.05 if activity else 0.0),
    }
    for key, target in targets.items():
        tau = HORMONE_TAU[key]
        rate = min(1.0, float(dt) / tau)
        h[key] = _clamp(h[key] + (_clamp(target) - h[key]) * rate)


def hormone_mood_bonus(state: Any) -> float:
    h = ensure_hormones(state)
    bonus = 0.0
    if h["dopamine"] >= 0.68:
        bonus += 0.020
    elif h["dopamine"] <= 0.32:
        bonus -= 0.020
    if h["serotonin"] >= 0.72:
        bonus += 0.015
    elif h["serotonin"] <= 0.32:
        bonus -= 0.025
    if h["cortisol"] >= 0.7:
        bonus -= 0.020
    if h["oxytocin"] >= 0.68:
        bonus += 0.015
    if h["endorphin"] >= 0.65:
        bonus += 0.010
    if h["melatonin"] >= 0.55:
        bonus -= 0.010
    return round(bonus, 3)


def hormone_summary(state: Any) -> list[dict[str, Any]]:
    h = ensure_hormones(state)
    out = []
    for spec in HORMONE_SPECS:
        value = h[spec["id"]]
        level = _level(spec, value)
        effect = {"high": spec["high_text"], "low": spec["low_text"]}.get(level, "正常范围")
        out.append({"id": spec["id"], "name": spec["name"], "group": spec["group"],
                    "value": value, "percent": round(value * 100), "level": level,
                    "effect": effect, "baseline": spec["baseline"]})
    return out
