"""纯函数到期计算：提醒调用方何时需要处理事件，不做轮询/不调模型。"""
from __future__ import annotations

from datetime import datetime
import math
from typing import Any

from .core import LifeState, SleepStage
from .timeutil import local_dt

WEEKDAY_ALIASES = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6,
                   "周一": 0, "周二": 1, "周三": 2, "周四": 3, "周五": 4, "周六": 5, "周日": 6}


def parse_weekday(value: Any) -> int:
    if type(value) is int and 0 <= value <= 6:
        return value
    text = str(value).strip().lower()
    if text.isdigit() and 0 <= int(text) <= 6:
        return int(text)
    if text in WEEKDAY_ALIASES:
        return WEEKDAY_ALIASES[text]
    raise ValueError("bad_weekday")


def parse_clock(value: Any) -> int:
    if type(value) is int and 0 <= value < 1440:
        return value
    parts = str(value).strip().split(":")
    if len(parts) != 2:
        raise ValueError("bad_clock")
    try:
        hour, minute = int(parts[0]), int(parts[1])
    except ValueError:
        raise ValueError("bad_clock")
    if not (0 <= hour < 24 and 0 <= minute < 60):
        raise ValueError("bad_clock")
    return hour * 60 + minute


def schedule_conflicts(rows: list[dict[str, Any]], weekday: int, start: int, end: int,
                       exclude_id: str | None = None) -> list[dict[str, Any]]:
    out = []
    for row in rows:
        if exclude_id and row.get("id") == exclude_id:
            continue
        if int(row.get("weekday", -1)) != weekday:
            continue
        try:
            row_start = parse_clock(row.get("start"))
            row_end = parse_clock(row.get("end"))
        except ValueError:
            continue
        if start < row_end and end > row_start:
            out.append(row)
    return out


def schedule_for_date(rows: list[dict[str, Any]], date_text: str) -> list[dict[str, Any]]:
    try:
        weekday = datetime.strptime(str(date_text), "%Y-%m-%d").weekday()
    except ValueError:
        return []
    return [row for row in rows if int(row.get("weekday", -1)) == weekday]


def sleep_regularity(logs: list[dict[str, Any]], last_n: int = 7) -> float | None:
    logs = [row for row in logs if row.get("kind") not in ("nap", "doze")]
    starts = []
    for row in logs[-last_n:]:
        try:
            starts.append(float(row.get("start")))
        except (TypeError, ValueError):
            continue
    if len(starts) < 2:
        return None
    angles = []
    for stamp in starts:
        dt = local_dt(stamp)
        angles.append((dt.hour * 60 + dt.minute) / 1440.0 * 2 * math.pi)
    cx = sum(math.cos(a) for a in angles) / len(angles)
    sy = sum(math.sin(a) for a in angles) / len(angles)
    resultant = math.hypot(cx, sy)
    if resultant <= 0:
        return 0.0
    spread_min = math.sqrt(-2 * math.log(resultant)) * 1440 / (2 * math.pi)
    return round(max(0.0, min(1.0, 1 - spread_min / 180.0)), 2)


def sleep_debt_hours(logs: list[dict[str, Any]], now: float,
                     *, target_hours: float = 8.0, days: float = 7.0) -> float:
    """最近7天夜间睡眠对8h目标的累计缺口（不算nap/doze；无日志=0不是欠满7天）。"""
    cutoff = float(now) - float(days) * 86400.0
    debt_min = 0.0
    for row in logs or []:
        if not isinstance(row, dict) or row.get("kind") in ("nap", "doze"):
            continue
        try:
            end = float(row.get("end"))
            slept = max(0.0, float(row.get("slept_minutes", 0) or 0))
        except (TypeError, ValueError):
            continue
        if cutoff <= end <= float(now):
            debt_min += max(0.0, float(target_hours) * 60.0 - slept)
    return round(min(24.0, debt_min / 60.0), 2)


def next_deadlines(state: LifeState, now: float) -> dict[str, float]:
    """返回下一个需要关注的时间点（epoch 秒），没有则空。"""
    out: dict[str, float] = {}
    s = state.sleep
    if s.stage != SleepStage.AWAKE.value and s.expected_wake_at is not None:
        out["wake"] = max(now, s.expected_wake_at)
    act = state.activity
    if state.sleep.stage == SleepStage.AWAKE.value and act is not None:
        due = act.started_at + act.expected_minutes * 60.0
        out["activity_overrun"] = max(now, due)
    return out


def earliest_deadline(state: LifeState, now: float) -> float | None:
    deadlines = next_deadlines(state, now)
    return min(deadlines.values()) if deadlines else None


def due_hints(state: LifeState, now: float) -> dict[str, bool]:
    """只返回到期提示；是否继续睡/换活动由上层模型决定。"""
    sleeping = state.sleep.stage != SleepStage.AWAKE.value and state.sleep.expected_wake_at is not None
    act = state.activity
    overrun = (state.sleep.stage == SleepStage.AWAKE.value and act is not None
               and now >= act.started_at + act.expected_minutes * 60.0)
    return {
        "wake_due": bool(sleeping and now >= state.sleep.expected_wake_at),
        "activity_overrun": bool(overrun),
        "next_thought_due": bool(state.pending_next_thought),
    }


ACTIVITY_AUTO_CLOSE_GRACE_MINUTES = 30.0


def activity_auto_close_due(state: LifeState, now: float) -> bool:
    """醒着、已超过原定结束时间且又拖了30分钟没 action=finish：允许自动收尾。"""
    act = state.activity
    if state.sleep.stage != SleepStage.AWAKE.value or act is None:
        return False
    due = float(act.started_at) + int(act.expected_minutes) * 60.0
    return now >= due + ACTIVITY_AUTO_CLOSE_GRACE_MINUTES * 60.0


def is_quiet_hour(hour: int, start: int, end: int) -> bool:
    if start == end:
        return False
    return (hour >= start or hour < end) if start > end else (start <= hour < end)


def idle_nudge_due(state: LifeState, now: float, hour: int, today: str, *,
                   interval_minutes: int = 90, max_per_day: int = 0,
                   quiet_start_hour: int = 23, quiet_end_hour: int = 8) -> bool:
    """加速测试可复用的纯判定：空闲自驱该不该触发。"""
    if state.sleep.stage != SleepStage.AWAKE.value or state.activity is not None or state.pending_next_thought:
        return False
    if is_quiet_hour(hour, int(quiet_start_hour), int(quiet_end_hour)):
        return False
    count = state.life_nudge_count if state.life_nudge_day == today else 0
    if int(max_per_day) > 0 and count >= int(max_per_day):
        return False
    return now - float(state.last_life_nudge_at or 0.0) >= max(5, int(interval_minutes)) * 60


def summary_nudge_due(state: LifeState, today: str, hour: int, has_summary: bool) -> bool:
    """22 点后醒着、今天还没有每日小结、且今天没提醒过 → 提醒一次。"""
    return (state.sleep.stage == SleepStage.AWAKE.value and hour >= 22
            and not has_summary and state.last_summary_nudge_day != today)


def memory_cleanup_due(state: LifeState, today: str, max_ratio: float, threshold: float = 0.85) -> bool:
    """记忆空间接近上限时，只提醒她本人整理一次（不自动截字）。"""
    return (state.sleep.stage == SleepStage.AWAKE.value
            and state.last_memory_nudge_day != today and max_ratio >= threshold)


def share_nudge_due(state: LifeState, now: float, hour: int, *, threshold: float = 0.55,
                    cooldown_minutes: int = 240, quiet_start_hour: int = 23,
                    quiet_end_hour: int = 8) -> bool:
    """分享欲高、醒着、没待办、非安静时段且过冷却 → 提醒她可以自然分享。"""
    return (state.sleep.stage == SleepStage.AWAKE.value
            and not state.pending_next_thought
            and float(state.energy) >= 0.35 and float(state.social_battery) >= 0.35
            and state.share_urge >= threshold
            and not is_quiet_hour(hour, int(quiet_start_hour), int(quiet_end_hour))
            and now - float(state.last_share_nudge_at or 0.0) >= max(30, int(cooldown_minutes)) * 60)


def share_event_candidate(state: LifeState, now: float,
                          max_age: float = 12 * 3600) -> dict[str, Any] | None:
    """最近值得分享、还没被单独提醒过的事件（过期/已提醒→None）。"""
    ev = getattr(state, "last_share_event", None)
    if not isinstance(ev, dict) or not str(ev.get("text") or "").strip():
        return None
    try:
        age = float(now) - float(ev.get("ts") or 0.0)
    except (TypeError, ValueError):
        return None
    if age < 0 or age > max_age or ev.get("nudged_at") is not None:
        return None
    return ev


def group_share_count_today(state: LifeState, today: str) -> int:
    return int(state.group_share_count or 0) if state.group_share_day == today else 0


def share_reminder_pace(state: LifeState, now: float, today: str, *,
                        cooldown_minutes: int = 90,
                        threshold: float = 0.45) -> dict[str, float]:
    """发得多→少提醒；没发/发得少→多提醒（以今日+近24h成功分享为信号）。"""
    q = (int(state.share_qzone_count or 0)
         if state.share_qzone_day == today else 0)
    g = group_share_count_today(state, today)
    count = q + g
    if count <= 0 and max(float(state.last_share_qzone_at or 0),
                          float(state.last_group_share_at or 0)) >= now - 86400:
        count = 1
    base = max(30, int(cooldown_minutes))
    th = min(1.0, max(0.0, float(threshold)))
    if count <= 0:
        return {"cooldown_minutes": max(30, base // 2),
                "threshold": max(0.25, round(th - 0.15, 3)),
                "urge_cost": 0.05}
    if count == 1:
        return {"cooldown_minutes": base, "threshold": th, "urge_cost": 0.15}
    if count == 2:
        return {"cooldown_minutes": base * 2,
                "threshold": min(1.0, round(th + 0.08, 3)), "urge_cost": 0.15}
    return {"cooldown_minutes": base * 3,
            "threshold": min(1.0, round(th + 0.15, 3)), "urge_cost": 0.15}


def due_commitment_followups(state: LifeState, now: float) -> list[tuple[int, Any]]:
    """到期且还没提醒过的 follow-up（index, Commitment）。"""
    out: list[tuple[int, Any]] = []
    for idx, c in enumerate(getattr(state, "commitments", []) or []):
        if (getattr(c, "status", "") == "accepted" and getattr(c, "follow_up_at", None)
                and float(c.follow_up_at) <= float(now)
                and getattr(c, "follow_up_notified_at", None) is None):
            out.append((idx, c))
    return out


def outreach_eligible(state: LifeState, now: float, hour: int, *, quiet_start_hour: int = 23,
                      quiet_end_hour: int = 8, min_energy: float = 0.35,
                      min_social: float = 0.35, cooldown_minutes: int = 60) -> tuple[bool, str]:
    """主动找人前的资格检查；沉默/不适用不消耗额度。"""
    if state.sleep.stage != SleepStage.AWAKE.value:
        return False, "sleeping"
    if state.activity is not None:
        return False, "busy_activity"
    if state.pending_next_thought:
        return False, "pending_thought"
    if is_quiet_hour(hour, int(quiet_start_hour), int(quiet_end_hour)):
        return False, "quiet_hours"
    if float(state.energy) < float(min_energy):
        return False, "low_energy"
    if float(state.social_battery) < float(min_social):
        return False, "low_social"
    if (state.last_outreach_at
            and now - float(state.last_outreach_at) < max(0, int(cooldown_minutes)) * 60):
        return False, "just_talked"
    return True, "ok"
