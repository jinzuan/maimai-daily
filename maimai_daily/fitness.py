"""锻炼收益的软模拟：力量/耐力/体脂/瘦体重；不是医学或体测数据。"""
from __future__ import annotations

from typing import Any

STRENGTH_WORDS = ("力量", "举铁", "哑铃", "杠铃", "俯卧撑", "深蹲", "卷腹", "平板",
                  "引体", "硬拉", "卧推", "推举", "握力")
ENDURANCE_WORDS = ("跑", "快走", "走路", "步行", "骑车", "骑行", "游泳", "跳绳", "有氧", "爬楼",
                   "登山", "球", "长时间走路")


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, round(float(value), 3)))


def ensure_fitness(state: Any) -> None:
    for field, default in (("strength", 0.30), ("endurance", 0.30),
                           ("body_fat", 0.25), ("last_exercise_at", 0.0)):
        if not hasattr(state, field):
            setattr(state, field, default)
    if not isinstance(getattr(state, "exercise_log", None), list):
        state.exercise_log = []


def workout_kind(text: str) -> str:
    t = str(text or "")
    strength = any(w in t for w in STRENGTH_WORDS)
    endurance = any(w in t for w in ENDURANCE_WORDS)
    if strength and endurance:
        return "mixed"
    if strength:
        return "strength"
    if endurance:
        return "endurance"
    return "mixed"


def record_workout(state: Any, text: str, minutes: int, now: float,
                   intensity: float = 0.5) -> dict[str, Any]:
    ensure_fitness(state)
    minutes = max(5, min(180, int(minutes)))
    kind = workout_kind(text)
    block = minutes / 30.0
    before = {"strength": state.strength, "endurance": state.endurance,
              "body_fat": state.body_fat}
    if kind in ("strength", "mixed"):
        gain = 0.012 * block * (1.0 - 0.5 * state.strength)
        if kind == "mixed":
            gain *= 0.55
        state.strength = _clamp(state.strength + gain, 0.0, 1.0)
    if kind in ("endurance", "mixed"):
        gain = 0.012 * block * (1.0 - 0.5 * state.endurance)
        if kind == "mixed":
            gain *= 0.55
        state.endurance = _clamp(state.endurance + gain, 0.0, 1.0)
    # 小幅、可逆的趋势；不鼓励极端低体脂。
    state.body_fat = _clamp(state.body_fat - 0.00012 * minutes, 0.10, 0.50)
    state.last_exercise_at = now
    intensity = max(0.0, min(1.0, float(intensity)))
    row = {"at": now, "kind": kind, "minutes": minutes, "text": str(text)[:80],
           "intensity": round(intensity, 2)}
    state.exercise_log.append(row)
    state.exercise_log = state.exercise_log[-80:]
    return {"kind": kind, "minutes": minutes, "row": row,
            "before": before, "strength": state.strength,
            "endurance": state.endurance, "body_fat": state.body_fat}


def fitness_decay(state: Any, now: float, dt_hours: float) -> None:
    """停练 7 天后力量/耐力慢慢回落；7 天内休息不扣（v0.19 校准）。"""
    ensure_fitness(state)
    if float(state.last_exercise_at or 0.0) <= 0.0:
        return
    inactive_days = max(0.0, now - float(state.last_exercise_at)) / 86400.0
    if inactive_days <= 7.0:
        return
    days = float(dt_hours) / 24.0
    loss = min(0.01, 0.0015 * days)
    state.strength = _clamp(state.strength - loss, 0.15, 1.0)
    state.endurance = _clamp(state.endurance - loss, 0.15, 1.0)


def fitness_summary(state: Any, now: float | None = None) -> dict[str, Any]:
    ensure_fitness(state)
    log = state.exercise_log[-80:]
    ref = float(now if now is not None else max(
        [float(x.get("at", 0.0)) for x in log] or [0.0]) or 0.0)
    recent = [x for x in log if float(x.get("at", 0.0)) >= ref - 7 * 86400.0]
    weekly = sum(int(x.get("minutes", 0)) for x in recent)
    weight = float(getattr(state, "weight", 0.0) or 0.0)
    height = float(getattr(state, "height_cm", 0.0) or 0.0)
    bmi = round(weight / ((height / 100.0) ** 2), 1) if height > 0 and weight > 0 else None
    avg = (float(state.strength) + float(state.endurance)) / 2.0
    level = ("良好" if avg >= 0.65 else "不错" if avg >= 0.45 else
             "打底" if avg >= 0.3 else "初学")
    return {"strength": state.strength, "strength_percent": round(state.strength * 100),
            "endurance": state.endurance, "endurance_percent": round(state.endurance * 100),
            "body_fat": state.body_fat, "body_fat_percent": round(state.body_fat * 100, 1),
            "lean_mass_kg": round(weight * (1.0 - state.body_fat), 1) if weight > 0 else None,
            "bmi": bmi, "weekly_exercise_minutes": weekly,
            "sessions_7d": len(recent), "last_exercise_at": state.last_exercise_at or None,
            "level": level, "note": "生活软模拟，不是体测/医疗诊断；不追求极端体脂。"}
