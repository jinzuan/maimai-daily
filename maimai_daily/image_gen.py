"""Configurable OpenAI-compatible image generation for optional Qzone attachments."""
from __future__ import annotations
import base64
import json
import urllib.request
from typing import Any


def _load_image(item: dict[str, Any], timeout: float) -> bytes:
    b64 = item.get("b64_json")
    if b64:
        return base64.b64decode(str(b64))
    url = str(item.get("url") or "")
    if not url.startswith(("http://", "https://")):
        raise ValueError("image_no_data")
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return bytes(resp.read(8 * 1024 * 1024 + 1))


def generate_image(prompt: str, cfg: Any, timeout: float = 90.0) -> dict[str, Any]:
    """Call {base_url} as a full images/generations endpoint; no secrets in errors/logs."""
    prompt = str(prompt or "").strip()
    if not prompt:
        return {"success": False, "error": "生图提示词不能为空。"}
    if not bool(getattr(cfg, "enabled", False)):
        return {"success": False, "error": "生图API未开启（qzone_image.enabled=false）。"}
    url = str(getattr(cfg, "base_url", "") or "").strip()
    model = str(getattr(cfg, "model", "") or "").strip()
    key = str(getattr(cfg, "api_key", "") or "").strip()
    if not url or not model or not key:
        return {"success": False, "error": "生图API配置不完整（要 base_url、model、api_key）。"}
    payload = {"model": model, "prompt": prompt, "n": 1,
               "size": str(getattr(cfg, "size", "") or "1024x1024")}
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + key})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(16 * 1024 * 1024).decode("utf-8", "replace")
        data = json.loads(body)
        rows = data.get("data") if isinstance(data, dict) else None
        if not isinstance(rows, list) or not rows:
            return {"success": False, "error": "生图API返回没有图片。"}
        image = _load_image(rows[0], timeout)
        if not image or len(image) > 8 * 1024 * 1024:
            return {"success": False, "error": "生图API图片为空或超过8MB。"}
        return {"success": True, "image": image, "bytes": len(image)}
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        return {"success": False, "error": f"生图API调用失败：{type(exc).__name__}"}
