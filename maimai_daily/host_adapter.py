"""MaiBot 宿主能力的薄适配（不依赖 SDK 类型，方便用 fake ctx 单测）。"""
from __future__ import annotations

import json
from typing import Any
import urllib.request

from .config import DailyConfig


async def resolve_display_name(ctx: Any, fallback: str = "麦麦") -> str:
    """优先读 MaiBot bot 昵称/别名，再读当前人设，最后回退插件配置。"""
    for key in ("bot.nickname", "bot.name"):
        try:
            val = await ctx.config.get(key)
        except Exception:
            continue
        if isinstance(val, str) and val.strip():
            return val.strip()
    try:
        current = await ctx.personality.get_current()
        if isinstance(current, dict):
            for key in ("nickname", "bot_nickname", "name"):
                val = current.get(key)
                if isinstance(val, str) and val.strip():
                    return val.strip()
    except Exception:
        pass
    return (fallback or "麦麦").strip() or "麦麦"


async def list_host_models(ctx: Any) -> list[str]:
    try:
        raw = await ctx.llm.get_available_models()
    except Exception:
        return []
    if not isinstance(raw, list):
        return []
    return [str(x) for x in raw if str(x).strip()]


def select_host_model(cfg: DailyConfig, available: list[str], task_name: str) -> bool:
    """一键套用宿主模型任务名；不在当前可用列表里则拒绝。"""
    name = (task_name or "").strip()
    if name not in set(available):
        return False
    cfg.llm.mode = "inherit_host"
    cfg.llm.task_name = name
    return True


async def host_generate(ctx: Any, cfg: DailyConfig, prompt: Any, **kwargs: Any) -> Any:
    """默认走 MaiBot 模型路由；custom 模式走独立 OpenAI 兼容端点。"""
    if cfg.llm.mode == "inherit_host":
        if cfg.llm.task_name:
            kwargs["task_name"] = cfg.llm.task_name
        return await ctx.llm.generate(prompt, **kwargs)
    if cfg.llm.mode == "custom":
        import asyncio
        if not (cfg.llm.base_url and cfg.llm.model and cfg.llm.api_key):
            raise ValueError("llm.mode=custom 时必须填写 base_url、model、api_key")
        return await asyncio.to_thread(
            _custom_generate_sync, cfg, prompt, kwargs.get("temperature"), kwargs.get("max_tokens"))
    raise ValueError("不支持的 llm.mode")


def _custom_generate_sync(cfg: DailyConfig, prompt: Any, temperature: Any = None,
                          max_tokens: Any = None) -> dict[str, Any]:
    """最小 OpenAI 兼容调用；异常不包含响应体，避免把凭据/细节带进日志。"""
    messages = prompt if isinstance(prompt, list) else [{"role": "user", "content": str(prompt)}]
    payload: dict[str, Any] = {"model": cfg.llm.model, "messages": messages}
    if temperature is not None:
        payload["temperature"] = temperature
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens
    url = cfg.llm.base_url.rstrip("/") + "/chat/completions"
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + cfg.llm.api_key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        choices = data.get("choices") or []
        text = ((choices[0].get("message") or {}).get("content") if choices else "") or ""
        return {"success": True, "response": text, "model": cfg.llm.model}
    except Exception as exc:
        return {"success": False, "response": "", "error": f"custom_llm_{type(exc).__name__}"}
