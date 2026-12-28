"""睡眠消息门：@/私聊达阈值叫醒；睡时不入planner，醒后可用 life_sleep_unread 抽样读原文。"""
from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Any

from . import PLUGIN_ID
from .mood_reasons import record_mood_delta

try:
    from maibot_sdk import HookHandler
except ImportError:
    def HookHandler(*args: Any, **kwargs: Any):
        def deco(fn):
            return fn
        return deco

logger = logging.getLogger(__name__)
MENTION_WAKE_NEED = {"dozing": 3, "light_sleep": 3, "rem_sleep": 2,
                     "deep_sleep": 6}
_SLEEP_MASK = ("你正在睡觉。不要看群消息，也不用回复；继续休息。"
               "只有被叫醒时才处理。")
_WAKE_MARKER = f'plugin_id="{PLUGIN_ID}"'


def _item_timestamp(item: dict[str, Any]) -> float:
    try:
        return datetime.fromisoformat(str((item.get("meta") or {}).get("timestamp") or "")).timestamp()
    except (TypeError, ValueError, OSError):
        return 0.0


def _mask_sleep_default_items(items: list[Any],
                              sleep_started_at: float = 0.0) -> tuple[list[Any], bool]:
    """睡眠期planner只见遮蔽提示 + 每日琐事自己的叫醒提醒，其他上下文全不看。"""
    allowed: list[Any] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        texts = [str(x.get("text") or "") for x in (item.get("parts") or [])
                 if isinstance(x, dict) and x.get("type") == "text"]
        joined = "\n".join(texts)
        if ("<plugin_proactive_task" in joined and _WAKE_MARKER in joined
                and _item_timestamp(item) >= float(sleep_started_at or 0.0)):
            allowed.append(item)
    mask = {"item_type": "SystemMessageItem",
            "meta": {"item_id": f"suda-sleep-mask-{time.time_ns()}",
                     "logical_turn_id": None, "timestamp": datetime.now().isoformat()},
            "parts": [{"type": "text", "text": _SLEEP_MASK}]}
    return [mask, *allowed], bool(allowed)


def _apply_sleep_mood_penalty(st, now, penalty, note):
    """打断的烦躁有 0.2 底，不把 mood 无限堆到 0。"""
    before = float(st.mood)
    after = max(0.0, before - penalty)
    if before > 0.2:
        after = max(0.2, after)
    st.mood = after
    record_mood_delta(st, now, before, "sleep_interrupted", note)


def _nested_truthy(message: dict[str, Any], key: str) -> bool:
    if message.get(key):
        return True
    for layer in ("message_info", "message", "raw_message"):
        sub = message.get(layer)
        if isinstance(sub, dict) and sub.get(key):
            return True
    return False


def _group_id(message: dict[str, Any]) -> str:
    direct = message.get("group_id")
    if direct:
        return str(direct)
    info = message.get("message_info")
    if isinstance(info, dict):
        group = info.get("group_id") or info.get("group_info")
        if isinstance(group, dict):
            group = group.get("group_id")
        if group:
            return str(group)
    return ""


class SleepCatchupMixin:
    @HookHandler(
        "chat.receive.after_process",
        name="daily_life_sleep_catchup_hook",
        description="睡眠计数@/私聊并达阈值叫醒；本hook只观察不abort，不拦每日总结历史",
    )
    async def on_message_sleep_catchup_hook(self, message: Any = None, **kwargs: Any) -> dict:
        await self.on_message_sleep_catchup(message=message, **kwargs)
        return {"action": "continue"}

    @HookHandler("maisaka.reply.before_post_process",
                 name="daily_life_sleep_reply_gate")
    async def block_reply_while_sleeping(self, session_id: str = "", **kwargs: Any) -> dict:
        svc, err = self._service_or_error()
        if err or svc is None:
            return {"action": "continue"}
        if svc.engine.state.sleep.stage == "awake":
            return {"action": "continue"}
        logger.info("sleep reply gate aborted a reply while %s",
                    svc.engine.state.sleep.stage)
        return {"action": "abort"}

    @HookHandler("maisaka.planner.before_request",
                 name="daily_life_sleep_planner_gate")
    async def gate_sleep_planner_context(self, items: Any = None, **kwargs: Any) -> dict:
        svc, err = self._service_or_error()
        if err or svc is None or svc.engine.state.sleep.stage == "awake":
            return {"action": "continue"}
        if not isinstance(items, list):
            return {"action": "continue"}
        masked, allowed = _mask_sleep_default_items(
            items, float(getattr(svc.engine.state.sleep, "started_at", 0.0) or 0.0))
        out = {**kwargs, "items": masked}
        if not allowed:
            out["tool_definitions"] = []
        return {"action": "continue", "modified_kwargs": out}

    async def on_message_sleep_catchup(self, message: Any = None, **kwargs: Any) -> dict:
        if not isinstance(message, dict) or not self.config.plugin.enabled:
            return {"intercepted": False}
        if message.get("is_command"):
            return {"intercepted": False}
        svc, err = self._service_or_error()
        if err or svc is None:
            return {"intercepted": False}
        st = svc.engine.state
        if st.sleep.stage == "awake":
            return {"intercepted": False}
        text = str(message.get("processed_plain_text") or message.get("plain_text") or "")
        if not text.strip():
            return {"intercepted": True}
        mentioned = (_nested_truthy(message, "is_mentioned") or _nested_truthy(message, "is_at")
                     or _nested_truthy(message, "is_at_me") or _nested_truthy(message, "at_me"))
        private = _nested_truthy(message, "is_private") or not _group_id(message)
        if not (mentioned or private):
            return {"intercepted": True}
        now = time.time()
        reason = "群聊里有人@她" if mentioned else "私聊消息"
        stage_before = str(st.sleep.stage)
        near_onset = stage_before == "dozing"
        mention_count = 0
        if private:
            woke = svc.engine.interrupt_sleep(now, reason)
        else:
            st.sleep_mentions = [float(x) for x in (st.sleep_mentions or [])
                                  if now - float(x) <= 600.0]
            st.sleep_mentions.append(now)
            del st.sleep_mentions[:-20]
            need = MENTION_WAKE_NEED.get(str(st.sleep.stage), 3)
            mention_count = len(st.sleep_mentions)
            if len(st.sleep_mentions) >= need:
                woke = svc.engine.interrupt_sleep(
                    now, f"{reason}，10分钟内{len(st.sleep_mentions)}次", force=True)
            else:
                woke = False
        if not woke:
            if not private:
                if near_onset:
                    if st.sleep.stage_until is not None:
                        st.sleep.stage_until += 180.0
                        if (st.sleep.expected_wake_at is not None
                                and st.sleep.stage_until > st.sleep.expected_wake_at):
                            st.sleep.stage_until = st.sleep.expected_wake_at
                    _apply_sleep_mood_penalty(st, now, 0.03,
                                              "快睡着时被@打断，很烦躁")
                svc.save()
            return {"intercepted": True}
        st.sleep_catchup.append({"ts": now, "kind": "mention" if mentioned else "private",
                                 "chars": min(2000, len(text))})
        st.sleep_mentions = []
        penalty = 0.02 + min(0.02, 0.003 * max(0, mention_count - 2))
        if near_onset:
            penalty += 0.03
        if near_onset:
            note = "快睡着时被消息吵醒，很烦躁"
        else:
            note = ("被连续@吵醒，有点烦" if mention_count
                    else "睡着被私聊叫醒，有点烦")
        _apply_sleep_mood_penalty(st, now, penalty, note)
        del st.sleep_catchup[:-30]
        svc.save()
        logger.info("sleep interrupted by message (%s, chars=%s); catch-up summary stored",
                    reason, min(2000, len(text)))
        return {"intercepted": False}
