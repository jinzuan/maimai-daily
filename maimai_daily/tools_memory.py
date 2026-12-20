"""记忆/每日小结工具 mixin（从 plugin.py 抽出，SDK 通过 @Tool 动态注册）。"""
from __future__ import annotations

from typing import Any

from maibot_sdk import Tool

from maimai_daily.host_adapter import host_generate
from maimai_daily.summary import build_summary_prompt, parse_summary_draft, model_response_text


class MemoryToolsMixin:
    @Tool(
        "life_day_review",
        brief_description="看今天的流水小记，准备写每日小结",
        detailed_description="返回今天的活动/计划/情绪事件小记，用来压成简短每日小结；不含聊天原文和敏感内容。看完后可用 life_record_summary 记下。",
        parameters={"limit": {"type": "integer", "description": "最多看多少条小记，默认 30"}},
    )
    async def tool_life_day_review(self, limit: int = 30, **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err: return err
        entries = svc.day_review_entries(limit)
        lines = [e["text"] for e in entries]
        numbered = [f"#{e['index']} {e['text']}" for e in entries]
        return {"success": True, "description": "ok", "lines": lines, "entries": entries,
                "content": "今天的小记：\n" + "\n".join(numbered) if lines else "今天还没有什么小记。"}

    @Tool(
        "life_summary_draft",
        brief_description="根据今天的流水小记起草私域/公开双版本每日小结",
        detailed_description=("调用当前生活线模型，从 life_day_review 的今日小记生成 JSON 草稿并原样返回，"
                              "不自动写入记忆、不发群。她确认后可自己 "
                              "life_record_summary(text=..., public_text=..., tags=..., mood=...)。"),
        parameters={"limit": {"type": "integer", "description": "最多取多少条今日小记，默认 30"}},
    )
    async def tool_life_summary_draft(self, limit: int = 30, **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err: return err
        try:
            prompt = build_summary_prompt(svc.day_review_entries(limit),
                                          mood=str(svc.engine.state.mood), energy=float(svc.engine.state.energy))
        except ValueError:
            return {"success": False, "description": "no_day_notes", "error": "今天还没有小记可起草小结。"}
        try:
            result = await host_generate(self.ctx, self.config, prompt)
            draft = parse_summary_draft(model_response_text(result))
        except ValueError:
            return {"success": False, "description": "bad_draft", "error": "模型草稿解析失败，稍后再试或自己写。"}
        except Exception as exc:
            return {"success": False, "description": "draft_failed", "error": f"起草失败：{type(exc).__name__}"}
        content = ("每日小结草稿（还未保存，确认后再 life_record_summary）：\n"
                   f"私域：{draft['private']}\n公开：{draft['public'] or '（无）'}")
        return {"success": True, "description": "ok", "content": content, "draft": draft}

    @Tool(
        "life_daynote_edit",
        brief_description="修改或删除当天的一条短时小记",
        detailed_description="用 life_day_review 返回的 index（全局序号）改当天小记的 text，或 delete=true 删除；只动当天短时 day_buffer，不碰长期记忆。",
        parameters={
            "index": {"type": "integer", "required": True, "description": "life_day_review entries 里的 index"},
            "text": {"type": "string", "description": "新的小记文本；delete=true 时可空"},
            "delete": {"type": "boolean", "description": "true 表示删除该条"},
        },
    )
    async def tool_life_daynote_edit(self, index: int = -1, text: str = "", delete: bool = False,
                                     **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err: return err
        try:
            r = svc.edit_day_buffer(int(index), None if delete else text)
            return {"success": True, "description": "ok", "content": "当天小记已更新。" if not delete else "当天小记已删除。", **r}
        except IndexError:
            return {"success": False, "description": "bad_index", "error": "这个序号没有对应的当天小记。"}
        except ValueError:
            return {"success": False, "description": "empty_text", "error": "新文本不能为空。"}

    @Tool(
        "life_daynote_add",
        brief_description="往今天的生活线小记里加一条轻量体验记录（看视频/游戏/创作后的一句话）",
        detailed_description=(
            "用 1~3 句自己的话记下刚体验完的东西/感受（例如看完视频、玩了 Minecraft、做了一件小作品），"
            "≤500 字，不贴全文、链接、字幕或凭据。source 标来源如 video_watch / minecraft / creative。"
            "只写进当天短时小记，不碰长期记忆；之后可被每日小结引用。"
        ),
        parameters={
            "text": {"type": "string", "required": True, "description": "1~3句自己的话，≤500字"},
            "source": {"type": "string", "description": "来源标记，如 video_watch/minecraft/creative"},
        },
    )
    async def tool_life_daynote_add(self, text: str = "", source: str = "note", **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err:
            return err
        text = (text or "").strip()
        if not text:
            return {"success": False, "description": "empty_text", "error": "小记不能为空。"}
        text = text[:500]
        kind = "".join(ch for ch in (source or "note").strip().lower() if ch.isalnum() or ch in "_-")[:32] or "note"
        svc.add_day_note(text, kind)
        return {"success": True, "description": "ok", "content": "记到今天的日子里了。",
                "chars": len(text), "kind": kind}

    @Tool(
        "life_memory_edit",
        brief_description="修改或删除长期记忆条目（每日小结/公开版/要事卡/旧索引）",
        detailed_description=("维护用：kind=day/public_day 按日期改删 daily summary；kind=major 按 id 改删要事卡，"
                              "key 留空+title+text 可新建要事卡；"
                              "kind=index 改删月索引；kind=year_index 改删年索引；kind=longterm 改删长期索引。"
                              "text 是新文本，delete=true 才删除；会立即落盘并影响记忆检索。"),
        parameters={
            "kind": {"type": "string", "required": True,
                     "description": "day / public_day / major / index / year_index / longterm"},
            "key": {"type": "string", "required": False,
                    "description": "date 或 major-/idx- 的 id；kind=major 新建时留空"},
            "text": {"type": "string", "description": "新文本（daily/public 的全文或 major 的 detail / index 的 text）"},
            "title": {"type": "string", "description": "仅 major：新标题（可选）"},
            "delete": {"type": "boolean", "description": "true 表示删除该条"},
        },
    )
    async def tool_life_memory_edit(self, kind: str = "", key: str = "", text: str = "", title: str = "",
                                    delete: bool = False, **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err: return err
        try:
            if ((kind or "").strip().lower() == "major" and not (key or "").strip()
                    and not delete):
                if not (title or "").strip() or not (text or "").strip():
                    raise ValueError("major_requires_title_and_text")
                r = svc.memory.add_major_event(svc.engine.state.date, title, text)
                svc.save()
                return {"success": True, "description": "ok",
                        "content": "要事卡已记下。", "major": r}
            r = svc.edit_memory(kind, key, text, title=title, delete=delete)
            return {"success": True, "description": "ok", "content": "长期记忆已更新。" if not delete else "长期记忆已删除。", **r}
        except KeyError:
            return {"success": False, "description": "not_found", "error": "没找到这个日期/id 的记忆。"}
        except ValueError as exc:
            return {"success": False, "description": "bad_request", "error": str(exc)}

    @Tool(
        "life_memory_status",
        brief_description="查看各层记忆空间用了多少、还剩多少",
        detailed_description="只读：日/月/年/长期/公开各层的已用字数、上限和占用率；空间快满时据此自己用 life_memory_search + life_memory_edit 整理，不自动截字。",
        parameters={},
    )
    async def tool_life_memory_status(self, **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err: return err
        r = svc.memory.budget_report()
        labels = {"day": "每日", "month": "月索引", "year": "年索引", "longterm": "长期", "public": "公开版"}
        bits = [f"{labels[k]}{r['used'][k]}/{r['budgets'][k]}字({round(r['ratios'][k]*100)}%)" for k in labels]
        return {"success": True, "description": "ok", "content": "记忆空间：" + "；".join(bits), **r}

    @Tool(
        "life_memory_search",
        brief_description="查记忆账本：先查索引/近 7 天每日小结/要事卡",
        detailed_description="按关键词搜索她的记忆；命中的最近 7 天小结全文或更旧索引/要事卡直接返回。",
        parameters={
            "query": {"type": "string", "required": True, "description": "要回忆的关键词"},
            "limit": {"type": "integer", "description": "最多返回几条，默认 3"},
        },
    )
    async def tool_life_memory_search(self, query: str = "", limit: int = 3, **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err: return err
        if not query.strip():
            return {"success": False, "description": "empty_query", "error": "要给个关键词。"}
        hits = svc.search_memory(query.strip(), max(1, min(int(limit), 8)))
        return {"success": True, "description": "ok", "hits": hits,
                "content": f"找到 {len(hits)} 条记忆。" if hits else "记忆里没找到相关的。"}
