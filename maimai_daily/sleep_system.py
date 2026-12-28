"""睡眠期的小系统：生理周期、REM 偶发梦、打盹与清醒方式（纯标准库）。

这里只做“困了/睡着了以后身体会怎样”的软模拟；梦境只是虚构体验，不是事实记忆。
"""
from __future__ import annotations

import random
import time
from typing import Any

from .timeutil import local_dt

LIGHT_SLEEP = "light_sleep"
DEEP_SLEEP = "deep_sleep"
REM_SLEEP = "rem_sleep"
DOZING = "dozing"

# 累计分钟边界 -> 到达该边界时该阶段结束，进入下一项。
NIGHT_CYCLE = ((25.0, LIGHT_SLEEP), (60.0, DEEP_SLEEP),
               (78.0, LIGHT_SLEEP), (90.0, REM_SLEEP))
NAP_CYCLE = ((10.0, LIGHT_SLEEP), (25.0, DEEP_SLEEP),
             (35.0, LIGHT_SLEEP), (40.0, REM_SLEEP))

DREAM_CHANCE = 0.20          # 夜间睡眠每次进入 REM 的做梦概率（偶发）
DOZE_ENERGY = 0.26           # 精力低于此值：没事做就会打盹
DOZE_FORCED_ENERGY = 0.12    # 精力低到这个程度：再忙也撑不住，会打盹
DOZE_MINUTES = 10.0          # 打盹多久没人管会真的睡着
AUTO_NAP_MINUTES = 30
AUTO_NIGHT_MINUTES = 480.0
WAKE_STARTLED_CHANCE = 0.18  # 醒来时偶发“惊醒”，其余为缓慢醒来


def cycle_for(kind: str) -> tuple[tuple[float, str], ...]:
    return NAP_CYCLE if kind == "nap" else NIGHT_CYCLE


def stage_duration(kind: str, index: int) -> float:
    plan = cycle_for(kind)
    prev = 0.0 if index == 0 else plan[index - 1][0]
    return max(1.0, plan[index][0] - prev)


def stage_for(kind: str, index: int) -> str:
    return cycle_for(kind)[index % 4][1]


def stage_index_for_stage(stage: str) -> int:
    """旧存档的 stage 没带 index 时，退回最靠近的周期位置。"""
    return {"light_sleep": 0, "deep_sleep": 1, "rem_sleep": 3}.get(stage, 0)


def classify_sleep_kind(now: float, expected_wake_at: float | None) -> str:
    """短睡/午休= nap；夜间长睡= night。只看时长与大致时段，不猜具体人设。"""
    if expected_wake_at is None:
        return "night"
    minutes = max(0.0, (float(expected_wake_at) - float(now)) / 60.0)
    if minutes <= 180:
        return "nap"
    if 11 <= local_dt(now).hour < 18 and minutes <= 240:
        return "nap"
    return "night"


def auto_kind(now: float) -> str:
    """困到自动打盹/睡着时用：白天→午休，其它→夜睡。"""
    return "nap" if 11 <= local_dt(now).hour < 18 else "night"


def auto_minutes(kind: str) -> float:
    return AUTO_NAP_MINUTES if kind == "nap" else AUTO_NIGHT_MINUTES


def default_sleep_minutes(now: float) -> int:
    """没填分钟时：白天午休默认 30，夜里长睡默认 480。"""
    return int(auto_minutes(auto_kind(now)))


def sleepiness_percent(energy: float) -> int:
    return max(0, min(100, round((1.0 - float(energy)) * 100)))


def sleepiness_label(energy: float) -> str:
    e = float(energy)
    if e <= DOZE_FORCED_ENERGY:
        return "困极了"
    if e <= DOZE_ENERGY:
        return "很困，会打盹"
    if e <= 0.45:
        return "有点困"
    return "不困"


def sleepiness_score(state: Any, now: float | None = None) -> int:
    """困意（0–100）：清醒时长、睡眠债、energy、褪黑素；肾上腺素会暂时顶住。"""
    now = float(time.time() if now is None else now)
    energy = getattr(state, "energy", None)
    energy = max(0.0, min(1.0, float(0.7 if energy is None else energy)))
    lw = float(getattr(state, "last_wake_at", 0.0) or 0.0)
    awake_h = max(0.0, min(48.0, (now - lw) / 3600.0)) if lw else 0.0
    try:
        from .schedule import sleep_debt_hours
        debt = float(sleep_debt_hours(getattr(state, "sleep_log", []) or [], now))
    except (ImportError, TypeError, ValueError):
        debt = 0.0
    hormones = getattr(state, "hormones", None) or {}
    mel = max(0.0, min(1.0, float(hormones.get("melatonin", 0.15) or 0.0)))
    adr = max(0.0, float(hormones.get("adrenaline", 0.13) or 0.0) - 0.25)
    score = (0.45 * min(1.0, awake_h / 16.0) + 0.25 * (1.0 - energy)
             + 0.20 * min(1.0, debt / 4.0) + 0.25 * mel - 0.15 * adr)
    return int(round(max(0.0, min(1.0, score)) * 100))


def sleepiness_state_for_score(score: float) -> str:
    if score >= 85:
        return "困极了"
    if score >= 65:
        return "很困，会打盹"
    if score >= 35:
        return "有点困"
    return "不困"


def circadian_sleep_window(now: float) -> str:
    """本地小时的入睡窗口：夜晚/午后小睡较易，上午/傍晚清醒维持区较难。"""
    dt = local_dt(float(now))
    hour = dt.hour + dt.minute / 60.0
    if hour >= 21.0 or hour < 2.0:
        return "night"
    if hour < 6.0:
        return "late_night"
    if 13.0 <= hour < 15.0:
        return "post_lunch"
    if 6.0 <= hour < 11.0:
        return "morning"
    if 17.0 <= hour < 21.0:
        return "wake_maintenance"
    return "neutral"


def sleep_latency_minutes(state: Any, now: float | None = None) -> int:
    """努力睡需要多久：不太困/刚睡够更难；不否决，只是先躺着慢慢睡。"""
    now = float(time.time() if now is None else now)
    score = sleepiness_score(state, now)
    if score >= 65:
        base = 0
    elif score >= 45:
        base = 5
    elif score >= 30:
        base = 15
    else:
        base = 30
    logs = getattr(state, "sleep_log", None) or []
    if logs:
        try:
            last = logs[-1]
            ended = float(last.get("end") or 0.0)
            slept = float(last.get("slept_minutes") or 0.0)
            if ended and now - ended < 2 * 3600 and slept >= 420:
                base = max(base, 30)
            elif slept >= 480 and ended and now - ended < 6 * 3600:
                base = max(base, 20)
        except (TypeError, ValueError, AttributeError):
            pass
    failures = max(0, min(5, int(getattr(state, "sleep_failures", 0) or 0)))
    base += failures * 5
    base += {"night": -10, "late_night": -5, "post_lunch": -5,
             "morning": 5, "wake_maintenance": 5}.get(
                 circadian_sleep_window(now), 0)
    try:
        from .schedule import sleep_regularity
        regularity = sleep_regularity(logs)
        if regularity is not None:
            base += -5 if regularity >= 0.6 else 5 if regularity <= 0.2 else 0
    except (ImportError, TypeError, ValueError):
        pass
    base = max(0, base)
    return min(45, int(base))


def cold_wake_chance(core_temp_c: float, stage: str = "light_sleep") -> float:
    """夜里冻醒的每10分钟概率；越冷越高，深睡较难醒。"""
    try:
        core = float(core_temp_c)
    except (TypeError, ValueError):
        return 0.0
    if core >= 36.0:
        return 0.0
    chance = max(0.0, min(0.8, (36.0 - core) * 0.25))
    if stage == "deep_sleep":
        chance *= 0.35
    return round(chance, 3)


def choose_wake_style(rng: Any = None) -> str:
    r = rng or random
    return "startled" if r.random() < WAKE_STARTLED_CHANCE else "slow"


_DREAM_SCENES = (
    "站在一片会发光的麦田里，麦穗风一吹就变成小铃铛",
    "走进一间没有尽头的图书馆，书架一层层长到了云里",
    "坐在一辆开往海边的慢车上，窗外下着柠檬色的雨",
    "在厨房煮一锅面，揭开锅盖，飘出来的全是软软的云",
    "和一只会说话的猫坐在屋顶看月亮，它说今晚别急着醒",
    "变成一只鸟落在很高的电线上，看城市一盏盏亮起来",
    "推开一扇门，发现是小时候的教室，黑板上的字游来游去",
    "和看不清脸的人走在雨后的街上，影子被路灯拉得很长",
    "在雪地里捡到一枚会发热的硬币，上面刻着今天的日期",
    "沿着一条很长的走廊慢慢走，墙上挂满了会眨眼的钟",
)
_DREAM_TWISTS = (
    "刚要说话，声音却变成了一串纸飞机。",
    "伸手去摸，指尖碰到的是温热的阳光。",
    "忽然下起薄荷味的小雨，所有影子都开始唱歌。",
    "回头一看，来时的路已经变成一片海。",
    "有人叫我的名字，声音像从很远的水底传上来。",
    "醒来还惦记着那锅面，好像真的偷吃过一口。",
    "所有的钟都一起倒着走，风把我的名字吹成了两半。",
)


def make_dream(rng: Any = None) -> str:
    r = rng or random
    return f"梦见自己{r.choice(_DREAM_SCENES)}；{r.choice(_DREAM_TWISTS)}"
