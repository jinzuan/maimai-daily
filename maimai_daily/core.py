"""生活线核心状态机（纯标准库，无模型调用）。"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
import json
import random
from pathlib import Path
from typing import Any

from .hormones import bump_hormones, dopamine_reward_delta
from .fitness import record_workout
from .cognition import cognitive_failure_chance, cognitive_status
from .nutrition import boost_nutrition_reserves
from .mood_reasons import record_mood_delta
from .sleep_system import (
    DOZE_FORCED_ENERGY, DOZE_ENERGY, DOZE_MINUTES, DREAM_CHANCE,
    auto_kind, auto_minutes, classify_sleep_kind, make_dream, stage_duration,
    stage_for, stage_index_for_stage,
)


class SleepStage(str, Enum):
    AWAKE = "awake"
    DOZING = "dozing"
    LIGHT = "light_sleep"
    DEEP = "deep_sleep"
    REM = "rem_sleep"


@dataclass
class PlanItem:
    text: str
    priority: int = 1
    done: bool = False
    optional: bool = True


@dataclass
class Activity:
    text: str
    started_at: float
    expected_minutes: int
    interruptibility: float = 0.5  # 0 很专注，1 随时可打断
    kind: str = "general"
    intensity: float = 0.5  # 0 很轻，1 很猛；只用于软化感受与记录
    settled_ratio: float = 0.0  # 持续结算已经按比例入账的进度（0..1）


# 完成活动时的额外代价/收益（基础精力/心情变化另算）。
ACTIVITY_EFFECTS: dict[str, dict[str, float]] = {
    "exercise": {"energy": -0.10, "stress": -0.08, "health": 0.015, "mood": 0.02, "weight": -0.04},
    "work": {"energy": -0.08, "stress": 0.02, "money": 30.0},
    "study": {"energy": -0.025, "stress": 0.01, "mood": 0.01},
    "create": {"energy": -0.04, "mood": 0.04, "share_urge": 0.05},
    "chill": {"energy": -0.01, "stress": -0.04, "mood": 0.02},
    "general": {},
}
ACTIVITY_ACCRUAL_FIELDS = ("energy", "mood", "stress", "health", "share_urge")

SATIETY_FULL = 1.0
SATIETY_UNCOMFORTABLE = 1.1
SATIETY_MAX = 1.2
SATIETY_HUNGRY = 0.3
SATIETY_VERY_HUNGRY = 0.15
SATIETY_BUFFS: dict[str, dict[str, Any]] = {
    "very_hungry": {"label": "很饿", "energy_drain_multiplier": 1.25,
                    "mood_target_bonus": -0.05, "activity_blocked": True},
    "hungry": {"label": "有点饿", "energy_drain_multiplier": 1.10,
               "mood_target_bonus": -0.02},
    "normal": {"label": "正常"},
    "comfortable": {"label": "舒适", "energy_drain_multiplier": 0.85,
                    "mood_target_bonus": 0.03},
    "full": {"label": "有点撑", "energy_drain_multiplier": 1.10,
             "mood_target_bonus": -0.02},
    "uncomfortable": {"label": "撑得难受", "energy_drain_multiplier": 1.20,
                      "mood_target_bonus": -0.06, "activity_blocked": True},
}
EXCRETION_MAX = 1.2
# 上大厕时若膀胱已有一定尿意（≥30%），会顺带一起排尿。
DEFECATE_URINATION_THRESHOLD = 0.3
# 小便时若便意已到 90%，会顺带一起排便。
URINATE_DEFECATION_THRESHOLD = 0.9
HYDRATION_MAX = 1.2
HYDRATION_BUFFS: dict[str, dict[str, Any]] = {
    "very_low": {"label": "干巴得难受", "mood_target_bonus": -0.10,
                 "energy_drain_multiplier": 1.15},
    "low": {"label": "缺水", "mood_target_bonus": -0.06,
            "energy_drain_multiplier": 1.08},
    "thirsty": {"label": "口渴", "mood_target_bonus": -0.02,
                "energy_drain_multiplier": 1.02},
    "normal": {"label": "正常", "mood_target_bonus": 0.0,
               "energy_drain_multiplier": 1.0},
    "full": {"label": "喝饱了", "mood_target_bonus": 0.0,
             "energy_drain_multiplier": 1.0},
    "over": {"label": "喝多了", "mood_target_bonus": -0.03,
             "energy_drain_multiplier": 1.0},
}
EXCRETION_BUFFS: dict[str, dict[str, Any]] = {
    "normal": {"label": "正常", "mood_target_bonus": 0.0,
               "energy_drain_multiplier": 1.0},
    "notice": {"label": "有点想上厕所", "mood_target_bonus": 0.0,
               "energy_drain_multiplier": 1.0},
    "urgent": {"label": "尿意/便意明显", "mood_target_bonus": -0.02,
               "energy_drain_multiplier": 1.02},
    "very_urgent": {"label": "很急，尽快找厕所（上课要请假）", "mood_target_bonus": -0.05,
                    "energy_drain_multiplier": 1.05},
    "critical": {"label": "憋得难受，坐立不安", "mood_target_bonus": -0.10,
                 "energy_drain_multiplier": 1.10},
}


@dataclass
class Commitment:
    text: str
    source: str
    estimated_minutes: int
    created_at: float
    status: str = "accepted"  # accepted / declined / done
    follow_up_at: float | None = None
    follow_up_topic: str = ""
    follow_up_notified_at: float | None = None
    follow_up_done_at: float | None = None


@dataclass
class SleepState:
    stage: str = SleepStage.AWAKE.value
    started_at: float | None = None
    expected_wake_at: float | None = None
    quality: float = 0.7
    kind: str = "night"
    stage_index: int = 0
    stage_until: float | None = None
    cycle: int = 0
    rem_count: int = 0
    last_recovery_at: float | None = None
    recovery_credited_seconds: float = 0.0


@dataclass
class LifeState:
    date: str
    schema_version: int = 2
    phase: str = "awake"
    sleep: SleepState = field(default_factory=SleepState)
    plans: list[PlanItem] = field(default_factory=list)
    schedule: list[dict[str, Any]] = field(default_factory=list)
    obligations: list[dict[str, Any]] = field(default_factory=list)
    courses: list[dict[str, Any]] = field(default_factory=list)
    course_progress: dict[str, Any] = field(default_factory=dict)
    sleep_log: list[dict[str, Any]] = field(default_factory=list)
    last_dream: dict[str, Any] | None = None
    dream_count: int = 0
    last_wake_at: float = 0.0
    activity: Activity | None = None
    commitments: list[Commitment] = field(default_factory=list)
    energy: float = 0.7
    mood: float = 0.6
    social_battery: float = 0.6
    share_urge: float = 0.35
    satiety: float = 1.0
    money: float = 100.0
    health: float = 0.8
    injuries: list[dict[str, Any]] = field(default_factory=list)
    stress: float = 0.25
    bladder: float = 0.0
    bowel: float = 0.0
    bowel_irritation: float = 0.0
    urge_wake: bool = False
    hydration: float = 1.0
    dehydration: float = 0.0
    diarrhea_count: int = 0
    hormones: dict[str, float] = field(default_factory=dict)
    strength: float = 0.30
    endurance: float = 0.30
    body_fat: float = 0.25
    last_exercise_at: float = 0.0
    exercise_log: list[dict[str, Any]] = field(default_factory=list)
    nutrition_date: str = ""
    nutrition_today: dict[str, float] = field(default_factory=dict)
    nutrition_reserves: dict[str, float] = field(default_factory=dict)
    glycemic_load_today: float = 0.0
    blood_glucose: float = 5.0
    satiety_decay_hours: float = 8.0
    stomach_fullness: float = 0.0
    digestive_comfort: float = 0.8
    eye_strain: float = 0.0
    vision: float = 1.0
    brain_regions: dict[str, float] = field(default_factory=dict)
    brain_fatigue_schema: int = 2  # v0.18: brain_regions 0=不疲劳..1=极疲劳；旧值迁移
    weight: float = 45.0
    height_cm: float = 0.0  # 已定常数，不参与变化；0 表示还没配置
    last_life_nudge_at: float = 0.0
    life_nudge_day: str = ""
    life_nudge_count: int = 0
    last_summary_nudge_day: str = ""
    last_memory_nudge_day: str = ""
    last_share_nudge_at: float = 0.0
    last_share_event: dict[str, Any] | None = None
    last_share_qzone_at: float = 0.0
    share_qzone_day: str = ""
    share_qzone_count: int = 0
    recent_qzone_texts: list[str] = field(default_factory=list)
    group_share_day: str = ""
    group_share_count: int = 0
    last_group_share_at: float = 0.0
    last_group_share_message_id: str = ""
    group_share_floor_day: str = ""
    outreach_day: str = ""
    outreach_counts: dict[str, int] = field(default_factory=dict)
    last_outreach_at: float = 0.0
    last_outreach_nudge_at: float = 0.0
    outreach_nudge_day: str = ""
    npc_auto_day: str = ""
    npc_auto_count: int = 0
    last_npc_auto_at: float = 0.0
    longterm_day: str = ""
    longterm_age_years: float = 0.0
    chronic_risk: dict[str, float] = field(default_factory=dict)
    outreach_nudge_count: int = 0
    outreach_log: list[dict[str, Any]] = field(default_factory=list)
    sleep_catchup: list[dict[str, Any]] = field(default_factory=list)
    sleep_mentions: list[float] = field(default_factory=list)
    sleep_failures: int = 0
    sleep_review_wake_at: float = 0.0
    sleep_review_prompt_at: float = 0.0
    sleep_review_resolved_at: float = 0.0
    mood_reasons: list[dict[str, Any]] = field(default_factory=list)
    env_adaptation: dict[str, float] = field(default_factory=dict)
    env_sensitivity: float = 1.0
    last_needs_update: float = 0.0
    pending_next_thought: bool = False  # 做完一件事后，等模型决定“接下来干嘛”
    day_buffer: list[dict[str, Any]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)


def _clamp(v: float) -> float:
    return max(0.0, min(1.0, round(v, 3)))


def _activity_credit(effect: float, ratio: float) -> float:
    """按总进度计算应计值，避免每次轮询都把不足千分之一的变化舍掉。"""
    return round(effect * ratio, 3)


def _clamp_satiety(v: float) -> float:
    return max(0.0, min(SATIETY_MAX, round(v, 3)))


def _clamp_excretion(v: float) -> float:
    return max(0.0, min(EXCRETION_MAX, round(v, 3)))


def excretion_band(value: float) -> str:
    v = float(value)
    if v >= 1.1:
        return "critical"
    if v >= 1.0:
        return "very_urgent"
    if v >= 0.8:
        return "urgent"
    if v >= 0.6:
        return "notice"
    return "normal"


def excretion_buff(value: float) -> dict[str, Any]:
    return dict(EXCRETION_BUFFS[excretion_band(value)])


def excretion_accident_chance(value: float) -> float:
    v = float(value)
    if v <= 1.15:
        return 0.0
    return round(min(0.5, (v - 1.15) * 6.0), 3)


def excretion_wake_chance(value: float) -> float:
    v = float(value)
    if v <= 0.75:
        return 0.0
    return round(min(0.6, (v - 0.75) * 1.0), 3)


def _clamp_hydration(v: float) -> float:
    return max(0.0, min(HYDRATION_MAX, round(v, 3)))


def hydration_band(value: float) -> str:
    v = float(value)
    if v >= 1.1:
        return "over"
    if v >= 1.0:
        return "full"
    if v < 0.15:
        return "very_low"
    if v < 0.3:
        return "low"
    if v < 0.6:
        return "thirsty"
    return "normal"


def hydration_buff(value: float) -> dict[str, Any]:
    return dict(HYDRATION_BUFFS[hydration_band(value)])


def dehydration_band(value: float) -> str:
    v = float(value)
    if v >= 0.5:
        return "high"
    if v >= 0.3:
        return "moderate"
    return "normal"


def satiety_band(value: float) -> str:
    v = float(value)
    if v > SATIETY_UNCOMFORTABLE:
        return "uncomfortable"
    if v > SATIETY_FULL:
        return "full"
    if v < SATIETY_VERY_HUNGRY:
        return "very_hungry"
    if v < SATIETY_HUNGRY:
        return "hungry"
    if 0.6 <= v < 0.9:
        return "comfortable"
    return "normal"


def satiety_text(value: float) -> str:
    return {"full": "有点撑", "uncomfortable": "撑得难受，行动受阻",
            "hungry": "有点饿", "very_hungry": "很饿，行动受阻",
            "comfortable": "舒适"}.get(
        satiety_band(value), "")


def satiety_buff(value: float) -> dict[str, Any]:
    return dict(SATIETY_BUFFS.get(satiety_band(value), {}))


class LifeEngine:
    """状态变化都由事件驱动；tick 只产生到期提示，不调模型。"""

    def __init__(self, state: LifeState):
        self.state = state

    def add_note(self, now: float, text: str, kind: str = "note") -> None:
        """给当天小记加一条事件（world/生活线维护用）。"""
        self._event(now, kind, text)

    @classmethod
    def load(cls, path: str | Path) -> "LifeEngine":
        from maimai_daily.data_guard import migrate_state_dict
        raw = migrate_state_dict(json.loads(Path(path).read_text(encoding="utf-8")))
        st = LifeState(
            date=raw["date"], phase=raw.get("phase", "awake"),
            sleep=SleepState(**raw.get("sleep", {})),
            plans=[PlanItem(**x) for x in raw.get("plans", [])],
            schedule=raw.get("schedule", []),
            obligations=raw.get("obligations", []), courses=raw.get("courses", []),
            course_progress=raw.get("course_progress", {}),
            sleep_log=raw.get("sleep_log", []),
            last_dream=raw.get("last_dream") or None,
            dream_count=int(raw.get("dream_count") or 0),
            last_wake_at=float(raw.get("last_wake_at") or 0.0),
            activity=Activity(**raw["activity"]) if raw.get("activity") else None,
            commitments=[Commitment(**x) for x in raw.get("commitments", [])],
            energy=raw.get("energy", 0.7), mood=raw.get("mood", 0.6),
            social_battery=raw.get("social_battery", 0.6), share_urge=raw.get("share_urge", 0.35),
            satiety=raw.get("satiety", 1.0), money=raw.get("money", 100.0),
            health=raw.get("health", 0.8), stress=raw.get("stress", 0.25),
            injuries=list(raw.get("injuries") or []),
            bladder=float(raw.get("bladder", 0.0)), bowel=float(raw.get("bowel", 0.0)),
            bowel_irritation=float(raw.get("bowel_irritation", 0.0)),
            urge_wake=bool(raw.get("urge_wake", False)),
            hydration=float(raw.get("hydration", 1.0)),
            dehydration=float(raw.get("dehydration", 0.0)),
            diarrhea_count=int(raw.get("diarrhea_count", 0)),
            hormones=dict(raw.get("hormones") or {}),
            strength=float(raw.get("strength", 0.30)),
            endurance=float(raw.get("endurance", 0.30)),
            body_fat=float(raw.get("body_fat", 0.25)),
            last_exercise_at=float(raw.get("last_exercise_at") or 0.0),
            exercise_log=list(raw.get("exercise_log") or []),
            nutrition_date=str(raw.get("nutrition_date") or ""),
            nutrition_today=dict(raw.get("nutrition_today") or {}),
            nutrition_reserves=dict(raw.get("nutrition_reserves") or {}),
            glycemic_load_today=float(raw.get("glycemic_load_today", 0.0)),
            blood_glucose=float(raw.get("blood_glucose", 5.0)),
            satiety_decay_hours=float(raw.get("satiety_decay_hours", 8.0)),
            stomach_fullness=float(raw.get("stomach_fullness", 0.0)),
            digestive_comfort=float(raw.get("digestive_comfort", 0.8)),
            eye_strain=float(raw.get("eye_strain", 0.0)),
            vision=float(raw.get("vision", 1.0)),
            brain_regions=dict(raw.get("brain_regions") or {}),
            brain_fatigue_schema=int(raw.get("brain_fatigue_schema", 0)),
            weight=raw.get("weight", 45.0), height_cm=raw.get("height_cm", 0.0),
            last_life_nudge_at=float(raw.get("last_life_nudge_at") or 0.0),
            life_nudge_day=str(raw.get("life_nudge_day") or ""),
            life_nudge_count=int(raw.get("life_nudge_count") or 0),
            last_summary_nudge_day=str(raw.get("last_summary_nudge_day") or ""),
            last_memory_nudge_day=str(raw.get("last_memory_nudge_day") or ""),
            last_share_nudge_at=float(raw.get("last_share_nudge_at") or 0.0),
            last_share_event=raw.get("last_share_event") or None,
            last_share_qzone_at=float(raw.get("last_share_qzone_at") or 0.0),
            share_qzone_day=str(raw.get("share_qzone_day") or ""),
            share_qzone_count=int(raw.get("share_qzone_count") or 0),
            recent_qzone_texts=[str(x)[:1000] for x in
                                (raw.get("recent_qzone_texts") or [])][-5:],
            group_share_day=str(raw.get("group_share_day") or ""),
            group_share_count=int(raw.get("group_share_count") or 0),
            last_group_share_at=float(raw.get("last_group_share_at") or 0.0),
            last_group_share_message_id=str(raw.get("last_group_share_message_id") or ""),
            group_share_floor_day=str(raw.get("group_share_floor_day") or ""),
            outreach_day=str(raw.get("outreach_day") or ""),
            outreach_counts={str(k): int(v) for k, v in (raw.get("outreach_counts") or {}).items()},
            last_outreach_at=float(raw.get("last_outreach_at") or 0.0),
            last_outreach_nudge_at=float(raw.get("last_outreach_nudge_at") or 0.0),
            outreach_nudge_day=str(raw.get("outreach_nudge_day") or ""),
            npc_auto_day=str(raw.get("npc_auto_day") or ""),
            npc_auto_count=int(raw.get("npc_auto_count") or 0),
            last_npc_auto_at=float(raw.get("last_npc_auto_at") or 0.0),
            longterm_day=str(raw.get("longterm_day") or ""),
            longterm_age_years=float(raw.get("longterm_age_years") or 0.0),
            chronic_risk={str(k): float(v) for k, v in
                          (raw.get("chronic_risk") or {}).items()},
            outreach_nudge_count=int(raw.get("outreach_nudge_count") or 0),
            outreach_log=list(raw.get("outreach_log") or [])[-200:],
            sleep_catchup=list(raw.get("sleep_catchup") or [])[-30:],
            sleep_mentions=[float(x) for x in (raw.get("sleep_mentions") or [])][-30:],
            sleep_failures=int(raw.get("sleep_failures") or 0),
            sleep_review_wake_at=float(raw.get("sleep_review_wake_at") or 0.0),
            sleep_review_prompt_at=float(raw.get("sleep_review_prompt_at") or 0.0),
            sleep_review_resolved_at=float(raw.get("sleep_review_resolved_at") or 0.0),
            mood_reasons=list(raw.get("mood_reasons") or [])[-60:],
            env_adaptation={str(k): float(v) for k, v in
                            (raw.get("env_adaptation") or {}).items()},
            env_sensitivity=float(raw.get("env_sensitivity") or 1.0),
            last_needs_update=float(raw.get("last_needs_update") or 0.0),
            pending_next_thought=bool(raw.get("pending_next_thought", False)),
            day_buffer=raw.get("day_buffer", []), events=raw.get("events", []),
        )
        st.schema_version = int(raw.get("schema_version", 2))
        return cls(st)

    def save(self, path: str | Path) -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(json.dumps(asdict(self.state), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(p)

    def _event(self, now: float, kind: str, text: str, **extra: Any) -> None:
        item = {"ts": now, "kind": kind, "text": text, **extra}
        self.state.events.append(item)
        self.state.day_buffer.append({"ts": now, "text": text})
        if len(self.state.events) > 500:
            self.state.events = self.state.events[-500:]
        if len(self.state.day_buffer) > 200:
            self.state.day_buffer = self.state.day_buffer[-200:]

    def start_day(self, now: float, date: str, plans: list[str], energy: float | None = None) -> None:
        if self.state.sleep.stage != SleepStage.AWAKE.value:
            raise RuntimeError("先醒来再开始一天")
        self.state.date = date
        self.state.plans = [PlanItem(text=p) for p in plans if p.strip()]
        if energy is not None:
            self.state.energy = _clamp(energy)
        self._event(now, "day_start", f"新的一天，打算：{'、'.join(plans) or '先看看再说'}")

    def start_activity(self, now: float, text: str, expected_minutes: int,
                       interruptibility: float = 0.5, kind: str = "general",
                       intensity: float = 0.5) -> None:
        if self.state.sleep.stage != SleepStage.AWAKE.value:
            raise RuntimeError("睡着时不能开始活动")
        if satiety_buff(self.state.satiety).get("activity_blocked"):
            raise ValueError("too_full" if self.state.satiety > SATIETY_FULL else "too_hungry")
        actual_kind = kind if kind in ACTIVITY_EFFECTS else "general"
        if actual_kind == "exercise":
            bump_hormones(self.state, {"adrenaline": 0.08, "endorphin": 0.06, "dopamine": 0.03})
        elif actual_kind in ("work", "study"):
            bump_hormones(self.state, {"noradrenaline": 0.06})
        elif actual_kind == "create":
            bump_hormones(self.state, {"dopamine": 0.05})
        self.state.activity = Activity(text, now, max(1, expected_minutes),
                                       _clamp(interruptibility), actual_kind, _clamp(intensity))
        self.state.phase = "busy"
        self.state.pending_next_thought = False
        self._event(now, "activity_start", f"开始{text}，预计{expected_minutes}分钟",
                    interruptibility=self.state.activity.interruptibility)

    def settle_activity_progress(self, now: float) -> dict[str, float]:
        """按已过/预计时间把活动体感效果逐段入账；结束只补剩余差额。"""
        act = self.state.activity
        if act is None:
            return {}
        expected = max(1.0, float(act.expected_minutes or 1))
        started = float(act.started_at if act.started_at is not None else now)
        ratio = _clamp((float(now) - started) / (expected * 60.0))
        prior = _clamp(float(getattr(act, "settled_ratio", 0.0) or 0.0))
        if ratio <= prior:
            return {}
        applied: dict[str, float] = {}
        mood_before = float(self.state.mood)
        for key, value in ACTIVITY_EFFECTS.get(act.kind or "general", {}).items():
            if key not in ACTIVITY_ACCRUAL_FIELDS:
                continue
            delta = _activity_credit(value, ratio) - _activity_credit(value, prior)
            if delta == 0:
                continue
            before = float(getattr(self.state, key))
            after = max(0.0, min(1.0, before + delta))
            setattr(self.state, key, after)
            applied[key] = round(after - before, 9)
        record_mood_delta(self.state, now, mood_before, "activity_progress",
                          f"进行中：{str(act.text)[:80]}")
        act.settled_ratio = ratio
        return applied

    def use_toilet(self, now: float, kind: str = "both") -> dict[str, Any]:
        if self.state.sleep.stage != SleepStage.AWAKE.value:
            raise RuntimeError("睡着时不能上厕所")
        if kind not in ("urinate", "defecate", "both"):
            raise ValueError("bad_toilet_kind")
        requested_kind = kind
        auto_urinated = False
        auto_defecated = False
        if kind == "defecate" and float(self.state.bladder) >= DEFECATE_URINATION_THRESHOLD:
            kind = "both"
            auto_urinated = True
        elif kind == "urinate" and float(self.state.bowel) >= URINATE_DEFECATION_THRESHOLD:
            kind = "both"
            auto_defecated = True
        before = {"bladder": self.state.bladder, "bowel": self.state.bowel}
        diarrhea = False
        if kind in ("urinate", "both"):
            self.state.bladder = 0.0
        if kind in ("defecate", "both"):
            if self.state.bowel_irritation >= 0.3:
                diarrhea = True
                self.state.diarrhea_count = int(self.state.diarrhea_count) + 1
                self.state.dehydration = _clamp(self.state.dehydration + 0.15)
            self.state.bowel = 0.0
            self.state.bowel_irritation = _clamp(self.state.bowel_irritation - 0.15)
        mood_before = float(self.state.mood)
        self.state.mood = _clamp(self.state.mood + 0.02)
        record_mood_delta(self.state, now, mood_before, "toilet", f"上完厕所（{kind}）舒服些")
        self._event(now, "toilet", f"去趟厕所解决了（{kind}），舒服多了。",
                    toilet_kind=kind, requested_kind=requested_kind,
                    auto_urinated=auto_urinated, auto_defecated=auto_defecated)
        if diarrhea:
            self._event(now, "diarrhea", "拉肚子了，有点脱水。", count=self.state.diarrhea_count)
        return {"kind": kind, "requested_kind": requested_kind, "auto_urinated": auto_urinated,
                "auto_defecated": auto_defecated,
                "before": before, "bladder": self.state.bladder,
                "bowel": self.state.bowel, "bowel_irritation": self.state.bowel_irritation,
                "diarrhea": diarrhea, "diarrhea_count": self.state.diarrhea_count}

    def drink(self, now: float, amount_ml: int = 250) -> dict[str, Any]:
        if self.state.sleep.stage != SleepStage.AWAKE.value:
            raise RuntimeError("睡着时不能喝水")
        ml = max(50, min(1000, int(amount_ml)))
        self.state.hydration = _clamp_hydration(self.state.hydration + ml / 1000.0)
        self.state.dehydration = _clamp(self.state.dehydration - ml / 1500.0)
        self.state.bladder = _clamp_excretion(self.state.bladder + ml * 0.0006)
        self._event(now, "drink", f"喝了 {ml}ml 水，水分补上了。", amount_ml=ml)
        return {"amount_ml": ml, "hydration": self.state.hydration,
                "dehydration": self.state.dehydration, "bladder": self.state.bladder}

    def add_nutrition(self, nutrition: dict[str, float], glycemic_load: float | None = None,
                      satiety_hours: float | None = None) -> None:
        if self.state.nutrition_date != self.state.date:
            self.state.nutrition_date = self.state.date
            self.state.nutrition_today = {}
            self.state.glycemic_load_today = 0.0
        for key, value in nutrition.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            self.state.nutrition_today[key] = round(
                float(self.state.nutrition_today.get(key, 0.0)) + float(value), 3)
        if glycemic_load is not None:
            self.state.glycemic_load_today = round(
                float(self.state.glycemic_load_today) + float(glycemic_load), 1)
            self.state.blood_glucose = round(min(
                20.0, max(2.0, float(self.state.blood_glucose)
                          + min(4.0, float(glycemic_load) * 0.04))), 2)
        if satiety_hours is not None:
            self.state.satiety_decay_hours = max(0.5, min(72.0, float(satiety_hours)))
        boost_nutrition_reserves(self.state, nutrition)

    def finish_activity(self, now: float, outcome: str = "done",
                        rng: Any = None) -> dict[str, Any] | None:
        act = self.state.activity
        if not act:
            return None
        self.settle_activity_progress(now)
        cognitive = cognitive_status(self.state)
        failure_chance = cognitive_failure_chance(self.state, act.kind)
        cognitive_failure = False
        if outcome == "done" and failure_chance > 0:
            roll = rng.random() if rng is not None else random.random()
            if roll < failure_chance:
                outcome = "failed"
                cognitive_failure = True
        self.state.activity = None
        self.state.phase = "awake"
        delta: dict[str, float] = {
            "energy": -0.025 if outcome == "done" else -0.05,
            "mood": 0.04 if outcome == "done" else -0.06,
            "share_urge": 0.12 if outcome == "done" else 0.05,
        }
        if outcome == "done":
            for key, value in ACTIVITY_EFFECTS.get(act.kind or "general", {}).items():
                if key in ACTIVITY_ACCRUAL_FIELDS:
                    value -= _activity_credit(value, _clamp(float(act.settled_ratio or 0.0)))
                delta[key] = round(delta.get(key, 0.0) + value, 3)
            if act.kind == "exercise":
                delta["energy"] = round(delta["energy"] + 0.02 * float(self.state.endurance), 3)
                delta["health"] = round(delta.get("health", 0.0)
                                         + 0.01 * float(self.state.endurance), 3)
        cognitive_efficiency = round(
            (0.5 + 0.5 * float(cognitive["efficiency"])) if outcome == "done" else
            float(cognitive["efficiency"]), 3)
        delta["cognitive_efficiency"] = round(float(cognitive["efficiency"]), 3)
        if outcome == "done" and act.kind in ("study", "work", "create"):
            for k in ("money", "mood"):
                if k in delta:
                    delta[k] = round(delta[k] * cognitive_efficiency, 3)
        if cognitive_failure:
            delta["stress"] = round(delta.get("stress", 0.0) + 0.03, 3)
        self.state.energy = _clamp(self.state.energy + delta["energy"])
        mood_before = float(self.state.mood)
        self.state.mood = _clamp(self.state.mood + delta["mood"])
        record_mood_delta(self.state, now, mood_before, "activity",
                          f"活动「{str(act.text)[:80]}」{outcome}")
        for key in ("stress", "health", "satiety", "share_urge"):
            if key in delta:
                if key == "satiety":
                    setattr(self.state, key, _clamp_satiety(getattr(self.state, key) + delta[key]))
                else:
                    setattr(self.state, key, _clamp(getattr(self.state, key) + delta[key]))
        if "money" in delta:
            self.state.money = max(0.0, self.state.money + delta["money"])
        if "weight" in delta:
            self.state.weight = max(0.0, self.state.weight + delta["weight"])
        # 结果只按“实际−预期”的 RPE 给 phasic 脉冲，不再无条件 +0.06。
        da_delta = dopamine_reward_delta(outcome == "done", failure_chance)
        bump_hormones(self.state, {"dopamine": da_delta,
                                   "endorphin": 0.04 if outcome == "done" and act.kind == "exercise" else 0.0})
        workout = None
        if outcome == "done" and act.kind == "exercise":
            minutes = int((now - float(act.started_at if act.started_at is not None else now)) / 60)
            workout = record_workout(self.state, act.text, max(5, minutes), now,
                                     getattr(act, "intensity", 0.5))
        self.state.pending_next_thought = True
        self._event(now, "activity_end", f"{'完成' if outcome == 'done' else '结束'}了{act.text}", outcome=outcome, **delta)
        if outcome == "done":
            self.state.last_share_event = {"ts": now, "text": f"完成了{str(act.text).strip()[:200]}",
                                           "kind": "activity"}
        out = {"text": act.text, "outcome": outcome, "next_thought_due": True, **delta}
        out["failure_chance"] = failure_chance
        out["cognitive_failure"] = cognitive_failure
        if workout is not None:
            out["workout"] = workout
        return out

    def abandon_activity(self, now: float) -> dict[str, Any] | None:
        """超时太久自动收尾：不按 done 给奖励，只清状态并把“想下一步”挂上。"""
        act = self.state.activity
        if not act:
            return None
        self.settle_activity_progress(now)
        self.state.activity = None
        self.state.phase = "awake"
        self.state.pending_next_thought = True
        self._event(now, "activity_end", f"{act.text}（超时太久，自动收尾）",
                    outcome="timeout", expected_minutes=int(act.expected_minutes))
        return {"text": act.text, "outcome": "timeout", "next_thought_due": True,
                "started_at": float(act.started_at),
                "expected_minutes": int(act.expected_minutes)}

    def consume_next_thought(self) -> bool:
        """适配层读取一次性待办：是否该唤醒模型思考下一步；读取即清。"""
        due = self.state.pending_next_thought
        self.state.pending_next_thought = False
        return due

    def accept_request(self, now: float, text: str, source: str, estimated_minutes: int) -> dict[str, Any]:
        if self.state.sleep.stage != SleepStage.AWAKE.value:
            raise RuntimeError("睡着时不能答应请求")
        c = Commitment(text, source, max(1, estimated_minutes), now)
        self.state.commitments.append(c)
        conflict = 0
        if self.state.activity:
            act = self.state.activity
            due = act.started_at + act.expected_minutes * 60
            conflict = max(0, int((now + estimated_minutes * 60 - due) // 60))
            mood_before = float(self.state.mood)
            self.state.mood = _clamp(self.state.mood - 0.04)
            record_mood_delta(self.state, now, mood_before, "commitment",
                              f"答应{source}与当前活动时间冲突")
        self._event(now, "commitment_accept", f"答应{source}：{text}（约{estimated_minutes}分钟）",
                    estimated_minutes=estimated_minutes, conflict_minutes=conflict)
        return {"accepted": True, "conflict_minutes": conflict}

    def decline_request(self, now: float, text: str, source: str) -> None:
        c = Commitment(text, source, 0, now, status="declined")
        self.state.commitments.append(c)
        self._event(now, "commitment_decline", f"没答应{source}：{text}")

    def add_followup(self, now: float, text: str, source: str = "群友",
                     after_minutes: int = 30, topic: str = "") -> dict[str, Any]:
        """记下“等会儿/下班再接着说”的约定；到点由 watcher 提醒一次。"""
        if self.state.sleep.stage != SleepStage.AWAKE.value:
            raise RuntimeError("睡着时不能记约定")
        text = " ".join(str(text or "").split())[:200]
        if not text:
            raise ValueError("missing_text")
        delay = max(1, min(7 * 24 * 60, 30 if after_minutes is None else int(after_minutes)))
        c = Commitment(text=text, source=str(source or "群友")[:40], estimated_minutes=1,
                       created_at=now, follow_up_at=now + delay * 60,
                       follow_up_topic=(str(topic or text)[:120]))
        self.state.commitments.append(c)
        self._event(now, "followup_add", f"记下待续：{c.follow_up_topic}（约{delay}分钟后）")
        return {"index": len(self.state.commitments) - 1, "follow_up_at": c.follow_up_at,
                "topic": c.follow_up_topic}

    def eat(self, now: float, text: str = "吃了点东西", satiety_gain: float = 0.25, cost: float = 0.0,
            mood_gain: float = 0.02) -> dict[str, Any]:
        """补饱腹感：上限 120%，100% 以上撑、110% 以上难受；钱不够拒绝，只能醒着吃。"""
        if self.state.sleep.stage != SleepStage.AWAKE.value:
            raise RuntimeError("睡着时不能吃东西")
        cost = max(0.0, float(cost))
        if cost > self.state.money:
            raise ValueError("钱不够")
        gain = max(0.0, float(satiety_gain))
        old_satiety = float(self.state.satiety)
        old_bladder = float(self.state.bladder)
        old_bowel = float(self.state.bowel)
        self.state.satiety = _clamp_satiety(old_satiety + gain)
        self.state.bladder = _clamp_excretion(self.state.bladder + gain * 0.08)
        self.state.bowel = _clamp_excretion(self.state.bowel + gain * 0.30)
        self.state.hydration = _clamp_hydration(self.state.hydration + gain * 0.05)
        self.state.stomach_fullness = _clamp(self.state.stomach_fullness + gain * 0.8)
        bump_hormones(self.state, {"insulin": 0.10, "ghrelin": -0.06})
        if old_satiety < 0.55:
            # 饿了吃东西才有小奖赏；饱了再吃也不是无条件“糖=多巴胺”。
            bump_hormones(self.state, {"dopamine": round(max(0.0, 0.55 - old_satiety) * 0.04, 3)})
        self.state.money = round(max(0.0, self.state.money - cost), 2)
        mood_before = float(self.state.mood)
        self.state.mood = _clamp(self.state.mood + max(0.0, float(mood_gain)))
        record_mood_delta(self.state, now, mood_before, "eat", text[:80])
        note = satiety_text(self.state.satiety)
        self._event(now, "eat", f"{text}（饱腹感+{gain}，花{cost:g}元）{('·' + note) if note else ''}",
                    satiety_gain=gain, cost=cost, satiety_state=satiety_band(self.state.satiety))
        if old_satiety <= SATIETY_FULL < self.state.satiety:
            self._event(now, "body_feel", "吃撑了，有点撑。")
        if old_satiety <= SATIETY_UNCOMFORTABLE < self.state.satiety:
            self._event(now, "body_feel", "吃得太撑了，撑得难受，行动会受阻。")
        for field, label, before in (("bladder", "尿意", old_bladder),
                                      ("bowel", "便意", old_bowel)):
            after = float(getattr(self.state, field))
            if before < 0.6 <= after:
                self._event(now, "needs_event", f"{label}有感觉了")
            if before < 0.8 <= after:
                self._event(now, "needs_event", f"{label}明显，该找机会去厕所")
            if before < 1.0 <= after:
                self._event(now, "needs_event", f"{label}很急，最好尽快解决（上课/会议先请假）")
            if before < 1.1 <= after:
                self._event(now, "needs_event", "憋得很难受，坐立不安")
        return {"satiety": self.state.satiety,
                "satiety_percent": round(self.state.satiety * 100),
                "satiety_state": satiety_band(self.state.satiety),
                "activity_blocked": bool(satiety_buff(self.state.satiety).get("activity_blocked")),
                "money": self.state.money, "cost": cost}

    def edit_day_buffer(self, index: int, text: str | None = None) -> dict[str, Any]:
        """短时记忆维护：改 text（None 表示删除）指定索引的当天小记。"""
        buf = self.state.day_buffer
        if not isinstance(index, int) or isinstance(index, bool) or index < 0 or index >= len(buf):
            raise IndexError("bad_daynote_index")
        old = str(buf[index].get("text") or "")
        if text is None:
            del buf[index]
            return {"deleted": True, "old": old, "remaining": len(buf)}
        clean = str(text).strip()
        if not clean:
            raise ValueError("empty_text")
        buf[index] = {**buf[index], "text": clean, "edited": True}
        return {"deleted": False, "old": old, "text": clean}

    def start_sleep(self, now: float, expected_wake_at: float,
                    stage: str = SleepStage.LIGHT.value, kind: str | None = None,
                    onset_minutes: float = 0.0) -> None:
        if stage not in (SleepStage.LIGHT.value, SleepStage.DEEP.value, SleepStage.REM.value):
            raise RuntimeError("无效睡眠阶段")
        if kind not in ("night", "nap"):
            kind = classify_sleep_kind(now, expected_wake_at)
        if float(onset_minutes or 0.0) > 0:
            self.state.sleep = SleepState(
                stage=SleepStage.DOZING.value, started_at=now,
                expected_wake_at=expected_wake_at, kind=kind, stage_index=0,
                stage_until=now + max(1.0, float(onset_minutes)) * 60.0,
                last_recovery_at=now)
            self.state.phase = "sleeping"
            bump_hormones(self.state, {"melatonin": 0.08})
            self._event(now, "sleep_attempt", "决定睡觉了，还不太困，先闭眼躺一会儿",
                        sleep_kind=kind, onset_minutes=round(float(onset_minutes), 1))
            return
        idx = stage_index_for_stage(stage)
        self.state.sleep = SleepState(
            stage=stage, started_at=now, expected_wake_at=expected_wake_at,
            kind=kind, stage_index=idx,
            stage_until=now + stage_duration(kind, idx) * 60.0,
            last_recovery_at=now)
        self.state.sleep_failures = 0
        self.state.phase = "sleeping"
        bump_hormones(self.state, {"melatonin": 0.20})
        self._event(now, "sleep_start", "准备睡了", sleep_kind=kind)

    def start_doze(self, now: float, minutes: float = DOZE_MINUTES) -> bool:
        """困得点头：先打盹，不立刻算正式睡着；没人管会自己滑进睡眠。"""
        if self.state.sleep.stage != SleepStage.AWAKE.value:
            return False
        if self.state.activity is not None:
            self.state.activity = None
            self._event(now, "activity_end", "困得撑不住了，先停下手头的事")
        kind = auto_kind(now)
        self.state.sleep = SleepState(
            stage=SleepStage.DOZING.value, started_at=now, quality=0.55,
            kind=kind, stage_index=0,
            stage_until=now + max(1.0, float(minutes)) * 60.0,
            last_recovery_at=now)
        self.state.phase = "sleeping"
        self._event(now, "sleep_doze", "困得直打盹……")
        return True

    def _auto_doze_due(self, now: float) -> bool:
        e = float(self.state.energy)
        if e > DOZE_ENERGY:
            return False
        forced = e <= DOZE_FORCED_ENERGY
        lw = float(self.state.last_wake_at or 0.0)
        if lw and now - lw < (600.0 if forced else 1800.0):
            return False
        if not forced and self.state.activity is not None:
            return False
        return True

    def _settle_sleep_recovery(self, now: float) -> float:
        """把尚未结算的睡眠时间入账：0.10×quality/小时，同一次睡眠最多9小时。"""
        s = self.state.sleep
        if s.stage == SleepStage.AWAKE.value:
            return 0.0
        last = s.last_recovery_at
        if last is None:
            last = float(s.started_at if s.started_at is not None else now)
            s.last_recovery_at = last
        try:
            span = max(0.0, float(now) - float(last))
        except (TypeError, ValueError):
            span = 0.0
        if span <= 0:
            return 0.0
        left = max(0.0, 9.0 * 3600.0 - float(s.recovery_credited_seconds or 0.0))
        used = min(span, left)
        before = float(self.state.energy)
        if used > 0:
            s.recovery_credited_seconds = float(s.recovery_credited_seconds or 0.0) + used
            # 打盹 30 秒只恢复约 0.00046，在存档中保留小数，展示时再取整。
            gain = 0.10 * max(0.0, float(s.quality)) * used / 3600.0
            self.state.energy = max(0.0, min(1.0, before + gain))
        s.last_recovery_at = float(now)
        return round(float(self.state.energy) - before, 9)

    def sleep_progress(self, now: float, rng: random.Random | None = None,
                       allow_auto_doze: bool = True) -> dict[str, Any]:
        """时间流逝时推进睡眠：打盹→睡着、夜睡/午休周期、REM 偶发梦。"""
        out: dict[str, Any] = {}
        rng = rng or random
        s = self.state.sleep
        if s.stage != SleepStage.AWAKE.value:
            settled_energy = self._settle_sleep_recovery(now)
            if settled_energy > 0:
                out["energy_delta"] = settled_energy
        if s.stage == SleepStage.AWAKE.value:
            if allow_auto_doze and self._auto_doze_due(now) and self.start_doze(now):
                out["doze_started"] = True
            return out
        if s.stage == SleepStage.DOZING.value:
            if s.stage_until is not None and now >= s.stage_until:
                kind = s.kind if s.kind in ("night", "nap") else auto_kind(now)
                mins = auto_minutes(kind)
                expected = s.expected_wake_at
                if expected is None or float(expected) <= now:
                    expected = now + mins * 60.0
                self.state.sleep = SleepState(
                    stage=SleepStage.LIGHT.value, started_at=now,
                    expected_wake_at=float(expected), quality=s.quality,
                    kind=kind, stage_index=0,
                    stage_until=now + stage_duration(kind, 0) * 60.0,
                    last_recovery_at=now,
                    recovery_credited_seconds=float(s.recovery_credited_seconds or 0.0))
                self.state.sleep_failures = 0
                self._event(now, "sleep_start", "打盹滑进了睡眠", sleep_kind=kind)
                out.update(fell_asleep=True, kind=kind)
            return out
        if s.stage_until is None:
            s.stage_index = stage_index_for_stage(s.stage)
            s.stage_until = now + stage_duration(s.kind, s.stage_index) * 60.0
        changes: list[str] = []
        for _ in range(64):
            if s.stage_until is None or now < s.stage_until:
                break
            if s.stage_index >= 3:
                s.cycle += 1
                next_index = 0
            else:
                next_index = s.stage_index + 1
            s.stage_index = next_index
            s.stage = stage_for(s.kind, next_index)
            s.stage_until = float(s.stage_until) + stage_duration(s.kind, next_index) * 60.0
            changes.append(s.stage)
            if s.stage == SleepStage.REM.value:
                s.rem_count += 1
                if s.kind == "night" and rng.random() < DREAM_CHANCE:
                    self.state.last_dream = {"ts": now, "text": make_dream(rng),
                                              "kind": "rem"}
                    self.state.dream_count += 1
                    out["dream"] = True
        if changes:
            out["stage_changes"] = changes
            out["stage"] = s.stage
        return out

    def interrupt_sleep(self, now: float, reason: str = "message", force: bool = False) -> bool:
        """浅睡可被消息/提及弄醒；深睡只记录扰动，除非显式 force。"""
        s = self.state.sleep
        if s.stage == SleepStage.AWAKE.value:
            return False
        if s.stage in (SleepStage.LIGHT.value, SleepStage.REM.value,
                       SleepStage.DOZING.value) or force:
            self.wake_up(now, wake_style="startled")
            self._event(now, "sleep_interrupted", f"睡眠被{reason}打断，醒了")
            return True
        self._event(now, "sleep_disturbed", f"深睡中被{reason}打扰，但还没醒")
        return False

    def wake_up(self, now: float, continue_sleep_until: float | None = None,
                wake_style: str = "slow", penalize: bool = True) -> dict[str, Any]:
        s = self.state.sleep
        if s.stage == SleepStage.AWAKE.value:
            return {"woke": False, "reason": "already_awake"}
        settled_delta = self._settle_sleep_recovery(now)
        if continue_sleep_until is not None:
            s.expected_wake_at = continue_sleep_until
            self._event(now, "sleep_again", "醒了但还不想起，再眯一会儿")
            return {"woke": False, "sleep_again_until": continue_sleep_until}
        started_at = float(s.started_at if s.started_at is not None else now)
        slept_min = max(0.0, (now - started_at) / 60)
        was_doze = s.stage == SleepStage.DOZING.value
        onset_attempt = was_doze and s.expected_wake_at is not None
        expected_at = float(s.expected_wake_at if s.expected_wake_at is not None else now)
        expected_min = max(1.0, (expected_at - started_at) / 60)
        over = 0.0 if was_doze else slept_min - expected_min
        overtime = max(0, int(over))
        style = wake_style if wake_style in ("slow", "startled") else "slow"
        self.state.sleep_log.append({
            "start": s.started_at, "end": now, "slept_minutes": int(slept_min),
            "expected_minutes": int(expected_min), "overtime_minutes": overtime,
            "quality": float(s.quality), "kind": ("doze" if was_doze else s.kind),
            "wake_style": style})
        if len(self.state.sleep_log) > 120:
            del self.state.sleep_log[:-120]
        # 恢复已在 sleep_progress/这里按已过时间入账；醒来只扣睡过头的轻微惩罚。
        over_min = max(0.0, over)
        # Sleep inertia / oversleep discomfort: bounded so a missed wake can't zero energy.
        penalty = min(0.15, 0.0005 * over_min) if penalize else 0.0
        mood_penalty = 0.0
        if penalty > 0:
            self.state.energy = _clamp(float(self.state.energy) - penalty)
            if over_min >= 30:
                mood_penalty = min(0.08, 0.00005 * over_min)
                before = float(self.state.mood)
                self.state.mood = _clamp(before - mood_penalty)
                record_mood_delta(self.state, now, before, "oversleep",
                                  "睡过头：睡眠惯性、头昏不舒服")
        energy_delta = round(settled_delta - penalty, 3)
        self.state.sleep = SleepState(stage=SleepStage.AWAKE.value, quality=s.quality)
        self.state.phase = "awake"
        self.state.last_wake_at = now
        if onset_attempt:
            self.state.sleep_failures = min(5, int(self.state.sleep_failures or 0) + 1)
        bump_hormones(self.state, {"melatonin": -0.20})
        label = "突然惊醒" if style == "startled" else "缓慢醒来"
        self._event(now, "wake", f"{label}（睡了约{int(slept_min)}分钟，超时{overtime}分钟）",
                    overtime_minutes=overtime, energy_delta=round(energy_delta, 3),
                    wake_style=style)
        return {"woke": True, "slept_minutes": int(slept_min),
                "overtime_minutes": overtime, "energy_delta": round(energy_delta, 3),
                "wake_style": style, "oversleep_energy_penalty": round(penalty, 4),
                "oversleep_mood_penalty": round(mood_penalty, 4)}

    def maybe_auto_wake(self, now: float, grace_seconds: float = 1800.0) -> dict[str, Any]:
        """If wake prompt was ignored, auto-wake after a 30-minute grace (snooze extends)."""
        s = self.state.sleep
        if s.stage == SleepStage.AWAKE.value or s.expected_wake_at is None:
            return {}
        expected = float(s.expected_wake_at)
        if now < expected + grace_seconds:
            return {}
        out = self.wake_up(now, wake_style="slow", penalize=True)
        out["auto_woke"] = True
        self._event(now, "auto_wake", "超过预计醒来时间仍未回应醒来提示；状态已自动醒来",
                    overdue_seconds=int(now - expected))
        return out

    def tick(self, now: float) -> dict[str, Any]:
        """只产生到期提示；是否继续睡/起床由模型决定。"""
        out: dict[str, Any] = {}
        s = self.state.sleep
        if s.stage != SleepStage.AWAKE.value and s.expected_wake_at and now >= s.expected_wake_at:
            out["wake_due"] = True
        act = self.state.activity
        overrun_at = act.started_at + act.expected_minutes * 60 if act else 0
        if self.state.sleep.stage == SleepStage.AWAKE.value and act and now >= overrun_at:
            out["activity_overrun"] = True
        return out

    def can_go_online(self) -> bool:
        return self.state.sleep.stage == SleepStage.AWAKE.value

    def can_share_spontaneously(self, cooldown_ok: bool = True) -> bool:
        return (self.can_go_online() and cooldown_ok
                and self.state.energy >= 0.35 and self.state.social_battery >= 0.35
                and self.state.share_urge >= 0.55)
