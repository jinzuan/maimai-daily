"""生理软模拟：心率/HRV/呼吸/心电摘要/消化/眼疲劳/脑区发育；不是医疗检测。"""
from __future__ import annotations

import math
from typing import Any

from .hormones import ensure_hormones

# 0 = 不疲劳，1 = 极疲劳。旧版这些值是「发育/能力」(.88/.92)，
# 由 brain_fatigue_schema<2 时迁移为 1-old；新默认是低疲劳基线。
BRAIN_DEFAULTS = {
    "prefrontal": ("前额叶（计划/自控）", 0.16),
    "limbic": ("边缘系统（情绪）", 0.12),
    "reward": ("奖赏回路", 0.12),
    "memory": ("海马（记忆提取）", 0.14),
    "visual": ("视皮层（视觉）", 0.16),
    "language": ("语言区", 0.15),
}


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, round(float(value), 2)))


def ensure_brain(state: Any) -> dict[str, float]:
    regions = getattr(state, "brain_regions", None)
    if not isinstance(regions, dict):
        regions = {}
        state.brain_regions = regions
    try:
        schema = int(getattr(state, "brain_fatigue_schema", 2) or 0)
    except (TypeError, ValueError):
        schema = 0
    if schema < 2:
        # 旧「发育/能力」语义 → 疲劳：高发育=低疲劳。不直接把 .9 当疲劳源。
        for key, (_, default) in BRAIN_DEFAULTS.items():
            old = regions.get(key)
            try:
                old_value = float(old) if old is not None else None
            except (TypeError, ValueError):
                old_value = None
            if old_value is None or old_value <= 0.05:
                regions[key] = default
            else:
                regions[key] = _clamp(1.0 - old_value, 0.0, 1.0)
        try:
            state.brain_fatigue_schema = 2
        except (AttributeError, TypeError):
            pass
    for key, (_, default) in BRAIN_DEFAULTS.items():
        try:
            regions[key] = _clamp(regions.get(key, default), 0.0, 1.0)
        except (TypeError, ValueError):
            regions[key] = default
    return regions


def _kind(state: Any) -> str:
    return str(getattr(getattr(state, "activity", None), "kind", "") or "")


def _sleeping(state: Any) -> bool:
    sleep = getattr(state, "sleep", None)
    return str(getattr(sleep, "stage", "awake")) != "awake"


def heart_rate_bpm(state: Any) -> float:
    h = ensure_hormones(state)
    sleeping = _sleeping(state)
    activity = bool(getattr(state, "activity", None))
    kind = _kind(state)
    bpm = 68.0 + (h["adrenaline"] - 0.2) * 28.0 + (h["noradrenaline"] - 0.45) * 18.0
    bpm += max(0.0, float(state.stress) - 0.3) * 15.0 - float(state.endurance) * 8.0
    if kind == "exercise":
        bpm += 35.0
    elif activity:
        bpm += 6.0
    if sleeping:
        bpm -= 8.0
    core = (getattr(state, "env_adaptation", None) or {}).get("core_temp_c")
    if core is not None:
        try:
            bpm += max(-15.0, min(25.0, (float(core) - 36.6) * 5.0))
        except (TypeError, ValueError):
            pass
    caffeine = float((getattr(state, "nutrition_today", {}) or {}).get("caffeine_mg", 0) or 0)
    bpm += min(20.0, caffeine / 200.0 * 8.0)
    return _clamp(bpm, 45.0, 170.0)


def hrv_ms(state: Any) -> float:
    h = ensure_hormones(state)
    value = 55.0 + float(state.endurance) * 25.0 - float(state.stress) * 18.0
    value -= max(0.0, h["cortisol"] - 0.5) * 20.0
    if _sleeping(state):
        value += 5.0
    return _clamp(value, 15.0, 120.0)


def respiratory_rate(state: Any) -> float:
    h = ensure_hormones(state)
    sleeping = _sleeping(state)
    kind = _kind(state)
    value = (14.0 + (h["adrenaline"] - 0.2) * 4.0 + max(0.0, float(state.stress) - 0.4) * 5.0
             - float(state.endurance) * 2.0)
    if kind == "exercise":
        value += 6.0
    elif getattr(state, "activity", None):
        value += 1.0
    if sleeping:
        value -= 2.0
    return _clamp(value, 8.0, 35.0)


def _sympathetic(state: Any) -> float:
    h = ensure_hormones(state)
    return max(0.0, min(1.0, 0.50 * (h["adrenaline"] - 0.2) / 0.8
                         + 0.30 * (h["noradrenaline"] - 0.45) / 0.55
                         + 0.20 * max(0.0, float(state.stress) - 0.4)))


def blood_pressure(state: Any) -> dict[str, int]:
    """血管软模拟（mmHg）：参考一般成人 <120/<80，仅观察层使用。"""
    sym = _sympathetic(state)
    bpm = heart_rate_bpm(state)
    stress = max(0.0, float(state.stress) - 0.5)
    dehyd = max(0.0, float(getattr(state, "dehydration", 0.0)) - 0.4)
    systolic = 111.0 + 9.0 * sym + 3.0 * stress + 0.15 * max(0.0, bpm - 68.0) - 4.0 * dehyd
    diastolic = 70.0 + 5.0 * sym + 2.0 * stress + 0.05 * max(0.0, bpm - 68.0) - 2.0 * dehyd
    if _sleeping(state):
        systolic -= 4.0
        diastolic -= 2.0
    systolic = int(round(max(90.0, min(160.0, systolic))))
    diastolic = int(round(max(55.0, min(100.0, diastolic))))
    return {"blood_pressure_systolic": systolic,
            "blood_pressure_diastolic": diastolic,
            "mean_arterial_pressure": int(round((systolic + 2 * diastolic) / 3.0))}


def body_temperature_c(state: Any) -> float:
    """体温软模拟 °C，36.55 基线；参考一般成人约 36.5–37.3，不是体温计。"""
    core = (getattr(state, "env_adaptation", None) or {}).get("core_temp_c")
    if core is not None:
        try:
            return round(max(25.0, min(42.5, float(core))), 1)
        except (TypeError, ValueError):
            pass
    value = 36.55 + 0.2 * _sympathetic(state)
    if getattr(state, "activity", None):
        value += 0.1
        if _kind(state) == "exercise":
            value += 0.15
    value += 0.04 * max(0.0, float(state.stress) - 0.5)
    if _sleeping(state):
        value -= 0.1
    return round(max(35.5, min(38.5, value)), 1)


def oxygen_saturation_percent(state: Any) -> float:
    """SpO2 软模拟 %；正常一般 95–100，仅趋势点，不提供医疗判断。"""
    value = 98.0 + 0.5 * _sympathetic(state)
    value -= 0.7 * max(0.0, float(state.stress) - 0.5)
    value -= 0.8 * max(0.0, float(getattr(state, "dehydration", 0.0)) - 0.4)
    return round(max(92.0, min(100.0, value)), 1)


def ecg_features(state: Any) -> dict[str, Any]:
    bpm = heart_rate_bpm(state)
    sympathetic = _sympathetic(state)
    rr_ms = round(60000.0 / max(1.0, bpm))
    dehyd = max(0.0, float(getattr(state, "dehydration", 0.0)) - 0.3)
    pr_ms = _clamp(160.0 - 18.0 * sympathetic + 30.0 * dehyd, 110.0, 220.0)
    qrs_ms = _clamp(90.0 + 6.0 * max(0.0, float(state.stress) - 0.5) + 18.0 * dehyd, 70.0, 140.0)
    qtc_ms = _clamp(405.0 + 12.0 * (float(state.stress) - 0.4)
                    - 10.0 * (float(state.endurance) - 0.3) + 30.0 * dehyd, 340.0, 480.0)
    qt_ms = _clamp(qtc_ms * math.sqrt(rr_ms / 1000.0), 260.0, 500.0)
    return {"rr_ms": rr_ms, "pr_ms": round(pr_ms), "qrs_ms": round(qrs_ms),
            "qt_ms": round(qt_ms), "qtc_ms": round(qtc_ms),
            "p_amp_mv": round(_clamp(0.11 + 0.03 * (1.0 - sympathetic), 0.05, 0.25), 2),
            "r_amp_mv": round(_clamp(0.95 + 0.15 * sympathetic - 0.10 * dehyd, 0.4, 1.8), 2),
            "st_deviation_mv": round(_clamp(-0.04 * max(0.0, dehyd - 0.2), -0.1, 0.1), 2)}


def vitals_summary(state: Any, now: float | None = None) -> dict[str, Any]:
    bpm = heart_rate_bpm(state)
    hrv = hrv_ms(state)
    rr = respiratory_rate(state)
    regions = ensure_brain(state)
    brain = [{"id": key, "name": BRAIN_DEFAULTS[key][0], "value": regions[key],
              "percent": round(regions[key] * 100)} for key in BRAIN_DEFAULTS]
    ecg = {"rhythm": "regular_simulated", "rate_bpm": bpm, "hrv_ms": hrv,
           "note": "心率/HRV + P/PR/QRS/QT/QTc/振幅/ST 的软模拟，不是心电图采集或诊断"}
    ecg.update(ecg_features(state))
    bp = blood_pressure(state)
    from maimai_daily.injury import pain_band, pain_level
    import time
    pain = pain_level(state, float(now) if now is not None else time.time())
    return {"heart_rate_bpm": bpm, "hrv_ms": hrv, "respiratory_rate": rr,
            "ecg": ecg, **bp, "body_temp_c": body_temperature_c(state),
            "oxygen_saturation_percent": oxygen_saturation_percent(state),
            "vision": round(float(getattr(state, "vision", 1.0)), 2),
            "eye_strain": round(float(getattr(state, "eye_strain", 0.0)), 3),
            "brain_regions": brain, "pain": pain, "pain_band": pain_band(pain),
            "note": "生活软模拟，不是体检/影像/心电诊断。"}


def digestion_summary(state: Any) -> dict[str, Any]:
    fullness = float(getattr(state, "stomach_fullness", 0.0) or 0.0)
    comfort = float(getattr(state, "digestive_comfort", 0.8) or 0.0)
    return {"stomach_fullness": round(fullness, 3),
            "stomach_fullness_percent": round(fullness * 100),
            "comfort": round(comfort, 3), "comfort_percent": round(comfort * 100),
            "bowel_irritation": round(float(getattr(state, "bowel_irritation", 0.0)), 3),
            "note": "消化系统软模拟，不是医学检查"}
