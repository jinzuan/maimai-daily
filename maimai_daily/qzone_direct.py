"""Built-in text-only Qzone sender using NapCat adapter cookies (no Maizone plugin)."""
from __future__ import annotations

import asyncio
import json
import logging
import urllib.parse
import urllib.request
from typing import Any

logger = logging.getLogger(__name__)
COOKIE_API = "maibot-team.napcat-adapter.adapter.napcat.account.get_cookies"
COOKIE_DOMAIN = "user.qzone.qq.com"
PUBLISH_URL = ("https://user.qzone.qq.com/proxy/domain/taotao.qzone.qq.com/"
               "cgi-bin/emotion_cgi_publish_v6")
UPLOAD_IMAGE_URL = "https://up.qzone.qq.com/cgi-bin/upload/cgi_upload_image"


def generate_gtk(skey: str) -> str:
    hash_val = 5381
    for ch in str(skey):
        hash_val += (hash_val << 5) + ord(ch)
    return str(hash_val & 2147483647)


def parse_cookie_string(cookie_str: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in str(cookie_str or "").split(";"):
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        key = key.strip()
        if key:
            out[key] = value.strip()
    return out


def cookies_from_adapter(reply: Any) -> dict[str, str]:
    if not isinstance(reply, dict) or reply.get("status") != "ok":
        return {}
    data = reply.get("data")
    if not isinstance(data, dict):
        return {}
    raw = data.get("cookies")
    if isinstance(raw, dict):
        return {str(k): str(v) for k, v in raw.items()}
    if isinstance(raw, str):
        return parse_cookie_string(raw)
    return {}


def _post_text(url: str, body: bytes, cookie_header: str, timeout: float) -> tuple[int, str]:
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded",
                 "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                 "Referer": "https://user.qzone.qq.com/", "Origin": "https://user.qzone.qq.com",
                 "Cookie": cookie_header})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return int(resp.status), resp.read().decode("utf-8", "replace")


def _json_payload(text: str) -> dict[str, Any]:
    try:
        value = json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("not_json")
        value = json.loads(text[start:end + 1])
    if not isinstance(value, dict):
        raise ValueError("not_json_object")
    return value


def _upload_pic_fields(payload: dict[str, Any]) -> tuple[str, str]:
    if str(payload.get("ret")) != "0":
        raise ValueError("upload_ret")
    data = payload.get("data") or {}
    url = str(data.get("url") or "")
    if "&bo=" in url:
        pic_bo = url.split("&bo=", 1)[1]
    elif "?bo=" in url:
        pic_bo = url.split("?bo=", 1)[1]
    else:
        raise ValueError("upload_url")
    richval = ",{},{},{},{},{},{},,{},{}".format(
        data.get("albumid"), data.get("lloc"), data.get("sloc"), data.get("type"),
        data.get("height"), data.get("width"), data.get("height"), data.get("width"))
    return pic_bo, richval


def _upload_image(image: bytes, cookies: dict[str, str], uin: str, skey: str, gtk: str,
                  cookie_header: str, timeout: float) -> tuple[str, str]:
    import base64
    data = {
        "filename": "filename", "zzpanelkey": "", "uploadtype": "1", "albumtype": "7",
        "exttype": "0", "skey": skey, "zzpaneluin": uin, "p_uin": uin, "uin": uin,
        "p_skey": cookies.get("p_skey", ""), "output_type": "json", "qzonetoken": "",
        "refer": "shuoshuo", "charset": "utf-8", "output_charset": "utf-8",
        "upload_hd": "1", "hd_width": "2048", "hd_height": "10000", "hd_quality": "96",
        "backUrls": "http://upbak.photo.qzone.qq.com/cgi-bin/upload/cgi_upload_image,"
                    "http://119.147.64.75/cgi-bin/upload/cgi_upload_image",
        "url": UPLOAD_IMAGE_URL + "?g_tk=" + gtk, "base64": "1",
        "picfile": base64.b64encode(image).decode("ascii"),
    }
    body = urllib.parse.urlencode(data).encode("utf-8")
    status, text_resp = _post_text(UPLOAD_IMAGE_URL, body, cookie_header, timeout)
    if status != 200:
        raise ValueError("upload_http")
    return _upload_pic_fields(_json_payload(text_resp))


async def send_qzone_text(call: Any, text: str, *, images: list[bytes] | None = None,
                          timeout: float = 40.0) -> dict[str, Any]:
    """Return {success, description, message, tid?, attempted_network}. Never logs cookies."""
    try:
        reply = await asyncio.wait_for(
            call(COOKIE_API, params={"domain": COOKIE_DOMAIN}), timeout=20.0)
    except (asyncio.TimeoutError, OSError, RuntimeError, ValueError, TypeError, KeyError,
            AttributeError) as exc:
        logger.warning("qzone builtin cookie fetch failed: %s", type(exc).__name__)
        return {"success": False, "description": "qzone_cookie_unavailable",
                "error": "获取 QQ 空间登录凭证失败（NapCat adapter）；没发出去。",
                "attempted_network": False}
    cookies = cookies_from_adapter(reply)
    uin = str(cookies.get("uin") or "").lstrip("o0")
    skey = str(cookies.get("p_skey") or cookies.get("skey") or "")
    if not uin or not skey:
        return {"success": False, "description": "qzone_cookie_unavailable",
                "error": "NapCat 返回的 cookie 缺 uin/p_skey；没发出去。",
                "attempted_network": False}
    gtk = generate_gtk(skey)
    cookie_header = "; ".join(f"{k}={v}" for k, v in cookies.items())
    post_data = {
        "syn_tweet_verson": "1", "paramstr": "1", "who": "1", "con": text,
        "feedversion": "1", "ver": "1", "ugc_right": "1", "to_sign": "0",
        "hostuin": uin, "code_version": "1", "format": "json",
        "qzreferrer": "https://user.qzone.qq.com/" + uin,
    }
    images = list(images or [])
    if images:
        pic_bos: list[str] = []
        richvals: list[str] = []
        for image in images:
            if not isinstance(image, (bytes, bytearray)) or not 0 < len(image) <= 8 * 1024 * 1024:
                return {"success": False, "description": "qzone_bad_image",
                        "error": "配图格式/大小不对（必须小于8MB）；没发出去。",
                        "attempted_network": False}
        try:
            for image in images:
                pic_bo, richval = await asyncio.to_thread(
                    _upload_image, bytes(image), cookies, uin, str(cookies.get("skey") or ""),
                    gtk, cookie_header, timeout)
                pic_bos.append(pic_bo)
                richvals.append(richval)
        except (OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError,
                json.JSONDecodeError) as exc:
            logger.warning("qzone builtin image upload failed: %s", type(exc).__name__)
            return {"success": False, "description": "qzone_image_upload_failed",
                    "error": "图片上传失败，说说没有发出去。", "attempted_network": True}
        post_data["pic_bo"] = ",".join(pic_bos)
        post_data["richtype"] = "1"
        post_data["richval"] = "\t".join(richvals)
    body = urllib.parse.urlencode(post_data).encode("utf-8")
    query = urllib.parse.urlencode({"g_tk": gtk, "uin": uin})
    try:
        status, text_resp = await asyncio.to_thread(
            _post_text, PUBLISH_URL + "?" + query, body, cookie_header, timeout)
    except (OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError) as exc:
        logger.warning("qzone builtin publish failed: %s", type(exc).__name__)
        return {"success": False, "description": "qzone_send_failed",
                "error": "Qzone 网络请求失败；不知道有没有发出，不要马上再发。",
                "attempted_network": True}
    if status != 200:
        return {"success": False, "description": "qzone_send_failed",
                "error": f"Qzone 返回 HTTP {status}；没确认发出去。",
                "attempted_network": True}
    try:
        payload = json.loads(text_resp)
    except ValueError:
        return {"success": False, "description": "qzone_bad_reply",
                "error": "Qzone 返回内容不是 JSON；没确认发出去。",
                "attempted_network": True}
    code = payload.get("code") if isinstance(payload, dict) else None
    if str(code) != "0":
        detail = str(payload.get("message") or payload.get("msg") or "")[:160]
        return {"success": False, "description": "qzone_send_failed",
                "error": f"Qzone 拒绝发布 code={code} {detail}".strip(),
                "attempted_network": True}
    tid = str(payload.get("tid") or (payload.get("data") or {}).get("tid") or "")[:120]
    if not tid:
        return {"success": False, "description": "qzone_bad_reply",
                "error": "Qzone 返回 code=0 但没有动态ID；没确认发出去。",
                "attempted_network": True}
    return {"success": True, "description": "qzone_shared", "tid": tid,
            "message": f"说说发送成功，动态ID：{tid}", "attempted_network": True,
            "image_count": len(images)}
