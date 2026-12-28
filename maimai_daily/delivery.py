"""Public reminder delivery. Acceptance is an internal queue receipt only."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from . import PLUGIN_ID

logger = logging.getLogger(__name__)


def configured_streams(config: Any) -> tuple[str, ...]:
    streams = config.targets.stream_ids or ()
    return tuple(dict.fromkeys(s.strip() for s in streams if isinstance(s, str) and s.strip()))


def accepted(reply: Any) -> bool:
    if isinstance(reply, bool):
        return reply
    if not isinstance(reply, dict) or reply.get("error"):
        return False
    if reply.get("error_code") not in (None, 0, "0", "") or reply.get("retcode") not in (None, 0, "0"):
        return False
    status = str(reply.get("status") or "").strip().lower()
    if status and status not in {"queued", "accepted", "ok", "success"}:
        return False
    flags = [reply[k] for k in ("success", "queued", "accepted", "ok", "result", "delivered") if k in reply]
    if flags:
        return all(flag is True for flag in flags)
    return bool(status or reply.get("task_id"))


async def submit_reminder(owner: Any, intent: str, reason: str) -> bool:
    delivered = False
    for stream in configured_streams(owner.config):
        try:
            reply = await asyncio.wait_for(owner.ctx.maisaka.proactive.trigger(
                stream_id=stream, intent=intent, reason=reason, metadata={"source": PLUGIN_ID},
            ), timeout=15)
        except Exception as exc:
            logger.warning("Reminder failed kind=%s error=%s", reason, type(exc).__name__)
            continue
        ok = accepted(reply)
        logger.info("Reminder kind=%s accepted=%s", reason, ok)
        delivered |= ok
    return delivered
