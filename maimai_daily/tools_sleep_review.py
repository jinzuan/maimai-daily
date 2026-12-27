"""v0.80: 醒后睡眠消息抽样——不看全部；想全读可自己按段读。"""
from __future__ import annotations

import logging
import math
import random
from typing import Any

from .timeutil import local_dt

try:
    from maibot_sdk import Tool
except ImportError:
    def Tool(*args: Any, **kwargs: Any):
        def deco(fn):
            return fn
        return deco

logger = logging.getLogger(__name__)
SEGMENT_SIZE = 12
SAMPLE_COUNT = 4
MAX_READ = 30
MAX_SKIM = 60
SKIM_DEFAULT = 50
SKIM_CHARS = 80
PAGE_SIZE = 200
PREVIEW_CHARS = 90
READ_CHARS = 400


def _fmt_ts(ts: float) -> str:
    try:
        return local_dt(float(ts)).strftime("%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return "?"


def _text_from_segments(raw_message: Any) -> str:
    parts: list[str] = []
    for seg in raw_message or []:
        if not isinstance(seg, dict):
            continue
        stype = seg.get("type")
        data = seg.get("data")
        if stype == "text" and isinstance(data, str):
            parts.append(data)
        elif stype == "at" and isinstance(data, dict):
            name = data.get("target_user_cardname") or data.get("target_user_nickname")
            if name:
                parts.append(f"@{name}")
    return " ".join(parts).strip()


def _normalize_message(m: Any) -> dict[str, Any] | None:
    if not isinstance(m, dict) or m.get("is_command") or m.get("is_notify"):
        return None
    info = m.get("message_info") or {}
    uinfo = info.get("user_info") or {}
    try:
        ts = float(m.get("timestamp") or m.get("time") or 0)
    except (TypeError, ValueError):
        return None
    if ts <= 0:
        return None
    raw = m.get("raw_message") or []
    has_reply = any(isinstance(s, dict) and s.get("type") == "reply" for s in raw)
    text = _text_from_segments(raw) if has_reply else str(m.get("processed_plain_text") or "")
    text = " ".join(text.split()).strip()
    if not text:
        return None
    who = str(uinfo.get("user_cardname") or uinfo.get("user_nickname") or "群友")
    return {"ts": ts, "who": who, "text": text, "message_id": str(m.get("message_id") or "")}


def _extract_messages(result: Any) -> list[dict[str, Any]]:
    if isinstance(result, list):
        return [x for x in result if isinstance(x, dict)]
    if isinstance(result, dict) and result.get("success") is not False:
        val = result.get("messages")
        if isinstance(val, list):
            return [x for x in val if isinstance(x, dict)]
    return []


def _chunk_messages(rows: list[dict[str, Any]], size: int = SEGMENT_SIZE) -> list[list[dict[str, Any]]]:
    return [rows[i:i + size] for i in range(0, len(rows), size)]


def _sample_segment_ids(count: int, start_ts: float = 0.0, offset: int = 0) -> list[int]:
    if count <= 0:
        return []
    if count <= SAMPLE_COUNT:
        return list(range(count))
    rng = random.Random(f"{int(start_ts)}:{int(offset)}")
    return sorted(rng.sample(range(count), SAMPLE_COUNT))


def _short_text(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + "…"


def _sample_block(seg: list[dict[str, Any]]) -> list[str]:
    if not seg:
        return []
    rows = [seg[0]]
    if len(seg) > 1:
        rows.append(seg[-1])
    return [f"{_fmt_ts(x['ts'])} {x['who']}：{_short_text(x['text'], PREVIEW_CHARS)}"
            for x in rows]


class SleepReviewToolsMixin:
    async def _sleep_history_query(self, stream_id: str, start: float, end: float,
                                   limit: int, limit_mode: str) -> list[dict[str, Any]] | None:
        try:
            result = await self.ctx.message.get_by_time_in_chat(
                stream_id, start_time=float(start), end_time=float(end), limit=limit,
                limit_mode=limit_mode, filter_mai=True, filter_command=True)
        except Exception:
            self._sleep_unread_query_error = "exception"
            logger.warning("sleep unread query failed", exc_info=True)
            return None
        if isinstance(result, dict) and result.get("success") is False:
            self._sleep_unread_query_error = str(result.get("error") or "capability_error")[:200]
            logger.warning("sleep unread query rejected: %s", self._sleep_unread_query_error)
            return None
        return _extract_messages(result)

    async def _sleep_unread_messages(self, st: Any) -> tuple[list[dict[str, Any]], float, float]:
        """分页取上一段睡眠区间全部可读消息；按 message_id 去重，缓存同一区间。"""
        log = (getattr(st, "sleep_log", None) or [])[-1:] or [{}]
        row = log[0] if isinstance(log[0], dict) else {}
        try:
            start = float(row.get("start") or 0.0)
            end = float(row.get("end") or 0.0)
        except (TypeError, ValueError):
            return [], 0.0, 0.0
        if start <= 0 or end <= start:
            return [], 0.0, 0.0
        targets = [str(x).strip() for x in (getattr(self.config.targets, "stream_ids", None) or [])
                   if str(x).strip()]
        self._sleep_unread_query_error = ""
        key = (round(start, 3), round(end, 3), tuple(targets))
        cache = getattr(self, "_sleep_unread_cache", None)
        if isinstance(cache, dict) and cache.get("key") == key:
            return cache["rows"], start, end
        out_by: dict[str, dict[str, Any]] = {}
        for stream_id in targets:
            stop = float(end)
            while stop > start:
                raw_rows = await self._sleep_history_query(
                    stream_id, start, stop, PAGE_SIZE, "latest")
                if raw_rows is None:
                    break
                rows = [n for n in (_normalize_message(x) for x in raw_rows) if n is not None]
                for row in rows:
                    out_by.setdefault(str(row.get("message_id") or
                                          f"{row['ts']}|{row['who']}|{row['text']}"), row)
                if not rows:
                    break
                earliest = min(float(x["ts"]) for x in rows)
                if len(raw_rows) < PAGE_SIZE:
                    break
                # limit might cut in the middle of one timestamp; pull that whole tie group
                same_rows = await self._sleep_history_query(
                    stream_id, earliest, earliest, 0, "earliest")
                if same_rows is not None:
                    for raw in same_rows:
                        norm = _normalize_message(raw)
                        if norm is not None:
                            out_by.setdefault(str(norm.get("message_id") or
                                                  f"{norm['ts']}|{norm['who']}|{norm['text']}"), norm)
                if earliest <= start:
                    break
                nxt = math.nextafter(earliest, float("-inf"))
                if nxt >= stop:
                    break
                stop = nxt
        out = list(out_by.values())
        out.sort(key=lambda x: (float(x["ts"]), str(x.get("message_id") or "")))
        self._sleep_unread_cache = {"key": key, "rows": out}
        return out, start, end

    @Tool(
        "life_sleep_unread",
        brief_description="醒后补看睡时群聊：抽样/粗览30-60条，感兴趣再细看",
        detailed_description=("只在醒来后用。睡着期间的消息不会全塞进你当前上下文；"
                              "life_sleep_unread 默认 action=samples 会从整个睡眠区间抽4段预览，"
                              "按时间顺序从1到N编号，你可以读任意范围（如 start=20 end=30），"
                              "看完再读下一段或扩回来都行，没有规定要全读——没兴趣就停，"
                              "不想看可以只看醒来时已经带上的最近消息。"
                              "action=read + start/end 读选中的范围（一次最多30条；也可用原segment_id）；"
                              "action=skim 粗览（默认前50条，可 start/end 最多60条，每条只留80字）"
                              "可据此自己写粗略总结，觉得感兴趣再用read细看；"
                              "每条带 message_id；想回哪条就用 reply 工具 msg_id=那个 message_id。"
                              "action=samples + offset 换一组抽样。"),
        parameters={
            "action": {"type": "string", "description": "samples（默认）/ read（细看≤30）/ skim（粗览≤60）"},
            "segment_id": {"type": "integer", "description": "read 的抽样段号，从0开始（可改用start/end）"},
            "start": {"type": "integer", "description": "read/skim 的起始序号（含），从1开始"},
            "end": {"type": "integer", "description": "read/skim 的结束序号（含），从1开始"},
            "offset": {"type": "integer", "description": "samples 换一组抽样，默认0"},
        },
    )
    async def tool_life_sleep_unread(self, action: str = "samples", segment_id: int = -1,
                                     offset: int = 0, start: int | None = None,
                                     end: int | None = None, **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err:
            return err
        if svc.engine.state.sleep.stage != "awake":
            return {"success": False, "description": "sleeping",
                    "error": "还在睡着，不能看；醒来再说。"}
        rows, sleep_start, sleep_end = await self._sleep_unread_messages(svc.engine.state)
        _qerr = str(getattr(self, "_sleep_unread_query_error", "") or "")
        if not rows and _qerr:
            return {"success": False, "description": "sleep_unread_query_failed",
                    "error": f"睡眠未读暂时读不到：{_qerr[:120]}"}
        _st = svc.engine.state
        _wake = float(_st.last_wake_at or 0.0)
        if _wake > float(getattr(_st, "sleep_review_resolved_at", 0.0) or 0.0):
            _st.sleep_review_resolved_at = _wake
            svc.save()
        if not rows:
            return {"success": True, "description": "sleep_unread_empty",
                    "content": "上一段睡眠里没有可读的群消息。"}
        segs = _chunk_messages(rows)
        a = str(action or "samples").strip().lower()
        if a == "samples":
            ids = _sample_segment_ids(len(segs), sleep_start, offset)
            lines = [f"你睡着时（{_fmt_ts(sleep_start)}到{_fmt_ts(sleep_end)}）共 {len(rows)} 条，"
                     f"按{SEGMENT_SIZE}条一段分成 {len(segs)} 段。现在只抽 {len(ids)} 段给你看个大概；"
                     "不用全看，你自己挑。"]
            samples = []
            for sid in ids:
                s_i = sid * SEGMENT_SIZE + 1
                e_i = min(len(rows), (sid + 1) * SEGMENT_SIZE)
                pv = _sample_block(segs[sid])
                samples.append({"segment_id": sid, "start": s_i, "end": e_i,
                                "count": len(segs[sid]), "preview": pv})
                lines.append(f"第{s_i}-{e_i}条： " + " / ".join(pv))
            lines.append("想看哪段就 action='read' start=起始序号 end=结束序号（一次最多30条；"
                         f"序号1..{len(rows)}，想看多少、要不要扩回来都随你）；"
                         "想全读就一段段来，不看也行。"
                         f"换一组抽样 action='samples' offset={int(offset) + 1}。")
            return {"success": True, "description": "sleep_unread_samples",
                    "content": "\n".join(lines), "total": len(rows),
                    "segment_count": len(segs), "segment_size": SEGMENT_SIZE, "samples": samples}
        if a in ("read", "skim"):
            total = len(rows)
            is_skim = a == "skim"
            if start is not None or end is not None or is_skim:
                default_len = SKIM_DEFAULT if is_skim else SEGMENT_SIZE
                cap = MAX_SKIM if is_skim else MAX_READ
                try:
                    lo = int(start) if start is not None else 1
                    hi = int(end) if end is not None else lo + default_len - 1
                except (TypeError, ValueError):
                    return {"success": False, "description": "bad_range", "error": "start/end 要整数。"}
                lo, hi = max(1, lo), min(total, hi)
                if lo > hi:
                    return {"success": False, "description": "bad_range",
                            "error": f"范围要在1到{total}之间。"}
                if hi - lo + 1 > cap:
                    return {"success": False, "description": "range_too_large",
                            "error": f"一次最多{cap}条；把 end 调小或分几次读。"}
                chosen = list(range(lo - 1, hi))
                label = f"第{lo}-{hi}条"
            else:
                try:
                    sid = int(segment_id)
                except (TypeError, ValueError):
                    sid = -1
                if sid < 0 or sid >= len(segs):
                    return {"success": False, "description": "bad_segment",
                            "error": f"段号要在0到{len(segs) - 1}之间；也可以直接 start/end 序号。"}
                chosen = list(range(sid * SEGMENT_SIZE, min(total, (sid + 1) * SEGMENT_SIZE)))
                label = f"第{chosen[0] + 1}-{chosen[-1] + 1}条"
            if is_skim:
                out = [{"index": i + 1, "time": _fmt_ts(rows[i]["ts"]), "who": rows[i]["who"],
                        "text": _short_text(rows[i]["text"], SKIM_CHARS),
                        "message_id": rows[i]["message_id"]} for i in chosen]
                lines = [f"{label}粗览（共{len(out)}条；总{total}条）：每条只留前{SKIM_CHARS}字，"
                         "给你写粗略总结用，不是完整原话。"]
                lines += [f"[{x['index']}] {x['time']} {x['who']}：{x['text']}" for x in out]
                lines.append("觉得哪段有意思就 action='read' start=... end=... 细看原话（≤30条）；"
                             "想换范围再 skim。")
                nxt = chosen[-1] + 1
                return {"success": True, "description": "sleep_unread_skim",
                        "content": "\n".join(lines), "messages": out, "total": total,
                        "next_start": nxt if nxt <= total else None}
            out = [{"index": i + 1, "time": _fmt_ts(rows[i]["ts"]), "who": rows[i]["who"],
                    "text": _short_text(rows[i]["text"], READ_CHARS),
                    "message_id": rows[i]["message_id"]} for i in chosen]
            lines = [f"{label}（共{len(out)}条；完整总{total}条。序号按时间从1开始）："]
            lines += [f"[{x['index']}] {x['time']} {x['who']}：{x['text']}（msg_id={x['message_id']}）"
                      for x in out]
            lines.append("想回其中哪条：用 reply 工具，msg_id 填那条的 message_id（就是引用/@回复给那个人），"
                         "不用回全部；想看下一段就再 read 换 start/end（可重叠扩看）。")
            nxt = chosen[-1] + 1
            return {"success": True, "description": "sleep_unread_segment",
                    "content": "\n".join(lines), "messages": out, "total": total,
                    "next_start": nxt if nxt <= total else None}
        return {"success": False, "description": "bad_action", "error": "action 只能是 samples / read / skim。"}
