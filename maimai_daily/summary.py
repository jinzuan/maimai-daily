"""每日小结草稿：prompt 构造与宽容解析，不自动写入记忆。"""
from __future__ import annotations

import json
import re
from typing import Any


def build_summary_prompt(entries: list[dict[str, Any]], mood: str = "", energy: float | None = None) -> str:
    material = "\n".join(f"#{e.get('index')} {str(e.get('text', ''))[:240]}" for e in entries[-60:])
    if not material.strip():
        raise ValueError("no_day_notes")
    state_line = f"当前心情 {mood or '不明确'}；精力 {round((energy or 0) * 100)}/100。"
    return (
        "你在替自己写今天的私域每日小结。只能依据下面的今日小记，不编造没发生的事；"
        "不要写聊天原文、真实姓名、账号、地址或密钥。用第一人称、自然口语。\n"
        "请另写一份愿意公开给群友的公开版：更短，去掉私密细节。标签用顿号分隔，心情用一个词。\n"
        "只输出一个 JSON 对象，不要 markdown 代码块："
        '{"private":"...","public":"...","tags":"...","mood":"..."}\n'
        f"{state_line}\n今日小记：\n{material[:4000]}"
    )


def parse_summary_draft(text: str, max_chars: int = 1200) -> dict[str, Any]:
    """宽容解析模型输出中的 JSON；private 必填，public/tags/mood 可选。"""
    raw = (text or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE).strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no_json")
    data = json.loads(raw[start:end + 1])
    if not isinstance(data, dict):
        raise ValueError("not_object")
    private = str(data.get("private") or data.get("summary") or "").strip()
    if not private:
        raise ValueError("empty_private")
    tags = data.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in re.split(r"[,，、\s]+", tags) if t.strip()]
    if not isinstance(tags, list):
        tags = []
    return {"private": private[:max_chars], "public": str(data.get("public") or "").strip()[:max_chars],
            "tags": [str(t)[:30] for t in tags][:12], "mood": str(data.get("mood") or "").strip()[:80]}


def model_response_text(result: Any) -> str:
    if isinstance(result, str):
        return result
    if isinstance(result, dict):
        for key in ("response", "content", "text", "result", "answer"):
            value = result.get(key)
            if isinstance(value, str) and value.strip():
                return value
    return ""
