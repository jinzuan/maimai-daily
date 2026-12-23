"""v0.62 minimal read-only hook bus (only documented events; payload is a copy)."""
from __future__ import annotations

import copy
import inspect
from typing import Any, Callable

HOOK_EVENTS = ("day_rollover",)


class HookBus:
    def __init__(self) -> None:
        self._subscribers: dict[str, list[Callable[[dict[str, Any]], Any]]] = {}

    def register(self, event: str, callback: Callable[[dict[str, Any]], Any]) -> None:
        if event not in HOOK_EVENTS:
            raise ValueError("unknown_hook_event")
        if not callable(callback):
            raise TypeError("hook_callback_required")
        if inspect.iscoroutinefunction(callback):
            raise TypeError("async_hook_callback_unsupported")
        subscribers = self._subscribers.setdefault(event, [])
        if len(subscribers) >= 20:
            raise ValueError("hook_subscribers_limit")
        subscribers.append(callback)

    def emit(self, event: str, payload: dict[str, Any]) -> list[Any]:
        if event not in HOOK_EVENTS:
            raise ValueError("unknown_hook_event")
        results = []
        for callback in list(self._subscribers.get(event, [])):
            try:
                results.append(callback(copy.deepcopy(payload)))
            except Exception:
                continue
        return results

    def has_subscribers(self, event: str) -> bool:
        return bool(self._subscribers.get(event))

    def snapshot(self) -> dict[str, list[Callable[[dict[str, Any]], Any]]]:
        return {event: list(callbacks) for event, callbacks in self._subscribers.items()}

    def restore(self, snapshot: dict[str, list[Callable[[dict[str, Any]], Any]]]) -> None:
        self._subscribers = {event: list(callbacks)
                             for event, callbacks in snapshot.items()}
