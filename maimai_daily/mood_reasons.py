"""把 mood 的变化记成可解释的小日志（source/reason/before/after/delta）。"""
from __future__ import annotations

from typing import Any


def record_mood_delta(state: Any, now: float, before: float,
                      source: str, reason: str) -> dict[str, Any] | None:
    after = float(getattr(state, "mood", 0.0))
    delta = round(after - float(before), 4)
    if abs(delta) < 0.001:
        return None
    logs = getattr(state, "mood_reasons", None)
    if not isinstance(logs, list):
        logs = []
        state.mood_reasons = logs
    entry = {"ts": float(now), "source": str(source)[:30],
             "reason": str(reason)[:160], "before": round(float(before), 4),
             "after": round(after, 4), "delta": delta}
    logs.append(entry)
    del logs[:-60]
    return entry
