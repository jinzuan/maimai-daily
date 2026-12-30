"""v0.80: 醒后睡眠消息抽样——不看全部；想全读可自己按段读。"""
from __future__ import annotations

import math
import random
from typing import Any

from .delivery import configured_streams
from .timeutil import local_dt

try:
    from maibot_sdk import Tool
except ImportError:
    def Tool(*args: Any, **kwargs: Any):
        def deco(fn):
            return fn
        return deco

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
    info = m.get("message_info")
    user = info.get("user_info") if isinstance(info, dict) else None
    uinfo = user if isinstance(user, dict) else {}
    try:
        ts = float(m.get("timestamp") or m.get("time") or 0)
    except (TypeError, ValueError):
        return None
    if ts <= 0:
        return None
    raw = m.get("raw_message")
    if not isinstance(raw, list):
        raw = []
    has_reply = any(isinstance(s, dict) and s.get("type") == "reply" for s in raw)
    text = _text_from_segments(raw) if has_reply else str(m.get("processed_plain_text") or "")
    text = " ".join(text.split()).strip()
    if not text:
        return None
    who = str(uinfo.get("user_cardname") or uinfo.get("user_nickname") or "群友")
    return {"ts": ts, "who": who, "text": text, "message_id": str(m.get("message_id") or "")}


def _matches_group_stream(message: dict, stream: str) -> bool:
    """宿主可能只返回正文。若明确带会话信息，必须和查询目标一致。"""
    for layer in (message, message.get("message_info", {})):
        if not isinstance(layer, dict):
            return False
        if any(k in layer and layer[k] != stream for k in ("stream_id", "session_id", "chat_id")):
            return False
        if (layer.get("is_private") or layer.get("is_group") is False
                or str(layer.get("message_type", "")).strip().lower() == "private"
                or ("group_info" in layer and not layer["group_info"])):
            return False
    return True


def _extract_messages(result: Any) -> list[dict[str, Any]] | None:
    if isinstance(result, dict):
        if (result.get("success", True) is not True or result.get("error")
                or result.get("retcode") not in (None, 0, "0")
                or result.get("error_code") not in (None, 0, "0", "")
                or str(result.get("status") or "").strip().lower() not in ("", "ok", "success")):
            return None
        result = result.get("messages")
    if not isinstance(result, list) or any(not isinstance(row, dict) for row in result):
        return None
    return result


def _review_stream(config: Any, kwargs: dict[str, Any]) -> str:
    targets = configured_streams(config)
    sources = [kwargs[k] for k in ("stream_id", "session_id", "chat_id") if k in kwargs]
    if any(not isinstance(source, str) or not source.strip() for source in sources):
        return ""
    supplied = {source.strip() for source in sources}
    if not supplied and len(targets) == 1:
        return targets[0]
    if len(supplied) == 1 and supplied.issubset(targets):
        return supplied.pop()
    return ""


def _sleep_window(st: Any) -> tuple[float, float]:
    log = st.sleep_log
    if not isinstance(log, list) or not log or not isinstance(log[-1], dict):
        return 0.0, 0.0
    try:
        start, end = float(log[-1]["start"]), float(log[-1]["end"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return 0.0, 0.0
    return (start, end) if 0 < start < end and math.isfinite(end) else (0.0, 0.0)


class WakeReview:
    """等待宿主查询、投递期间，配置和最近一次醒来都可能变化。"""

    def __init__(self, owner, svc, st):
        self.owner = owner
        self.svc = svc
        self.state = st
        self.wake_at = st.last_wake_at
        self.window = _sleep_window(st)
        self.streams = configured_streams(owner.config)

    def current(self) -> bool:
        st = self.state
        return (self.owner._service is self.svc and self.owner.config.plugin.enabled
                and not getattr(self.svc, "closed", False)
                and self.svc.engine.state is st and st.sleep.stage == "awake"
                and st.last_wake_at == self.wake_at and _sleep_window(st) == self.window
                and configured_streams(self.owner.config) == self.streams)

    def resolve(self) -> bool:
        """只记停止提醒的时间，不保存历史内容。"""
        previous = self.state.sleep_review_resolved_at
        if self.wake_at <= previous:
            return True
        self.state.sleep_review_resolved_at = self.wake_at
        try:
            self.svc.save()
        except (OSError, ValueError, RuntimeError, TypeError):
            self.state.sleep_review_resolved_at = previous
            return False
        return True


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
            # 宿主异常可能包含原消息或会话标识。
            return None
        if isinstance(result, dict) and not _matches_group_stream(result, stream_id):
            return None
        return _extract_messages(result)

    async def _sleep_unread_messages(self, svc: Any, stream: str) -> tuple[list[dict[str, Any]], float, float] | None:
        """Return only complete pages from this session and this sleep interval."""
        st = svc.engine.state
        review = WakeReview(self, svc, st)
        start, end = review.window
        if not start or stream not in review.streams or not review.current():
            return None
        key = (stream, start, end, review.wake_at)
        cache = getattr(self, "_sleep_unread_cache", None)
        if (cache and cache.get("service") is svc and cache.get("state") is st
                and cache["key"] == key):
            return cache["rows"], start, end

        found = {}
        stop = end
        while stop > start:
            page = await self._sleep_history_query(stream, start, stop, PAGE_SIZE, "latest")
            if page is None or not review.current():
                return None
            if not page:
                break
            # Advance even when a page contains nothing but filtered notifications.
            full = len(page) >= PAGE_SIZE
            if full:
                try:
                    earliest = min(float(m.get("timestamp") or m.get("time") or 0) for m in page)
                except (ValueError, TypeError):
                    return None
                if not start <= earliest <= stop:
                    return None
                tied = await self._sleep_history_query(stream, earliest, earliest, 0, "earliest")
                if tied is None or not review.current():
                    return None
                page = page + tied
                stop = math.nextafter(earliest, -math.inf)
            for message in page:
                if not _matches_group_stream(message, stream):
                    continue
                item = _normalize_message(message)
                if item is not None and start <= item["ts"] <= end:
                    ident = item["message_id"] or (item["ts"], item["who"], item["text"])
                    found.setdefault(ident, item)
            if not full:
                break

        rows = sorted(found.values(), key=lambda m: (m["ts"], m["message_id"]))
        self._sleep_unread_cache = {"service": svc, "state": st, "key": key, "rows": rows}
        return rows, start, end

    @Tool(
        "life_sleep_unread",
        brief_description="醒后补看睡时群聊：抽样/粗览30-60条，感兴趣再细看",
        detailed_description=("只在醒来后用。睡着期间的消息不会全塞进你当前上下文；"
                              "单目标会话可用 action=skip 停止本次补读提醒，不查询消息，之后仍可主动查看。"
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
            "action": {"type": "string", "description": "samples（默认）/ read（细看≤30）/ skim（粗览≤60）/ skip"},
            "segment_id": {"type": "integer", "description": "read 的抽样段号，从0开始（可改用start/end）"},
            "start": {"type": "integer", "description": "read/skim 的起始序号（含），从1开始"},
            "end": {"type": "integer", "description": "read/skim 的结束序号（含），从1开始"},
            "offset": {"type": "integer", "description": "samples 换一组抽样，默认0"},
        },
    )
    async def tool_life_sleep_unread(self, action: str = "samples", segment_id: int = -1,
                                     offset: int = 0, start: int | None = None,
                                     end: int | None = None, **kwargs: Any) -> dict[str, Any]:
        svc, err = self._service_or_error()
        if err:
            return err
        if svc.engine.state.sleep.stage != "awake":
            return {"success": False, "description": "sleeping",
                    "error": "还在睡着，不能看；醒来再说。"}
        stream = _review_stream(self.config, kwargs)
        if not stream:
            return {"success": False, "description": "sleep_unread_no_stream",
                    "error": "无法确定获准补读的当前会话。"}
        review = WakeReview(self, svc, svc.engine.state)
        if str(action).strip().lower() == "skip":
            if len(review.streams) != 1:
                return {"success": False, "description": "sleep_unread_no_stream",
                        "error": "仅配置一个目标会话时才能跳过本次提醒。"}
            if (type(review.wake_at) not in (int, float) or not 0 < review.wake_at <= svc.clock()
                    or not review.current() or not 0 <= review.state.sleep_review_resolved_at <= review.wake_at
                    or (review.state.sleep_log and review.window[1] != review.wake_at)):
                return {"success": False, "description": "sleep_unread_no_wake",
                        "error": "无法确认本次醒来，未更改提醒。"}
            if not review.resolve():
                return {"success": False, "description": "state_error", "state_saved": False,
                        "error": "未能保存，稍后可重试 skip。"}
            return {"success": True, "description": "sleep_unread_skipped",
                    "content": "本次醒来不再提醒补读。没有查询群消息，之后仍可主动查看。"}
        if not svc.engine.state.sleep_log and not svc.engine.state.last_wake_at:
            return {"success": True, "description": "sleep_unread_empty", "content": "还没有上一段睡眠记录。"}
        history = await self._sleep_unread_messages(svc, stream)
        if history is None or not review.current():
            return {"success": False, "description": "sleep_unread_query_failed",
                    "error": "暂时读不到完整的睡眠消息，可稍后再试。"}
        rows, sleep_start, sleep_end = history
        result = self._review_result(rows, sleep_start, sleep_end, action, segment_id, offset, start, end)
        if result["success"] and not review.resolve():
            result["state_saved"] = False
        return result

    @staticmethod
    def _review_result(rows: list[dict[str, Any]], sleep_start: float, sleep_end: float, action: str,
                       segment_id: int, offset: int, start: int | None, end: int | None) -> dict[str, Any]:
        a = str(action or "samples").strip().lower()
        if a not in ("read", "skim", "samples"):
            return {"success": False, "description": "bad_action", "error": "action 只能是 samples / read / skim / skip。"}
        if not rows:
            return {"success": True, "description": "sleep_unread_empty",
                    "content": "上一段睡眠里没有可读的群消息。"}
        segs = _chunk_messages(rows)
        if a == "samples":
            try:
                offset = int(offset)
            except (ValueError, TypeError):
                return {"success": False, "description": "bad_offset", "error": "offset 要整数。"}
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
                         f"换一组抽样 action='samples' offset={offset + 1}。")
            return {"success": True, "description": "sleep_unread_samples",
                    "content": "\n".join(lines), "total": len(rows),
                    "segment_count": len(segs), "segment_size": SEGMENT_SIZE, "samples": samples}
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
