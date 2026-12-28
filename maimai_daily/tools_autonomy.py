"""分享/主动/约定/主动找人工具 mixin（从 tools_life.py 拆出，保持可维护性）。"""
from __future__ import annotations

import asyncio
from datetime import datetime
import logging
import os
from pathlib import Path
import re
import time
from threading import Lock
from typing import Any

from maibot_sdk import Tool

from maimai_daily.schedule import share_event_candidate, outreach_eligible
from maimai_daily.timeutil import owner_tz, local_dt

logger = logging.getLogger(__name__)

_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}


def _qzone_image_roots(plugin: Any) -> dict[str, Path]:
    env = str(os.environ.get("VM_ACCEPTED_DIR") or "").strip()
    vm_accepted = (Path(env) if env
                   else Path(plugin._data_dir()).parent / "vm-sandbox" / "accepted")
    return {"sticker": Path(plugin._data_dir()) / "qzone_stickers",
            "vm": vm_accepted}


def _list_qzone_images(plugin: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for source, root in _qzone_image_roots(plugin).items():
        try:
            files = [p for p in root.iterdir() if p.is_file() and p.suffix.lower() in _IMAGE_EXTS]
            files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        except OSError:
            continue
        for path in files[:20]:
            rows.append({"ref": f"{source}:{path.name}", "source": source,
                         "name": path.name, "bytes": path.stat().st_size})
    return rows


def _resolve_qzone_image(plugin: Any, ref: str) -> tuple[bytes | None, str]:
    source, _, name = str(ref or "").partition(":")
    root = _qzone_image_roots(plugin).get(source)
    if root is None:
        return None, "image_ref 要像 sticker:名字 或 vm:文件名；先 life_qzone_images action=list 看。"
    if not name or name != Path(name).name or Path(name).suffix.lower() not in _IMAGE_EXTS:
        return None, "image_ref 文件名不合法（不能带路径，只能是图片）。"
    path = root / name
    try:
        if not path.is_file():
            return None, "没有这张图；先 life_qzone_images action=list 看可用配图。"
        if path.stat().st_size > 8 * 1024 * 1024:
            return None, "配图超过8MB，太大了。"
        return path.read_bytes(), ""
    except OSError:
        return None, "读取配图失败。"


def _share_norm(text: Any) -> str:
    return re.sub(r"[\W_]+", "", str(text).casefold())


def _share_text_duplicate(text: str, recent: list[str]) -> bool:
    """最近说说里已有相同/高度包含的文案则视为重复（短文本只判完全相等）."""
    n = _share_norm(text)
    if len(n) < 2:
        return False
    for old in recent:
        o = _share_norm(old)
        if n == o:
            return True
        if min(len(n), len(o)) >= 12 and (n in o or o in n):
            return True
    return False


def _login_user_id(reply: Any) -> str:
    if not isinstance(reply, dict):
        return ""
    data = reply.get("data") if isinstance(reply.get("data"), dict) else reply
    return str(data.get("user_id") or data.get("uin") or data.get("self_id") or "").strip()


async def _maizone_recent_texts(call: Any) -> list[str]:
    """读取自己的最近8条说说；登录号/接口不可用就返回[]让分享放行。"""
    try:
        login = await asyncio.wait_for(call("adapter.napcat.system.get_login_info"), timeout=8.0)
    except (asyncio.TimeoutError, OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError):
        return []
    uid = _login_user_id(login)
    if not uid:
        return []
    try:
        reply = await asyncio.wait_for(
            call("internetsb.maizone.get_feeds_list_api", target_qq=uid, num=8, filter=False),
            timeout=20.0)
    except (asyncio.TimeoutError, OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError):
        return []
    data = reply.get("data") if isinstance(reply, dict) else None
    if not isinstance(data, list):
        return []
    return [str(x.get("content") or "") for x in data[:8] if isinstance(x, dict)]


def _group_send_result(reply: Any) -> tuple[bool, str, str]:
    """兼容 Maizone 式 result 与 OneBot/NapCat 式 status/retcode/data 的回执。"""
    if not isinstance(reply, dict):
        return False, "", "bad_reply"
    status = str(reply.get("status") or "").lower()
    retcode = reply.get("retcode")
    data = reply.get("data") if isinstance(reply.get("data"), dict) else {}
    mid = data.get("message_id", reply.get("message_id"))
    flags = [reply[k] for k in ("success", "result") if k in reply]
    ok = (status in ("ok", "") and retcode in (None, 0, "0") and not reply.get("error")
          and reply.get("error_code") in (0, "0", "", None) and not isinstance(retcode, bool)
          and all(value is True for value in flags)
          and bool(status or flags or retcode in (0, "0")))
    detail = str(reply.get("message") or reply.get("wording") or
                 reply.get("msg") or reply.get("error") or "")
    return ok, str(mid) if mid is not None else "", detail[:200]

class ShareAutonomyToolsMixin:

    @Tool(
        "life_share_qzone",
        brief_description="把此刻真值得分享的事发成 QQ 空间说说（自愿，可选）",
        detailed_description=(
            "只有自己真想分享、并且确实有一件值得分享的事（比如刚做完的活动、看到的或想到的趣事）才用；"
            "这不是任务，没人要求必须发。text 要自己写，自然说一句，别用模板腔，别编造，别泄露私聊和隐私。"
            "如果有人明确请你发一条说说，你可以自己决定答不答应：愿意就用 requested=true，可照对方指定的内容写；"
            "不愿意可以直接拒绝，requested 不是强制发。requested 只免自发冷却/分享欲门槛；睡着/隐私/去重仍守。"
            "需 autonomy.share_qzone_enabled=true；睡着或冷却中会拒绝。每日上限可选（0=不限，默认）。"
            "内置发送：用宿主 NapCat adapter 的登录cookie直接发 QQ 空间（没装Maizone也能发）；"
            "失败会如实报错，不重试，别假装发过。"
            "可选配图：image_prompt 用配置的生图API生成（qzone_image.enabled）；"
            "image_ref 选已有图：先用 life_qzone_images action=list 看 sticker:… / vm:…。"
            "两种只能选一个；有图失败不会偷偷退回无图发送。"
        ),
        parameters={"text": {"type": "string", "required": True,
                             "description": "说说正文；自己写，别泄露私事或编造"},
                    "requested": {"type": "boolean",
                                  "description": "别人明确请求时留 true（愿不愿意答应由你决定）；自己主动发留 false"},
                    "image_prompt": {"type": "string",
                                     "description": "可选：生图API的提示词（需配置qzone_image）"},
                    "image_ref": {"type": "string",
                                  "description": "可选：life_qzone_images列出的 sticker:… 或 vm:…"}},
        timeout_ms=120000,
    )
    async def tool_life_share_qzone(self, text: str = "", requested: bool = False,
                                    image_prompt: str = "", image_ref: str = "",
                                    **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err:
            return err
        cfg = self.config.autonomy
        if not bool(getattr(cfg, "share_qzone_enabled", False)):
            return {"success": False, "description": "qzone_disabled",
                    "error": "说说分享未开启（autonomy.share_qzone_enabled=false）。"}
        text = (text or "").strip()
        if not text:
            return {"success": False, "description": "missing_text",
                    "error": "说点什么吧——text 不能为空。"}
        if len(text) > 1000:
            return {"success": False, "description": "text_too_long",
                    "error": "说说太长，压到 1000 字以内。"}
        st = svc.engine.state
        if st.sleep.stage != "awake":
            return {"success": False, "description": "sleeping",
                    "error": "现在睡着，发不了说说；醒了愿意再发。"}
        now = time.time()
        day = datetime.now(owner_tz(self)).strftime("%Y-%m-%d")
        cooldown = max(0, int(getattr(cfg, "share_qzone_cooldown_minutes", 360))) * 60
        last = float(st.last_share_qzone_at or 0.0)
        if not requested and last and now - last < cooldown:
            wait = max(1, int((cooldown - (now - last) + 59) // 60))
            return {"success": False, "description": "qzone_cooldown",
                    "error": f"刚发过说说，还在冷却（约 {wait} 分钟后再考虑）。",
                    "retry_after_minutes": wait}
        max_day = max(0, int(getattr(cfg, "share_qzone_max_per_day", 0)))
        count = int(st.share_qzone_count or 0) if st.share_qzone_day == day else 0
        if max_day > 0 and count >= max_day:
            return {"success": False, "description": "qzone_daily_limit",
                    "error": f"今天已发 {count} 条说说，到每日上限（{max_day}）了。"}
        recent = [str(x) for x in (getattr(st, "recent_qzone_texts", None) or [])]
        if _share_text_duplicate(text, recent):
            return {"success": False, "description": "qzone_duplicate",
                    "error": "这条和最近发过的说说太像了；换件真值得分享的再说。"}
        ctx = getattr(self, "ctx", None)
        api = getattr(ctx, "api", None)
        call = getattr(api, "call", None)
        if not callable(call):
            return {"success": False, "description": "qzone_api_unavailable",
                    "error": "宿主没有可用的插件 API 调用能力，发不了说说。"}
        if bool(getattr(cfg, "share_qzone_remote_dedupe", True)):
            remote_recent = await _maizone_recent_texts(call)
            if _share_text_duplicate(text, remote_recent):
                return {"success": False, "description": "qzone_duplicate",
                        "error": "最近的说说里已经有一条差不多的了，不重复发。"}
        if image_prompt and image_ref:
            return {"success": False, "description": "too_many_images",
                    "error": "image_prompt 和 image_ref 只能选一个。"}
        images: list[bytes] = []
        if image_prompt:
            from maimai_daily.image_gen import generate_image
            gen_cfg = getattr(self.config, "qzone_image", None)
            timeout = min(105, max(10, int(getattr(gen_cfg, "timeout_seconds", 90) or 90)))
            gen = await asyncio.to_thread(generate_image, image_prompt, gen_cfg, timeout)
            if not gen.get("success"):
                return {"success": False, "description": "image_generation_failed",
                        "error": str(gen.get("error") or "生图失败。")}
            images = [gen["image"]]
        elif image_ref:
            image, err = _resolve_qzone_image(self, image_ref)
            if not image:
                return {"success": False, "description": "image_ref_failed", "error": err}
            images = [image]
        from maimai_daily.qzone_direct import send_qzone_text
        direct = await send_qzone_text(call, text, images=images or None)
        if direct.get("success"):
            detail = str(direct.get("message") or "")[:300]
        elif direct.get("attempted_network") is False and not images:
            # compatibility fallback: only before any network attempt (avoids double-posting)
            try:
                reply = await asyncio.wait_for(
                    call("internetsb.maizone.send_feed_api", message=text), timeout=70.0)
            except asyncio.TimeoutError:
                return {"success": False, "description": "qzone_timeout",
                        "error": "发送渠道没在70秒内回应；不知道有没有发出，不要马上再发。"}
            except (OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError) as exc:
                logger.warning("life_share_qzone api failed: %s", type(exc).__name__)
                return {"success": False, "description": "qzone_send_failed",
                        "error": "内置Qzone发送拿不到登录凭证，旧Maizone通道也不可用；没发出去。"}
            if not isinstance(reply, dict):
                return {"success": False, "description": "qzone_bad_reply",
                        "error": "发送渠道返回了看不懂的结果；不要当已发出去。"}
            detail = str(reply.get("message") or "")[:300]
            if reply.get("result") is not True or not _group_send_result(reply)[0]:
                return {"success": False, "description": "qzone_send_failed",
                        "error": detail or "发送渠道说发送失败。"}
        else:
            return {"success": False,
                    "description": str(direct.get("description") or "qzone_send_failed"),
                    "error": str(direct.get("error") or "发送失败。")}
        st.last_share_qzone_at = now
        st.share_qzone_day = day
        st.share_qzone_count = count + 1
        st.recent_qzone_texts = ([text] + recent)[:5]
        st.share_urge = max(0.0, round(float(st.share_urge) - 0.15, 3))
        st.mood = min(1.0, round(float(st.mood) + 0.03, 3))
        st.last_share_event = None
        svc.save()
        return {"success": True, "description": "qzone_shared",
                "content": (f"这条说说已经在 QQ 空间发出：{text[:200]}"
                            + (f"（配图{len(images)}张）" if images else "") + f"（{detail}）"),
                "api_message": detail, "share_qzone_count": st.share_qzone_count}

    @Tool(
        "life_qzone_images",
        brief_description="看看有哪些可配说说的图片（表情包/工具台已审核图）",
        detailed_description=("action=list 看可用配图：sticker:… 是本插件 data/qzone_stickers "
                              "里的表情包/图片；vm:… 是 sandbox 已审核的 vm_publish 产物。"
                              "把某个 ref 原样传给 life_share_qzone(image_ref=...)；要自己生图就用 "
                              "life_share_qzone(image_prompt=...)，不用选 ref。"),
        parameters={"action": {"type": "string", "description": "只支持 list"}},
        timeout_ms=20000,
    )
    async def tool_life_qzone_images(self, action: str = "list", **kwargs: Any) -> dict[str, Any]:
        del kwargs
        if (action or "list").strip().lower() != "list":
            return {"success": False, "description": "bad_action", "error": "action 只支持 list。"}
        rows = _list_qzone_images(self)
        if not rows:
            return {"success": True, "description": "ok", "images": [],
                    "content": "目前没有可配说说的图片；可以用 image_prompt 生图。"}
        text = "；".join(f"{x['ref']}（{x['bytes']}字节）" for x in rows[:15])
        return {"success": True, "description": "ok", "images": rows,
                "content": "可用配图：" + text}

    @Tool(
        "life_group_share",
        brief_description="把想分享的事发到配置指定的固定群，成功后计入当日群分享",
        detailed_description=(
            "只有自己真想分享、并且确实有一件值得说的事（刚做完的活动、看到的或想到的趣事）才用；"
            "不是任务，没人要求必须发。text 自己写，自然说一句，别用模板腔，别编造，别泄露私事。"
            "目标群可能和当前会话不同。确认内容适合在目标群公开再发。"
            "收到成功回执后才计数。普通 reply 不计入。每日上限和冷却时间按配置执行。"
            "失败/超时会如实报错，不自动重试，别假装发过。"
        ),
        parameters={"text": {"type": "string", "required": True,
                             "description": "要在群里说的事；自然一句，别泄露私事或编造"}},
        timeout_ms=40000,
    )
    async def tool_life_group_share(self, text: str = "", **kwargs: Any) -> dict[str, Any]:
        del kwargs
        lock = self.__dict__.setdefault("_group_send_lock", Lock())
        if not lock.acquire(blocking=False):
            return {"success": False, "description": "group_share_busy",
                    "error": "上一条还在等发送回执，请勿重复提交。"}
        try:
            return await self._send_group_share(text)
        finally:
            lock.release()

    async def _send_group_share(self, text: str) -> dict[str, Any]:
        svc, err = self._service_or_error()
        if err:
            return err
        cfg = self.config.autonomy
        group_id = str(getattr(cfg, "share_group_id", "") or "").strip()
        if not group_id.isascii() or not group_id.isdigit() or len(group_id) > 20 or not int(group_id):
            return {"success": False, "description": "group_share_no_group",
                    "error": "群分享还没配置目标 QQ 群（autonomy.share_group_id）。"}
        text = (text or "").strip()
        if not text:
            return {"success": False, "description": "missing_text",
                    "error": "想分享什么？text 不能为空。"}
        if len(text) > 1000:
            return {"success": False, "description": "text_too_long",
                    "error": "群分享太长，压到 1000 字以内。"}
        st = svc.engine.state
        if st.sleep.stage != "awake":
            return {"success": False, "description": "sleeping",
                    "error": "现在睡着，发不了群分享；醒了愿意再说。"}
        now = time.time()
        day = local_dt(now, owner_tz(self)).strftime("%Y-%m-%d")
        count = int(st.group_share_count or 0) if st.group_share_day == day else 0
        g_max = max(0, int(getattr(cfg, "group_share_daily_max", 5)))
        if g_max <= 0:
            return {"success": False, "description": "group_share_disabled",
                    "error": "群分享额度为0，今天不在群里主动分享。"}
        if count >= g_max:
            return {"success": False, "description": "group_share_limit",
                    "error": f"今天群分享已发 {count} 条，到今日上限（{g_max}）了；明天再说。"}
        cooldown = max(0, int(getattr(cfg, "group_share_cooldown_minutes", 1))) * 60
        last = float(st.last_group_share_at or 0.0)
        if last and now - last < cooldown:
            wait = max(1, int((cooldown - (now - last) + 59) // 60))
            return {"success": False, "description": "group_share_cooldown",
                    "error": f"刚发过群分享，间隔太短，约 {wait} 分钟后再考虑。"}
        ctx = getattr(self, "ctx", None)
        api = getattr(ctx, "api", None)
        call = getattr(api, "call", None)
        if not callable(call):
            return {"success": False, "description": "group_api_unavailable",
                    "error": "宿主没有可用的 QQ OneBot API，发不了群分享。"}
        pending_event = st.last_share_event
        try:
            reply = await asyncio.wait_for(
                call("adapter.napcat.group.send_group_msg",
                     params={"group_id": int(group_id), "message": text}), timeout=30.0)
        except asyncio.TimeoutError:
            return {"success": False, "description": "group_share_timeout",
                    "error": "30秒没收到发送回执；不确定有没有发出，不要立刻重发。"}
        except (OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError) as exc:
            logger.warning("life_group_share api failed: %s", type(exc).__name__)
            return {"success": False, "description": "group_share_send_failed",
                    "error": "调用群发 API 失败；这次没确认发出去。"}
        ok, message_id, detail = _group_send_result(reply)
        if not ok:
            return {"success": False, "description": "group_share_send_failed",
                    "error": detail or "群发 API 返回发送失败；没有计入群分享。"}
        current, err = self._service_or_error()
        unsaved = {"success": True, "description": "group_shared", "state_saved": False,
                   "content": "群分享已确认，但本地记录未保存。请勿重发。"}
        if err or current is None or (current is not svc and current.dir != svc.dir):
            return unsaved
        st = current.engine.state
        now = time.time()
        day = local_dt(now, owner_tz(self)).strftime("%Y-%m-%d")
        count = int(st.group_share_count or 0) if st.group_share_day == day else 0
        st.group_share_day = day
        st.group_share_count = count + 1
        st.last_group_share_at = now
        st.last_group_share_message_id = message_id
        st.share_urge = max(0.0, round(float(st.share_urge) - 0.15, 3))
        if st.last_share_event == pending_event:
            st.last_share_event = None
        try:
            current.save()
        except (OSError, TypeError, ValueError, RuntimeError):
            logger.warning("Group share confirmed but not saved")
            return unsaved
        return {"success": True, "description": "group_shared",
                "content": f"已经在群里说了：{text[:200]}",
                "group_share_count": st.group_share_count,
                "group_share_max": g_max, "message_id": message_id}

    @Tool(
        "life_followup_add",
        brief_description="记下“等会儿/下班再接着说”的约定，到点会提醒一次",
        detailed_description=(
            "当你想先把话岔开、答应稍后再讲，或答应别人晚点接着说时用。"
            "写清要接上的话题 text 和 after_minutes（1–10080，默认30）。"
            "到点 watcher 会轻提醒一次；是否接上由你当时决定，不自动发消息。"
        ),
        parameters={
            "text": {"type": "string", "required": True, "description": "之后要接上的话/话题"},
            "after_minutes": {"type": "integer", "description": "多少分钟后到期，默认30"},
            "source": {"type": "string", "description": "说给谁/在哪说的，默认群友"},
            "topic": {"type": "string", "description": "短话题（可选）"},
        },
    )
    async def tool_life_followup_add(self, text: str = "", after_minutes: int = 30,
                                     source: str = "群友", topic: str = "",
                                     **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err:
            return err
        try:
            r = svc.engine.add_followup(time.time(), text, source, int(after_minutes), topic)
            svc.save()
        except RuntimeError as exc:
            if str(exc) == "睡着时不能记约定":
                return {"success": False, "description": "sleeping",
                        "error": "现在睡着，先不记约定；醒来想起来再记。"}
            return {"success": False, "description": "state_error", "error": str(exc)}
        except (TypeError, ValueError):
            return {"success": False, "description": "bad_argument",
                    "error": "text 不能为空，after_minutes 要在 1–10080。"}
        return {"success": True, "description": "followup_added",
                "content": f"记下了，约 {max(1, min(10080, int(after_minutes)))} 分钟后提醒一次：{text[:120]}",
                **r}

    @Tool(
        "life_followup_done",
        brief_description="标一个“稍后再说”的约定已接上/完成",
        detailed_description="接上之前 life_followup_add 记下的话题后调用；index 是 life_status/提醒里的 #编号，也可以用 text 找包含的关键词。",
        parameters={
            "index": {"type": "integer", "description": "承诺列表编号（从0开始）"},
            "text": {"type": "string", "description": "按文字关键词找（当没有index时）"},
        },
    )
    async def tool_life_followup_done(self, index: int = -1, text: str = "",
                                      **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err:
            return err
        st = svc.engine.state
        now = time.time()
        chosen = None
        if 0 <= int(index) < len(st.commitments):
            chosen = st.commitments[int(index)]
        elif text.strip():
            key = text.strip()[:100]
            for c in st.commitments:
                if c.status == "accepted" and (key in c.text or key in (c.follow_up_topic or "")):
                    chosen = c
                    break
        if chosen is None:
            return {"success": False, "description": "not_found",
                    "error": "没找到这个约定（看 index 是否从0开始或换 text 关键词）。"}
        chosen.status = "done"
        chosen.follow_up_done_at = now
        if chosen.follow_up_notified_at is None:
            chosen.follow_up_notified_at = now
        svc.save()
        return {"success": True, "description": "followup_done",
                "content": f"已标为接上/完成：{chosen.follow_up_topic or chosen.text}"}

    @Tool(
        "life_outreach_decide",
        brief_description="记录主动找人的判定：开口(said)才扣每对象每日额度，沉默不扣",
        detailed_description=(
            "想主动关心/问候或有具体事想找某个人时：真正开口后用 decision='said' 记账（每对象每日默认1次）；"
            "想了但决定不打扰，用 decision='silent' 记原因（不扣额度）。"
            "kind=greeting 是单纯问候/关心，kind=content 是有具体内容。"
            "睡着、在忙、刚说完、安静时段等会被资格检查拒绝，不扣。"
        ),
        parameters={
            "target": {"type": "string", "required": True, "description": "对象（人名/称呼，别填QQ号等私密）"},
            "decision": {"type": "string", "required": True, "description": "said / silent"},
            "kind": {"type": "string", "description": "greeting / content"},
            "reason": {"type": "string", "description": "为什么说/为什么不说（简短）"},
        },
    )
    async def tool_life_outreach_decide(self, target: str = "", decision: str = "silent",
                                        kind: str = "greeting", reason: str = "",
                                        **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err:
            return err
        decision = str(decision or "").strip().lower()
        kind = str(kind or "greeting").strip().lower()
        target = " ".join(str(target or "").split())[:60]
        if decision not in ("said", "silent"):
            return {"success": False, "description": "bad_decision",
                    "error": "decision 只能是 said / silent。"}
        if kind not in ("greeting", "content"):
            return {"success": False, "description": "bad_kind",
                    "error": "kind 只能是 greeting / content。"}
        if not target:
            return {"success": False, "description": "missing_target",
                    "error": "要写清对象（人名/称呼）。"}
        st = svc.engine.state
        acfg = self.config.autonomy
        now = time.time()
        local = local_dt(now, owner_tz(self))
        today, hour = local.strftime("%Y-%m-%d"), local.hour
        entry = {"ts": now, "target": target, "decision": decision, "kind": kind,
                 "reason": str(reason or "")[:160]}
        if decision == "silent":
            entry["counted"] = False
            st.outreach_log.append(entry)
            del st.outreach_log[:-200]
            svc.save()
            return {"success": True, "description": "outreach_silent_recorded",
                    "content": f"记下了：先不打扰{target}（沉默不占额度）。"}
        ok, why = outreach_eligible(
            st, now, hour, quiet_start_hour=int(acfg.quiet_start_hour),
            quiet_end_hour=int(acfg.quiet_end_hour),
            cooldown_minutes=int(getattr(acfg, "outreach_cooldown_minutes", 60)))
        if not ok:
            entry.update({"allowed": False, "counted": False, "blocked_reason": why})
            st.outreach_log.append(entry)
            del st.outreach_log[:-200]
            svc.save()
            return {"success": False, "description": "outreach_ineligible",
                    "error": f"现在不适合主动找{target}：{why}。不扣额度。", "reason": why}
        if st.outreach_day != today:
            st.outreach_day = today
            st.outreach_counts = {}
        rest = st.outreach_counts if isinstance(st.outreach_counts, dict) else {}
        used = int(rest.get(target, 0) or 0)
        max_day = max(0, int(getattr(acfg, "outreach_daily_per_target", 1)))
        if used >= max_day:
            entry.update({"allowed": False, "counted": False, "blocked_reason": "daily_quota"})
            st.outreach_log.append(entry)
            del st.outreach_log[:-200]
            svc.save()
            return {"success": False, "description": "outreach_quota",
                    "error": f"今天主动找{target}已达上限（{max_day}次）；沉默不扣，明天再说。"}
        rest[target] = used + 1
        st.outreach_counts = rest
        st.last_outreach_at = now
        entry.update({"allowed": True, "counted": True})
        st.outreach_log.append(entry)
        del st.outreach_log[:-200]
        svc.save()
        return {"success": True, "description": "outreach_recorded",
                "content": f"记下了：主动找{target}（{kind}），今日该对象 {used + 1}/{max_day}。",
                "outreach_count": used + 1, "per_target_max": max_day}

    @Tool(
        "life_qzone_read",
        brief_description="想刷空间时看：自己的说说/评论/点赞，或好友新说说",
        detailed_description=(
            "不是任务，只有你此刻想看看时才用。scope=own 看自己最近说说（含评论、回复、点赞）；"
            "scope=friends 看好友的新说说，只返回没看过的；remaining_new 还剩多少，可以接着看，"
            "直到没有新的/看够了就停。scope=friend + target_qq 看某个好友的最近说说（含评论）。"
            "feed_tid 可只看某条自己的说说。读到想回的内容，用 life_qzone_act："
            "自己的说说可 reply_comment 回别人留的评论（但别给自己的说说发新顶层评论、别回自己）；"
            "好友说说可 comment_feed / like_feed，说说下任何你感兴趣或别人追问你的评论，都可"
            " reply_comment 回复（replies 里 is_reply_to_you 标出；偏向回复别人）。"
            "不想回、不想赞，划过去也完全可以；别为了刷存在感每条都回。"
        ),
        parameters={
            "scope": {"type": "string", "description": "own / friends / friend，默认 own"},
            "target_qq": {"type": "string", "description": "scope=friend 的好友QQ（friends 输出里有）"},
            "feed_tid": {"type": "string", "description": "可选：只看指定说说"},
            "num": {"type": "integer", "description": "读几条，默认3，最多10"},
            "include_likes": {"type": "boolean", "description": "是否附带点赞名单；own默认true"},
            "mark_seen": {"type": "boolean", "description": "friends 默认把本次读到的标为已读"},
        },
        timeout_ms=40000,
    )
    async def tool_life_qzone_read(self, scope: str = "own", target_qq: str = "",
                                   feed_tid: str = "", num: int = 3,
                                   include_likes: bool | None = None,
                                   mark_seen: bool = True, **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err:
            return err
        call = getattr(getattr(getattr(self, "ctx", None), "api", None), "call", None)
        if not callable(call):
            return {"success": False, "description": "qzone_api_unavailable",
                    "error": "宿主没有可用的插件 API 调用能力，读不了空间。"}
        from maimai_daily.qzone_social import read_qzone
        res = await read_qzone(call, scope=scope, target_qq=target_qq, feed_tid=feed_tid,
                               num=num, include_likes=include_likes, mark_seen=mark_seen,
                               seen_path=self._data_dir() / "qzone_seen.json")
        if res.get("success"):
            res["content"] = _qzone_read_summary(res)
        return res

    @Tool(
        "life_qzone_act",
        brief_description="QQ空间互动：赞说说、评论说说、回复评论",
        detailed_description=(
            "只有你真的想互动才用，不自动刷、不连续刷。先 life_qzone_read 拿到 target_qq/feed_tid；"
            "action=like_feed 给整条说说点赞；action=comment_feed 评论说说（写自己的话，别模板腔）；"
            "action=reply_comment 回复别人在你或好友说说下留下的评论（不回自己，不给自己的说说"
            "发新顶层评论）需要 comment_tid、comment_qq、"
            "comment_nick（都在 life_qzone_read 结果里）。QQ空间这边没有单独给一条评论点赞的接口，"
            "别假装给评论点过赞；能赞的是整条说说。要不要回、回什么由你决定；不回也行。"
        ),
        parameters={
            "action": {"type": "string", "required": True,
                       "description": "like_feed / comment_feed / reply_comment"},
            "target_qq": {"type": "string", "description": "说说作者的QQ"},
            "feed_tid": {"type": "string", "description": "说说 tid"},
            "content": {"type": "string", "description": "评论/回复正文，≤200字"},
            "comment_tid": {"type": "string", "description": "要回复的评论 tid"},
            "comment_qq": {"type": "string", "description": "要回复的评论作者QQ"},
            "comment_nick": {"type": "string", "description": "要回复的评论作者昵称"},
        },
        timeout_ms=40000,
    )
    async def tool_life_qzone_act(self, action: str = "", target_qq: str = "",
                                  feed_tid: str = "", content: str = "", comment_tid: str = "",
                                  comment_qq: str = "", comment_nick: str = "",
                                  **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err:
            return err
        if svc.engine.state.sleep.stage != "awake":
            return {"success": False, "description": "sleeping",
                    "error": "睡着时不刷空间；醒了再决定。"}
        call = getattr(getattr(getattr(self, "ctx", None), "api", None), "call", None)
        if not callable(call):
            return {"success": False, "description": "qzone_api_unavailable",
                    "error": "宿主没有可用的插件 API 调用能力，做不了互动。"}
        from maimai_daily.qzone_social import act_qzone
        return await act_qzone(call, action=action, target_qq=target_qq, feed_tid=feed_tid,
                              content=content, comment_tid=comment_tid, comment_qq=comment_qq,
                              comment_nick=comment_nick, include_likes=(action == "like_feed"))

    @Tool(
        "life_phone",
        brief_description="想刷手机时打开细分菜单：自己的说说、好友新说说、视频、音乐、创作等",
        detailed_description=(
            "不是任务，也不用每次都刷。你闲下来/想刷手机时，可以看看这棵菜单树，挑一个你此刻"
            "真正想干的；不想看就放下手机。选了之后自己用对应工具做，做完可以回来再选。"
        ),
        parameters={},
        timeout_ms=10000,
    )
    async def tool_life_phone(self, **kwargs: Any) -> dict[str, Any]:
        del kwargs
        branches = [
            {"key": "qzone_own", "label": "刷自己的说说",
             "hint": "life_qzone_read(scope='own')：看最近说说下的评论/回复/谁点赞；想回才用 life_qzone_act。"},
            {"key": "qzone_friends", "label": "刷好友的新说说",
             "hint": "life_qzone_read(scope='friends')：只看没看过的新动态，remaining_new 可接着看；想回再 act。"},
            {"key": "video", "label": "看视频",
             "hint": "用视频插件的 host_status→submit_video→check_video；没在线/没兴趣就换别的。"},
            {"key": "music", "label": "听歌 / 弄点音乐",
             "hint": "可以视频插件找演出/音乐类内容，或 VM 里 vm_studio action=midi 用不同音色做音乐。"},
            {"key": "create", "label": "写/画/做点什么",
             "hint": "vm_write、vm_studio(webvideo/midi/record)、Sculta 3D；想玩就玩，不想就跳过。"},
            {"key": "stop", "label": "不刷了，放下手机",
             "hint": "直接停；如果已用 life_activity 开了刷手机活动，记得 life_activity finish。"},
        ]
        lines = ["手机亮了，想刷就挑一个；不想刷可以放下手机："]
        for i, b in enumerate(branches, 1):
            lines.append(f"{i}) {b['label']} — {b['hint']}")
        return {"success": True, "description": "phone_menu", "branches": branches,
                "content": "\n".join(lines)}


def _qzone_read_summary(res: dict[str, Any]) -> str:
    feeds = res.get("feeds") or []
    if res.get("scope") == "friends" and not feeds:
        return "没有新的好友动态了（已看完最新的）。"
    if not feeds:
        return "没有读到说说（可能刚发/空间可见范围限制）。"
    lines = [f"读到 {len(feeds)} 条说说：" + (
        f"（好友新动态，后面还剩 {res.get('remaining_new', 0)} 条）"
        if res.get("scope") == "friends" else "")]
    for i, f in enumerate(feeds, 1):
        lines.append(f"{i}. target_qq={f.get('target_qq')} feed_tid={f.get('feed_tid')} "
                     f"{f.get('created_time') or ''}".rstrip())
        lines.append("   " + str(f.get("content") or "")[:300])
        likes = f.get("likes")
        if isinstance(likes, dict):
            names = "、".join(x.get("nickname") or x.get("qq") or "?"
                              for x in likes.get("likers") or []) or "无"
            lines.append(f"   赞{likes.get('total')} 已赞={likes.get('is_dolike')}：{names[:200]}")
        for c in f.get("comments") or []:
            tag = "（你的留言）" if c.get("is_mine") else ""
            lines.append(f"   评论{tag} [tid={c.get('comment_tid')} qq={c.get('author_qq')} "
                         f"{c.get('author')}]: {str(c.get('content') or '')[:200]}")
            for sub in c.get("replies") or []:
                tag2 = "（回复了你）" if sub.get("is_reply_to_you") else (
                    "（你的回复）" if sub.get("is_mine") else "")
                lines.append(f"     回复{tag2} [tid={sub.get('comment_tid')} qq={sub.get('author_qq')} "
                             f"{sub.get('author')}]: {str(sub.get('content') or '')[:200]}")
    lines.append("想互动再用 life_qzone_act；不想回/不感兴趣就划过，不用逐条回应。")
    return "\n".join(lines)
