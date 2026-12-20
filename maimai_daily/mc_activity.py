"""v0.32: keep life.activity in sync with the Minecraft session signal.

The Minecraft bridge writes ``minecraft_session.json`` (in this same data
directory) after each poll.  The daily watcher calls
:func:`sync_minecraft_activity` before computing due hints.  This makes the
observer page's "正在" field and due reminders match the actual game session
without granting rewards or editing her manually-started activities when the
game is not involved.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from .core import Activity

MINECRAFT_ACTIVITY_PREFIX = "在 Minecraft 里玩"
SIGNAL_FILE_NAME = "minecraft_session.json"


def read_mc_session_signal(data_dir: str | Path) -> dict[str, Any] | None:
    try:
        obj = json.loads((Path(data_dir) / SIGNAL_FILE_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    return obj if isinstance(obj, dict) else None


def is_minecraft_activity(activity: Any) -> bool:
    return bool(activity is not None and str(getattr(activity, "text", "")).startswith(
        MINECRAFT_ACTIVITY_PREFIX))


def sync_minecraft_activity(engine: Any, now: float, signal: dict[str, Any] | None) -> dict[str, Any] | None:
    """Apply a MC session signal to LifeState; return a small action summary.

    Never settles/rewards the interrupted activity.  Also never touches an
    unrelated (non-Minecraft) activity when the game session is inactive.
    """
    if not isinstance(signal, dict):
        return None
    state = engine.state
    if state.sleep.stage != "awake":
        return None
    act = state.activity
    active = bool(signal.get("active"))
    if active:
        started = float(signal.get("started_at") or now)
        deadline = float(signal.get("deadline_at") or 0.0)
        budget = int(signal.get("budget_minutes") or 0)
        if deadline > started:
            expected = max(1, int(math.ceil((deadline - started) / 60.0)))
        elif budget > 0:
            expected = max(1, budget)
        else:
            expected = 30
        intent = str(signal.get("intent") or "").strip()[:80]
        text = MINECRAFT_ACTIVITY_PREFIX + ("：" + intent if intent else "")
        if is_minecraft_activity(act) and abs(float(act.started_at) - started) <= 2.0:
            changed = False
            if int(act.expected_minutes) != expected:
                act.expected_minutes = expected
                changed = True
            if text != act.text:
                act.text = text
                changed = True
            return {"action": "updated", "text": text, "expected_minutes": expected} if changed else None
        previous = str(act.text) if act is not None else ""
        if act is not None:
            engine._event(now, "activity_end", f"{act.text}（去玩 Minecraft 了，自动收尾）",
                          outcome="interrupted", reason="minecraft_session_started")
        state.activity = Activity(text, started, expected, 0.6, "chill", 0.6)
        state.phase = "busy"
        state.pending_next_thought = False
        engine._event(now, "activity_start", f"开始{text}，预计{expected}分钟",
                      source="minecraft_sync")
        return {"action": "started", "text": text, "expected_minutes": expected,
                "previous": previous}
    if not is_minecraft_activity(act):
        return None
    engine._event(now, "activity_end", f"{act.text}（Minecraft 下机了）",
                  outcome="game_end", reason="minecraft_session_ended")
    state.activity = None
    state.phase = "awake"
    state.pending_next_thought = True
    return {"action": "ended", "text": str(act.text)}
