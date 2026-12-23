"""可编辑世界规则书：模型可调算法参数/初始值/上下限，硬护栏由程序守（无 eval/递归）。"""
from __future__ import annotations

import copy
import math
from typing import Any

DEFAULT_RULES: dict[str, Any] = {
    "ambient": {"month_base_temp": [-3, 1, 7, 14, 20, 25, 27, 26, 21, 14, 6, 0],
                "diurnal_amplitude": 4.5, "diurnal_peak_hour": 15,
                "indoor_target_c": 22.0, "indoor_mix": 0.2, "semi_open_mix": 0.5,
                "indoor_humidity_target": 50.0, "indoor_humidity_mix": 0.2,
                "semi_open_humidity_mix": 0.5, "outdoor_humidity_default": 55.0},
    "exposure_factor": {"indoor": 0.0, "semi_open": 0.3, "outdoor": 1.0},
    "weather": {"forecast_temp_error_c": 1.5, "forecast_probability_error": 0.1},
    "wet": {"rain_rate": 0.25, "rain_factor": 0.5, "snow_factor": 0.35,
            "dust_hygiene": 0.05, "dust_cleanliness": 0.08},
    "dry": {"indoor_rate": 0.25, "outdoor_base": 0.3, "semi_open_factor": 0.5,
            "temp_offset": 10.0, "temp_span": 25.0, "temp_min": 0.3, "temp_max": 2.0,
            "hum_base": 1.2, "hum_span": 100.0, "hum_min": 0.2, "hum_max": 1.2},
    "wear": {"durability_per_hour": 0.0006, "cleanliness_per_hour": 0.003,
             "initial_durability": 1.0, "initial_cleanliness": 1.0},
    "comfort": {"base": 0.5, "hygiene_weight": 0.35, "wet_weight": 0.45,
                "quality_weight": 0.15},
    "body_temp": {"normal": 36.6, "cold_below": 18.0, "hot_above": 29.0,
                  "cold_rate": 0.01, "hot_rate": 0.008, "warmth_role": 0.6,
                  "indoor_recovery": 0.25, "min": 25.0, "max": 42.5},
    "avatar": {"initial_hygiene": 0.8, "initial_body_temp_c": 36.6,
               "initial_comfort": 0.7},
    "tick": {"max_hours": 12.0, "hygiene_decay_per_hour": 0.005},
    "costs": {"dryer_fee": 2.0},
    "social": {"social_battery_per_interact": 0.01, "mood_per_interact": 0.005},
}

BOUNDS: dict[str, tuple[float, float]] = {
    "ambient.diurnal_amplitude": (0, 12), "ambient.diurnal_peak_hour": (0, 23),
    "ambient.indoor_target_c": (5, 35), "ambient.indoor_mix": (0, 1),
    "ambient.semi_open_mix": (0, 1),
    "ambient.indoor_humidity_target": (0, 100), "ambient.indoor_humidity_mix": (0, 1),
    "ambient.semi_open_humidity_mix": (0, 1), "ambient.outdoor_humidity_default": (0, 100),
    "exposure_factor.indoor": (0, 1), "exposure_factor.semi_open": (0, 1),
    "exposure_factor.outdoor": (0, 1),
    "weather.forecast_temp_error_c": (0, 20), "weather.forecast_probability_error": (0, 1),
    "wet.rain_rate": (0, 2), "wet.rain_factor": (0, 1), "wet.snow_factor": (0, 1),
    "wet.dust_hygiene": (0, 0.5), "wet.dust_cleanliness": (0, 0.5),
    "dry.indoor_rate": (0, 2), "dry.outdoor_base": (0, 2), "dry.semi_open_factor": (0, 1),
    "dry.temp_offset": (-50, 50), "dry.temp_span": (1, 100),
    "dry.temp_min": (0.05, 5), "dry.temp_max": (0.05, 5),
    "dry.hum_base": (0.1, 2), "dry.hum_span": (1, 200),
    "dry.hum_min": (0.05, 5), "dry.hum_max": (0.05, 5),
    "wear.durability_per_hour": (0, 0.05), "wear.cleanliness_per_hour": (0, 0.05),
    "wear.initial_durability": (0, 1), "wear.initial_cleanliness": (0, 1),
    "comfort.base": (0, 1), "comfort.hygiene_weight": (0, 1),
    "comfort.wet_weight": (0, 1), "comfort.quality_weight": (0, 1),
    "body_temp.normal": (35, 37.5), "body_temp.cold_below": (0, 30),
    "body_temp.hot_above": (25, 50), "body_temp.cold_rate": (0, 0.1),
    "body_temp.hot_rate": (0, 0.1), "body_temp.warmth_role": (0, 1),
    "body_temp.indoor_recovery": (0, 1), "body_temp.min": (25, 36.5),
    "body_temp.max": (37, 42.5),
    "avatar.initial_hygiene": (0, 1), "avatar.initial_body_temp_c": (34, 40),
    "avatar.initial_comfort": (0, 1),
    "tick.max_hours": (0.25, 48), "tick.hygiene_decay_per_hour": (0, 0.05),
    "costs.dryer_fee": (0, 50),
    "social.social_battery_per_interact": (-0.05, 0.05),
    "social.mood_per_interact": (-0.05, 0.05),
}


def _merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = copy.deepcopy(value)
    return base


def _finite_number(value: Any) -> bool:
    return (type(value) in (int, float)) and math.isfinite(float(value))


class WorldRulesMixin:
    def get_rules(self) -> dict[str, Any]:
        rules = copy.deepcopy(DEFAULT_RULES)
        saved = self.data.get("rules")
        if isinstance(saved, dict):
            _merge(rules, saved)
        return rules

    def set_rules(self, changes: dict[str, Any], now: float = 0.0) -> dict[str, Any]:
        if not isinstance(changes, dict) or not changes:
            raise ValueError("empty_rules")
        rules = self.get_rules()
        for section, values in changes.items():
            if section not in DEFAULT_RULES or not isinstance(values, dict):
                raise ValueError("unknown_rules_section")
            for key, value in values.items():
                if key not in DEFAULT_RULES[section]:
                    raise ValueError("unknown_rule_key")
                default = DEFAULT_RULES[section][key]
                if isinstance(default, list):
                    if not isinstance(value, list) or len(value) != 12 or not all(
                            _finite_number(v) and -60 <= float(v) <= 60 for v in value):
                        raise ValueError("bad_month_base_temp")
                    rules[section][key] = [float(v) for v in value]
                    continue
                if not _finite_number(value):
                    raise ValueError("bad_rule_number")
                low, high = BOUNDS[f"{section}.{key}"]
                if not low <= float(value) <= high:
                    raise ValueError("rule_out_of_bounds")
                if type(default) is int and type(value) is not int:
                    raise ValueError("bad_rule_type")
                rules[section][key] = value
        self.data["rules"] = rules
        self.data["rules_updated_at"] = now
        return rules
