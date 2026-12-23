"""v0.74 简化人体热平衡：met + 衣物 clo + 气温/风/湿 → 核心体温变化。

这是生活软模拟，不是医疗诊断、也不是 PMV/ISO 7730 的完整实现。
依据见 docs/THERMOREGULATION_v0.74.md（NHS/BMJ 低体温分级、NWS风寒、
ISO 7730/9920 的代谢和衣物热阻、USARIEM 的多环境因子）。
"""
from __future__ import annotations

import math
from typing import Any

CLO_M2_K_PER_W = 0.155
TISSUE_R = 0.08
H_RADIATION = 4.7
BODY_MASS_KG = 60.0
BODY_SURFACE_M2 = 1.75
BODY_HEAT_CAPACITY = 3470.0
RESTING_MET_W_M2 = 58.2
BASE_CLO = 0.4
SWEAT_MAX_W = 400.0


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _number(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def clothing_clo(worn: Any) -> float:
    """world's warmth（0–1/件）→ 大约的 clo；没穿外层也有基础室内衣物 0.4clo。"""
    insulation = 0.0
    if isinstance(worn, (list, tuple)):
        for item in worn:
            attrs = item.get("attrs") if isinstance(item, dict) else None
            if not isinstance(attrs, dict):
                continue
            insulation += max(0.0, min(2.0, _number(attrs.get("warmth"), 0.3)))
    return round(_clamp(BASE_CLO + 0.8 * min(2.0, insulation), BASE_CLO, 2.4), 2)


def estimate_air_speed(*, exposure: str, env: dict[str, Any] | None = None,
                       wind_kmh: float = 0.0, wind_channel_factor: float = 1.0) -> float:
    """风速(m/s)代理：室外/半露天用天气风，室内用开窗后的ACH估计微风。"""
    env = env or {}
    channel = _clamp(_number(wind_channel_factor, 1.0), 0.5, 2.5)
    if exposure in ("outdoor", "semi_open"):
        expose = 1.0 if exposure == "outdoor" else 0.35
        speed = _number(wind_kmh, 0.0) / 3.6 * expose * channel
        return round(_clamp(0.05 + max(0.0, speed), 0.05, 5.0), 2)
    ach = _number(env.get("ach_effective"), _number(env.get("ach"), 0.4) or 0.4)
    return round(_clamp(0.05 + 0.08 * max(0.0, ach - 0.4), 0.05, 3.0), 2)


def thermal_stage(core_c: float) -> str:
    """按公开低体温/高热分级做粗档，仅用于体感/软模拟。"""
    if core_c < 28.0:
        return "severe_hypothermia"
    if core_c < 32.0:
        return "moderate_hypothermia"
    if core_c < 35.0:
        return "mild_hypothermia"
    if core_c < 36.0:
        return "cold"
    if core_c >= 40.0:
        return "severe_heat"
    if core_c >= 38.0:
        return "heat_strain"
    if core_c >= 37.5:
        return "warm"
    return "normal"


def step_core_temperature(core_c: float, *, ambient_c: float, humidity: float = 50.0,
                          air_speed_mps: float = 0.05, clothing_clo: float = 0.7,
                          hours: float = 0.1, mass_kg: float = BODY_MASS_KG,
                          surface_m2: float = BODY_SURFACE_M2) -> dict[str, float]:
    """一阶人体热平衡；返回新的核心体温和各项热流（W，正=散热）。

    模型保守近似：resting met ~1met；衣物=0.155*clo；对流 hc=3.5+5.2v；
    辐射4.7；基础蒸发15%代谢；冷时发抖最多+0.5met；<35/32℃发抖能力减半/归零；
    体温>36.8℃开始出汗（湿度降低蒸发效率，最大400W）。
    """
    core = _clamp(_number(core_c, 36.6), 25.0, 42.5)
    ambient = _number(ambient_c, 22.0)
    v = _clamp(_number(air_speed_mps, 0.05), 0.05, 5.0)
    hc = 3.5 + 5.2 * v
    r_air = 1.0 / (hc + H_RADIATION)
    r_total = max(0.05, TISSUE_R + CLO_M2_K_PER_W * max(0.0, clothing_clo) + r_air)
    m = RESTING_MET_W_M2 * surface_m2
    evap_base = 0.15 * m
    evap_eff = _clamp(1.0 - 0.75 * _clamp(_number(humidity, 50.0), 0.0, 100.0) / 100.0,
                      0.1, 1.0)
    dt_h = _clamp(_number(hours, 0.1), 0.0, 12.0)
    steps = max(1, math.ceil(dt_h / 0.1))
    sub = dt_h / steps
    dry = shiver = sweat = net = 0.0
    for _ in range(steps):
        dry = (core - ambient) * surface_m2 / r_total
        deficit = dry + evap_base - m
        if core >= 35.0:
            shiver_cap = 0.5 * m
        elif core >= 32.0:
            shiver_cap = 0.25 * m
        else:
            shiver_cap = 0.0
        shiver = max(0.0, min(shiver_cap, deficit)) if deficit > 0 else 0.0
        sweat_drive = _clamp((core - 36.8) / 1.4, 0.0, 1.0)
        sweat = SWEAT_MAX_W * sweat_drive * evap_eff
        net = m + shiver - dry - evap_base - sweat
        core = _clamp(core + net * 3600.0 * sub / (mass_kg * BODY_HEAT_CAPACITY),
                      25.0, 42.5)
    return {"core_temp_c": round(core, 3), "stage": thermal_stage(core),
            "metabolic_w": round(m, 1), "shivering_w": round(shiver, 1),
            "sweat_loss_w": round(sweat, 1), "dry_loss_w": round(dry, 1),
            "air_speed_mps": round(v, 2), "clothing_clo": round(clothing_clo, 2),
            "net_heat_w": round(net, 1)}
