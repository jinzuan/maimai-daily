"""生活数值的时间漂移（纯函数）：饱腹感/精力/压力/健康/排泄/口渴缓慢变化并驱动心情。"""
from __future__ import annotations

import math
import random
from typing import Any

from .core import (SATIETY_MAX, _clamp_excretion, _clamp_hydration,
                   excretion_accident_chance, excretion_buff, excretion_wake_chance,
                   hydration_buff, satiety_buff)
from .hormones import ensure_hormones, hormone_drift, hormone_mood_bonus
from .fitness import fitness_decay
from .cognition import cognitive_drift, cognitive_status
from .mood_reasons import record_mood_delta
from .nutrition import (deficiency_crossing_notes, drift_nutrition_reserves,
                        ensure_nutrition_reserves, nutrition_effects)

SATIETY_DECAY_AWAKE = 0.038
SATIETY_DECAY_SLEEP = 0.016


def _clamp(v: float) -> float:
    return max(0.0, min(1.0, round(v, 3)))


def _clamp_satiety(v: float) -> float:
    return max(0.0, min(SATIETY_MAX, round(v, 3)))


def _standard_drift(state: Any, dt: float, asleep: bool) -> None:
    effects = nutrition_effects(getattr(state, "nutrition_reserves", {}))
    health_recovery = float(effects.get("health_recovery_multiplier", 1.0))
    decay_scale = 8.0 / max(0.5, min(72.0, float(
        getattr(state, "satiety_decay_hours", 8.0) or 8.0)))
    state.stomach_fullness = _clamp(max(
        0.0, float(state.stomach_fullness) - dt / (4.5 if asleep else 3.5)))
    comfort_target = 0.85 - 0.5 * float(state.bowel_irritation) - 0.1 * max(0.0, state.satiety - 1.1)
    state.digestive_comfort = _clamp(
        state.digestive_comfort + (comfort_target - state.digestive_comfort) * min(1.0, dt / 2.0))
    if asleep:
        state.eye_strain = _clamp(max(0.0, float(state.eye_strain) - 0.04 * dt))
    elif str(getattr(getattr(state, "activity", None), "kind", "")) in ("study", "work", "create"):
        state.eye_strain = _clamp(float(state.eye_strain) + 0.03 * dt)
    else:
        state.eye_strain = _clamp(max(0.0, float(state.eye_strain) - 0.02 * dt))
    cognitive_drift(state, dt, asleep)
    if asleep:
        state.satiety = _clamp_satiety(state.satiety - SATIETY_DECAY_SLEEP * decay_scale * dt)
        state.stress = _clamp(state.stress - 0.015 * dt)
        sleep_penalty = float(effects.get("sleep_quality_penalty", 0.0))
        if sleep_penalty > 0 and hasattr(getattr(state, "sleep", None), "quality"):
            state.sleep.quality = _clamp(float(state.sleep.quality) - sleep_penalty * dt / 8.0)
        state.health = _clamp(state.health + 0.004 * dt * health_recovery)
        state.bladder = _clamp_excretion(state.bladder + 0.03 * dt)
        state.bowel = _clamp_excretion(state.bowel + 0.01 * dt)
        state.hydration = _clamp_hydration(state.hydration - 0.005 * dt)
    else:
        state.satiety = _clamp_satiety(state.satiety - SATIETY_DECAY_AWAKE * decay_scale * dt)
        health_factor = 1.0 + max(0.0, 0.5 - float(state.health)) * 0.6
        stress_factor = 1.0 + max(0.0, float(state.stress) - 0.5) * 0.4
        bladder_rate = 0.10 * health_factor * stress_factor
        if getattr(state, "activity", None):
            bladder_rate *= 0.85
        state.bladder = _clamp_excretion(state.bladder + bladder_rate * dt)
        bowel_rate = 0.025 * health_factor + 0.10 * float(state.bowel_irritation)
        if state.satiety > 0.9:
            bowel_rate += 0.01
        state.bowel = _clamp_excretion(state.bowel + bowel_rate * dt)
        water_loss = 0.035
        if getattr(state, "activity", None):
            water_loss += 0.02
        if state.health < 0.5:
            water_loss += 0.01
        if state.bowel_irritation > 0.3:
            water_loss += 0.01
        if state.dehydration > 0.25:
            water_loss += 0.03 * float(state.dehydration)
        state.hydration = _clamp_hydration(state.hydration - water_loss * dt)
        if state.hydration < 0.2:
            state.dehydration = _clamp(state.dehydration + 0.015 * dt)
        elif state.hydration > 0.8 and state.dehydration > 0:
            state.dehydration = _clamp(state.dehydration - 0.02 * dt)
        ex_buff = excretion_buff(max(state.bladder, state.bowel))
        drain = 0.02 + (0.015 if getattr(state, "activity", None) else 0.0)
        drain *= float(satiety_buff(state.satiety).get("energy_drain_multiplier", 1.0))
        drain *= float(ex_buff.get("energy_drain_multiplier", 1.0))
        drain *= float(hydration_buff(state.hydration).get("energy_drain_multiplier", 1.0))
        drain *= float(effects.get("energy_drain_multiplier", 1.0))
        state.energy = _clamp(state.energy - drain * dt)
        if state.satiety < 0.3:
            # v0.19: 低饱腹是轻烦躁软信号，不把短时未进食硬扣 health。
            state.stress = _clamp(state.stress + 0.015 * dt)
        else:
            state.stress = _clamp(state.stress - (0.008 if state.stress > 0.6 else 0.012) * dt)
            state.health = _clamp(state.health + (0.004 if state.stress < 0.4 else 0.0)
                                  * dt * health_recovery)
        state.social_battery = _clamp(state.social_battery + 0.01 * dt)
    share_target = (0.20 + 0.23 * float(state.social_battery)
                    + 0.10 * (1.0 - float(state.stress)) + 0.08 * float(state.mood))
    if asleep:
        share_target -= 0.18
    state.share_urge = _clamp(state.share_urge + (share_target - float(state.share_urge))
                              * min(1.0, dt * 0.18))
    h = ensure_hormones(state)
    appetite = max(0.0, (h["ghrelin"] - 0.4) * 0.04 - (h["leptin"] - 0.6) * 0.02)
    state.satiety = _clamp_satiety(state.satiety - min(0.05, appetite) * dt)
    glucose_rate = min(1.0, dt * (0.20 + 0.35 * float(h.get("insulin", 0.45))))
    state.blood_glucose = round(
        5.0 + (float(state.blood_glucose) - 5.0) * (1.0 - glucose_rate), 2)
    state.bowel_irritation = _clamp(max(0.0, float(state.bowel_irritation)
                                        - (0.008 if asleep else 0.012) * dt))
    if state.dehydration > 0.3:
        state.health = _clamp(float(state.health) - 0.012 * float(state.dehydration) * dt)
        state.energy = _clamp(float(state.energy) - 0.01 * float(state.dehydration) * dt)


def _scene_effect_drift(state: Any, dt: float,
                        scene_effects: dict[str, Any] | None) -> dict[str, float]:
    applied: dict[str, float] = {}
    if not isinstance(scene_effects, dict):
        return applied
    for field in ("satiety", "energy", "mood", "social_battery", "stress", "health"):
        raw = scene_effects.get(field + "_per_hour")
        if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw):
            continue
        rate = max(-0.2, min(0.2, float(raw)))
        before = float(getattr(state, field, 0.0))
        if field == "satiety":
            setattr(state, field, _clamp_satiety(before + rate * dt))
        else:
            setattr(state, field, _clamp(before + rate * dt))
        applied[field] = round(float(getattr(state, field)) - before, 3)
    return applied


def _mood_target(state: Any) -> float:
    target = _clamp(0.55 + (min(float(state.satiety), 1.0) - 0.5) * 0.25
                    + (0.4 - state.stress) * 0.20
                    + (state.energy - 0.5) * 0.10 + (state.health - 0.5) * 0.10
                    + (state.social_battery - 0.5) * 0.08)
    target = _clamp(target + float(satiety_buff(state.satiety).get("mood_target_bonus", 0.0)))
    target = _clamp(target + float(excretion_buff(max(state.bladder, state.bowel))
                                   .get("mood_target_bonus", 0.0)))
    target = _clamp(target + float(hydration_buff(state.hydration)
                                   .get("mood_target_bonus", 0.0)))
    if state.dehydration >= 0.45:
        target = _clamp(target - 0.05)
    if state.eye_strain >= 0.7:
        target = _clamp(target - 0.01)
    if state.digestive_comfort <= 0.4:
        target = _clamp(target - 0.01)
    target = _clamp(target + float(nutrition_effects(
        getattr(state, "nutrition_reserves", {})).get("mood_target_bonus", 0.0)))
    target = _clamp(target - 0.12 * float(cognitive_status(state).get("dejection", 0.0)))
    return target


def _excretion_phase(state: Any, dt: float, asleep: bool, rng: Any, now: float = 0.0) -> list[str]:
    roller = rng if rng is not None else random
    accidents: list[str] = []
    if asleep and not getattr(state, "urge_wake", False):
        chance = excretion_wake_chance(max(state.bladder, state.bowel)) * dt
        if chance > 0 and roller.random() < chance:
            state.urge_wake = True
    if not getattr(state, "urge_wake", False):
        for field, label in (("bladder", "尿"), ("bowel", "便")):
            chance = excretion_accident_chance(float(getattr(state, field, 0.0))) * dt
            if chance > 0 and roller.random() < chance:
                setattr(state, field, 0.0)
                accidents.append(label)
    if accidents:
        mood_before = float(state.mood)
        state.mood = _clamp(float(state.mood) - 0.12)
        state.stress = _clamp(float(state.stress) + 0.08)
        record_mood_delta(state, now, mood_before, "accident", "没憋住，弄脏了")
    return accidents


def _build_notes(state: Any, old: dict[str, float], accidents: list[str]) -> list[str]:
    notes: list[str] = []
    if old["satiety"] >= 0.3 and state.satiety < 0.3:
        notes.append("肚子饿了，心情开始受点影响")
    if old["satiety"] >= 0.15 and state.satiety < 0.15:
        notes.append("饿得有点发慌，行动会受阻")
    if old["stress"] < 0.7 <= state.stress:
        notes.append("压力上来了，有点烦")
    for label, old_value, new_value in (("尿意", old["bladder"], state.bladder),
                                        ("便意", old["bowel"], state.bowel)):
        if old_value < 0.6 <= new_value:
            notes.append(f"{label}有感觉了")
        if old_value < 0.8 <= new_value:
            notes.append(f"{label}明显，该找机会去厕所")
        if old_value < 1.0 <= new_value:
            notes.append(f"{label}很急，最好尽快解决（上课/会议先请假）")
        if old_value < 1.1 <= new_value:
            notes.append("憋得很难受，坐立不安")
    if old["irritation"] < 0.3 <= state.bowel_irritation:
        notes.append("肚子有点闹，便意会来得更急")
    if old["hydration"] >= 0.6 > state.hydration:
        notes.append("口渴了，想喝点水")
    if old["hydration"] >= 0.3 > state.hydration:
        notes.append("缺水明显，干得有点难受")
    if old["hydration"] >= 0.15 > state.hydration:
        notes.append("干巴得厉害，得赶紧补水")
    if old["hydration"] < 1.0 <= state.hydration:
        notes.append("喝饱了，水分充足")
    if old["hydration"] < 1.1 <= state.hydration:
        notes.append("喝得有点多，肚子发胀")
    if old["dehydration"] < 0.3 <= state.dehydration:
        notes.append("有点脱水，会觉得累、口渴")
    if old["dehydration"] < 0.5 <= state.dehydration:
        notes.append("脱水更明显了，健康会受影响")
    for label in accidents:
        notes.append(f"没憋住（{label}），弄脏了，得赶紧收拾")
    return notes


def apply_time_drift(state: Any, now: float,
                     scene_effects: dict[str, Any] | None = None,
                     rng: Any = None) -> dict[str, Any] | None:
    """至少隔 10 分钟才结算一次；返回变化摘要，无变化返回 None。"""
    last = float(getattr(state, "last_needs_update", 0.0) or 0.0)
    if last <= 0.0:
        state.last_needs_update = now
        return None
    dt_sec = now - last
    if dt_sec < 600:
        return None
    dt = min(dt_sec / 3600.0, 12.0)
    asleep = getattr(state.sleep, "stage", "awake") != "awake"
    old = {"satiety": float(state.satiety), "stress": float(state.stress),
           "bladder": float(getattr(state, "bladder", 0.0) or 0.0),
           "bowel": float(getattr(state, "bowel", 0.0) or 0.0),
           "irritation": float(getattr(state, "bowel_irritation", 0.0) or 0.0),
            "hydration": float(getattr(state, "hydration", 1.0)),
            "dehydration": float(getattr(state, "dehydration", 0.0) or 0.0)}
    ensure_nutrition_reserves(state)
    old_reserves = dict(state.nutrition_reserves)
    drift_nutrition_reserves(state, dt)
    _standard_drift(state, dt, asleep)
    hormone_drift(state, now, dt, asleep)
    fitness_decay(state, now, dt)
    scene_applied = _scene_effect_drift(state, dt, scene_effects)
    target = _clamp(_mood_target(state) + hormone_mood_bonus(state))
    mood_before = float(state.mood)
    state.mood = _clamp(state.mood + (target - state.mood) * min(1.0, dt) * 0.35)
    record_mood_delta(state, now, mood_before, "needs_drift", f"需求漂移→目标{target:.2f}")
    accidents = _excretion_phase(state, dt, asleep, rng, now)
    state.last_needs_update = now
    notes = _build_notes(state, old, accidents)
    notes += deficiency_crossing_notes(old_reserves, state.nutrition_reserves)
    for text in notes:
        state.events.append({"ts": now, "kind": "needs_event", "text": text})
        state.day_buffer.append({"ts": now, "text": text})
    return {"dt_hours": round(dt, 3), "satiety": state.satiety, "stress": state.stress,
            "energy": state.energy, "health": state.health, "mood": state.mood,
            "bladder": state.bladder, "bowel": state.bowel,
            "bowel_irritation": state.bowel_irritation,
            "urge_wake": bool(getattr(state, "urge_wake", False)),
            "hydration": state.hydration, "dehydration": state.dehydration,
            "nutrition_effects": nutrition_effects(state.nutrition_reserves),
            "accidents": accidents, "notes": notes, "scene_applied": scene_applied}
