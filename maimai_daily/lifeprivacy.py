"""麦麦端 life_status 可见字段白名单；内部激素/体征/营养等只给观察层。"""
from __future__ import annotations

from typing import Any

VISIBLE_STATUS_KEYS = (
    "date", "phase", "sleep_stage", "sleep_kind", "sleepiness", "sleepiness_state",
    "last_dream", "energy", "mood", "social_battery", "satiety",
    "satiety_percent", "satiety_state", "activity_blocked", "satiety_max", "satiety_buff",
    "bladder", "bladder_percent", "bowel", "bowel_percent", "bladder_state", "bowel_state",
    "bowel_irritation", "excretion_max", "excretion_buff", "hydration", "hydration_percent",
    "hydration_state", "hydration_buff", "dehydration", "dehydration_percent",
    "dehydration_state", "diarrhea_count", "money", "health", "stress", "weight", "height_cm",
    "activity", "plans", "open_commitments", "pending_next_thought", "schedule_today",
    "schedule_count", "sleep_log_count", "sleep_regularity", "last_sleep", "cognition",
    "nutrition_feelings",
)
HIDDEN_DETAIL_KEYS = (
    "hormones", "fitness", "nutrition", "glycemic_load_today", "blood_glucose",
    "satiety_decay_hours", "vitals", "digestion",
)


def visible_life_status(status: Any) -> dict[str, Any]:
    """白名单拷贝，避免新加的身体内部字段无意泄漏到 life_status。"""
    if not isinstance(status, dict):
        return {}
    return {key: status[key] for key in VISIBLE_STATUS_KEYS if key in status}
