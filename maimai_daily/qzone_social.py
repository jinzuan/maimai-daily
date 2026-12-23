"""Built-in Qzone social reads/actions via NapCat cookies (no Maizone dependency)."""
from __future__ import annotations

import asyncio
import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from maimai_daily.qzone_direct import (COOKIE_API, COOKIE_DOMAIN, cookies_from_adapter,
                                       generate_gtk)

logger = logging.getLogger(__name__)
LIST_URL = "https://user.qzone.qq.com/proxy/domain/taotao.qq.com/cgi-bin/emotion_cgi_msglist_v6"
LIKE_LIST_URL = ("https://user.qzone.qq.com/proxy/domain/users.qzone.qq.com/cgi-bin/likes/"
                 "get_like_list_app")
DOLIKE_URL = ("https://user.qzone.qq.com/proxy/domain/w.qzone.qq.com/cgi-bin/likes/"
              "internal_dolike_app")
COMMENT_URL = ("https://user.qzone.qq.com/proxy/domain/taotao.qzone.qq.com/cgi-bin/"
               "emotion_cgi_re_feeds")
FRIEND_FEEDS_URL = ("https://user.qzone.qq.com/proxy/domain/ic2.qzone.qq.com/cgi-bin/feeds/"
                    "feeds3_html_more")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/138.0.0.0 Safari/537.36"


def _http(url: str, cookies: dict[str, str], *, params: dict[str, Any] | None = None,
          data: dict[str, Any] | None = None, timeout: float = 20.0) -> tuple[int, str]:
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    body = urllib.parse.urlencode(data).encode("utf-8") if data is not None else None
    cookie_header = "; ".join(f"{k}={v}" for k, v in cookies.items())
    req = urllib.request.Request(url, data=body, method="POST" if body is not None else "GET",
                                 headers={"User-Agent": UA, "Referer": "https://user.qzone.qq.com/",
                                          "Origin": "https://user.qzone.qq.com",
                                          "Cookie": cookie_header})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(resp.status), resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return int(exc.code), exc.read().decode("utf-8", "replace")[:1000]


def _jsonp(text: str) -> Any:
    raw = str(text or "").strip()
    if "(" in raw and raw.endswith((");", ")")):
        raw = raw[raw.find("(") + 1:raw.rfind(")")].strip()
    raw = raw.replace("undefined", "null")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        try:
            import json5
        except ImportError:
            raise
        return json5.loads(raw)


def _code_of(text: str) -> int | None:
    import re
    try:
        data = _jsonp(text)
        if isinstance(data, dict) and "code" in data:
            return int(data.get("code"))
    except ValueError:
        pass
    m = re.search(r"""["']?code["']?\s*:\s*(-?\d+)""", str(text or ""))
    return int(m.group(1)) if m else None


async def _get_cookies(call: Any) -> dict[str, str]:
    reply = await asyncio.wait_for(
        call(COOKIE_API, params={"domain": COOKIE_DOMAIN}), timeout=20.0)
    cookies = cookies_from_adapter(reply)
    if not str(cookies.get("uin") or "").strip() or not str(cookies.get("p_skey") or ""):
        raise ValueError("qzone_cookie_unavailable")
    return cookies


def _own_uin(cookies: dict[str, str]) -> str:
    return str(cookies.get("uin") or "").lstrip("o0")


def _parse_comment(c: dict[str, Any]) -> dict[str, Any]:
    replies = []
    for sub in c.get("list_3") or []:
        if not isinstance(sub, dict):
            continue
        replies.append({"comment_tid": str(sub.get("tid") or ""),
                        "author": str(sub.get("name") or ""),
                        "author_qq": str(sub.get("uin") or ""),
                        "content": str(sub.get("content") or ""),
                        "time": str(sub.get("createTime") or "")})
    return {"comment_tid": str(c.get("tid") or ""), "author": str(c.get("name") or ""),
            "author_qq": str(c.get("uin") or ""), "content": str(c.get("content") or ""),
            "time": str(c.get("createTime2") or c.get("createTime") or ""),
            "replies": replies}


def _parse_feed(m: dict[str, Any], target_qq: str) -> dict[str, Any]:
    comments = [_parse_comment(c) for c in (m.get("commentlist") or []) if isinstance(c, dict)]
    ct = m.get("created_time")
    if str(ct or "").isdigit():
        from maimai_daily.timeutil import local_dt
        ct = local_dt(float(ct)).strftime("%Y-%m-%d %H:%M:%S")
    return {"target_qq": str(target_qq), "feed_tid": str(m.get("tid") or ""),
            "created_time": str(ct or m.get("createTime") or ""),
            "content": str(m.get("content") or ""),
            "comments_count": int(m.get("cmtnum") or len(comments) or 0),
            "comments": comments}


def _mark_self(feed: dict[str, Any], self_uin: str) -> dict[str, Any]:
    for c in feed.get("comments") or []:
        mine = str(c.get("author_qq") or "").lstrip("o0") == self_uin.lstrip("o0")
        c["is_mine"] = mine
        for sub in c.get("replies") or []:
            sm = str(sub.get("author_qq") or "").lstrip("o0") == self_uin.lstrip("o0")
            sub["is_mine"] = sm
            sub["is_reply_to_you"] = mine and not sm
    return feed


def _fetch_own_sync(cookies: dict[str, str], uin: str, num: int) -> list[dict[str, Any]]:
    status, text = _http(LIST_URL, cookies, params={
        "g_tk": generate_gtk(cookies.get("p_skey", "")), "uin": uin, "ftype": 0, "sort": 0,
        "pos": 0, "num": num, "replynum": 100, "callback": "_preloadCallback",
        "code_version": 1, "format": "jsonp", "need_comment": 1, "need_private_comment": 1})
    if status != 200:
        raise RuntimeError(f"qzone_list_http_{status}")
    data = _jsonp(text)
    if int(data.get("code") or 0) != 0:
        raise RuntimeError(f"qzone_list_code_{data.get('code')}")
    return [_parse_feed(m, uin) for m in (data.get("msglist") or []) if isinstance(m, dict)]


def _fetch_friend_feeds_sync(cookies: dict[str, str], uin: str) -> list[dict[str, Any]]:
    status, text = _http(FRIEND_FEEDS_URL, cookies, params={
        "uin": uin, "scope": 0, "view": 1, "filter": "all", "flag": 1, "applist": "all",
        "pagenum": 1, "aisortEndTime": 0, "aisortOffset": 0, "aisortBeginTime": 0,
        "begintime": 0, "format": "json", "g_tk": generate_gtk(cookies.get("p_skey", "")),
        "useutf8": 1, "outputhtmlfeed": 1})
    if status != 200:
        raise RuntimeError(f"qzone_friends_http_{status}")
    data = _jsonp(text)
    rows = ((data.get("data") or {}).get("data") if isinstance(data, dict) else None) or []
    feeds: list[dict[str, Any]] = []
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        BeautifulSoup = None
    for feed in rows:
        if not isinstance(feed, dict) or str(feed.get("appid") or "") != "311":
            continue
        target = str(feed.get("uin") or "")
        tid = str(feed.get("key") or "")
        if not target or not tid:
            continue
        if target.lstrip("o0") == uin.lstrip("o0"):
            continue
        html = str(feed.get("html") or "")
        content = ""
        if BeautifulSoup is not None and html:
            soup = BeautifulSoup(html, "html.parser")
            node = soup.find("div", class_="f-info") or soup.find(class_="txt-box")
            content = node.get_text(" ", strip=True) if node else soup.get_text(" ", strip=True)
        else:
            import re
            content = re.sub(r"<[^>]+>", " ", html)
        feeds.append({"target_qq": target, "feed_tid": tid,
                      "author": str(feed.get("name") or feed.get("nickname") or ""),
                      "created_time": str(feed.get("feedstime") or ""),
                      "content": content.strip()[:1000]})
    return feeds


def _likes_sync(cookies: dict[str, str], uin: str, target_qq: str,
                tid: str) -> dict[str, Any]:
    unikey = f"http://user.qzone.qq.com/{target_qq}/mood/{tid}"
    status, text = _http(LIKE_LIST_URL, cookies, params={
        "uin": uin, "unikey": unikey, "begin_uin": 0, "query_count": 60, "if_first_page": 1,
        "g_tk": generate_gtk(cookies.get("p_skey", "")), "format": "json"})
    if status != 200:
        return {"error": f"http_{status}", "total": None, "likers": []}
    try:
        data = _jsonp(text)
        payload = data.get("data") or {}
        likers = []
        for item in payload.get("like_uin_info") or []:
            if isinstance(item, dict):
                likers.append({"nickname": str(item.get("nick") or item.get("name") or ""),
                               "qq": str(item.get("fuin") or item.get("uin") or "")})
        dolike = str(payload.get("is_dolike", "")).strip().lower()
        return {"total": int(payload.get("total_number") or len(likers)),
                "is_dolike": dolike in ("1", "true"), "likers": likers}
    except (ValueError, TypeError, KeyError):
        return {"error": "bad_like_reply", "total": None, "likers": []}


def _load_seen(path: str | Path | None) -> list[str]:
    if not path:
        return []
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return [str(x) for x in (data.get("friend_seen_tids") or [])] if isinstance(data, dict) else []
    except (OSError, ValueError, TypeError):
        return []


def _save_seen(path: str | Path | None, tids: list[str]) -> None:
    if not path:
        return
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps({"friend_seen_tids": tids[-300:]}, ensure_ascii=False),
                   encoding="utf-8")
    tmp.replace(p)


async def _attach_likes(call: Any, cookies: dict[str, str], uin: str,
                        feed: dict[str, Any]) -> None:
    likes = await asyncio.to_thread(_likes_sync, cookies, uin, feed["target_qq"],
                                    feed["feed_tid"])
    feed["likes"] = likes


async def read_qzone(call: Any, *, scope: str = "own", target_qq: str = "", feed_tid: str = "",
                     num: int = 3, include_likes: bool | None = None,
                     mark_seen: bool = True, seen_path: str | Path | None = None) -> dict[str, Any]:
    """Read own/friends Qzone. Friends returns only unseen tids and reports remaining_new."""
    try:
        cookies = await _get_cookies(call)
    except (asyncio.TimeoutError, OSError, RuntimeError, ValueError, TypeError, KeyError,
            AttributeError) as exc:
        return {"success": False, "description": "qzone_cookie_unavailable",
                "error": "读 Qzone 失败：拿不到 NapCat 登录凭证。",
                "detail": type(exc).__name__}
    uin = _own_uin(cookies)
    n = max(1, min(int(num or 3), 10))
    want_likes = (scope == "own") if include_likes is None else bool(include_likes)
    try:
        if scope == "friends":
            feeds = await asyncio.to_thread(_fetch_friend_feeds_sync, cookies, uin)
            seen = _load_seen(seen_path)
            seen_set = set(seen)
            new = [f for f in feeds if f["feed_tid"] not in seen_set]
            chosen = new[:n]
            remaining = max(0, len(new) - len(chosen))
            if mark_seen and chosen:
                _save_seen(seen_path, seen + [f["feed_tid"] for f in chosen])
            for f in chosen:
                f["is_new"] = True
            if not chosen:
                return {"success": True, "scope": "friends", "feeds": [], "has_new": False,
                        "remaining_new": 0, "content": "没有新的好友动态了（已看完最新的）。"}
            for f in chosen:
                if want_likes:
                    await _attach_likes(call, cookies, uin, f)
            return {"success": True, "scope": "friends", "feeds": chosen, "has_new": True,
                    "remaining_new": remaining}
        if scope not in ("own", "friend"):
            return {"success": False, "description": "bad_scope",
                    "error": "scope 只能是 own / friends / friend。"}
        if scope == "friend":
            target_qq = str(target_qq or "").strip()
            if not target_qq:
                return {"success": False, "description": "missing_target",
                        "error": "scope=friend 要 target_qq；scope=friends 会列可看的好友动态。"}
            feeds = await asyncio.to_thread(_fetch_own_sync, cookies, target_qq, n)
        else:
            feeds = await asyncio.to_thread(_fetch_own_sync, cookies, uin, n)
        if feed_tid:
            feeds = [f for f in feeds if f["feed_tid"] == str(feed_tid)]
        for f in feeds:
            _mark_self(f, uin)
        if want_likes:
            for f in feeds:
                await _attach_likes(call, cookies, uin, f)
        return {"success": True, "scope": scope, "feeds": feeds,
                "has_new": bool(feeds)}
    except (asyncio.TimeoutError, OSError, urllib.error.URLError, ValueError, RuntimeError,
            TypeError, KeyError) as exc:
        return {"success": False, "description": "qzone_read_failed",
                "error": "读 Qzone 失败：" + type(exc).__name__ + " " + str(exc)[:160]}


def _like_feed_sync(cookies: dict[str, str], uin: str, target_qq: str, tid: str) -> tuple[bool, str]:
    data = {"qzreferrer": f"https://user.qzone.qq.com/{uin}", "opuin": uin,
            "unikey": f"http://user.qzone.qq.com/{target_qq}/mood/{tid}",
            "curkey": f"http://user.qzone.qq.com/{target_qq}/mood/{tid}", "appid": 311,
            "from": 1, "typeid": 0, "abstime": int(__import__("time").time()), "fid": tid,
            "active": 0, "format": "json", "fupdate": 1}
    status, text = _http(DOLIKE_URL, cookies, params={"g_tk": generate_gtk(cookies.get("p_skey", ""))},
                         data=data)
    if status != 200:
        return False, f"http_{status}"
    code = _code_of(text)
    if code == 0:
        return True, "ok"
    return False, f"code_{code}"


def _comment_sync(cookies: dict[str, str], uin: str, target_qq: str, tid: str,
                  content: str, reply_comment: dict[str, str] | None = None) -> tuple[bool, str]:
    data: dict[str, Any] = {
        "topicId": f"{target_qq}_{tid}__1", "uin": uin, "hostUin": target_qq,
        "feedsType": 100, "inCharset": "utf-8", "outCharset": "utf-8", "plat": "qzone",
        "source": "ic", "platformid": 52, "format": "fs", "ref": "feeds", "content": content}
    if reply_comment:
        qq = str(reply_comment.get("comment_qq") or "")
        nick = str(reply_comment.get("comment_nick") or "")
        tid_c = str(reply_comment.get("comment_tid") or "")
        if not qq or not tid_c:
            return False, "missing_reply_target"
        data.update({"content": f"@{{uin:{qq},nick:{nick},auto:1}}{content}",
                     "commentId": tid_c, "commentUin": qq, "richtype": "", "richval": "",
                     "paramstr": "1"})
    status, text = _http(COMMENT_URL, cookies, params={"g_tk": generate_gtk(cookies.get("p_skey", ""))},
                         data=data)
    if status != 200:
        return False, f"http_{status}"
    code = _code_of(text)
    if code == 0:
        return True, "ok"
    return False, f"code_{code}"


async def act_qzone(call: Any, *, action: str, target_qq: str = "", feed_tid: str = "",
                    content: str = "", comment_tid: str = "", comment_qq: str = "",
                    comment_nick: str = "", include_likes: bool = False) -> dict[str, Any]:
    """like_feed / comment_feed / reply_comment through built-in Qzone cookies."""
    try:
        cookies = await _get_cookies(call)
    except (asyncio.TimeoutError, OSError, RuntimeError, ValueError, TypeError, KeyError,
            AttributeError) as exc:
        return {"success": False, "description": "qzone_cookie_unavailable",
                "error": "没拿到 Qzone 登录凭证；没做动作。", "detail": type(exc).__name__}
    target_qq = str(target_qq or "").strip()
    feed_tid = str(feed_tid or "").strip()
    if not target_qq or not feed_tid:
        return {"success": False, "description": "missing_target",
                "error": "需要 target_qq 和 feed_tid（先用 life_qzone_read 拿到）。"}
    uin = _own_uin(cookies)
    try:
        same_as_self = target_qq.lstrip("o0") == uin.lstrip("o0")
        if action == "comment_feed" and same_as_self:
            return {"success": False, "description": "own_post_top_level_blocked",
                    "error": "别主动给自己的说说发新评论；别人留下的评论可以用 reply_comment 回。"}
        if action == "reply_comment" and str(comment_qq or "").lstrip("o0") == uin.lstrip("o0"):
            return {"success": False, "description": "self_reply_blocked",
                    "error": "不回复自己的评论；别人回复你的留言时才可以接话。"}
        if action == "like_feed":
            if include_likes:
                likes = await asyncio.to_thread(_likes_sync, cookies, uin, target_qq, feed_tid)
                if likes.get("is_dolike"):
                    return {"success": True, "description": "already_liked",
                            "content": "这条说说之前已经点过赞了，不用重复点。"}
            ok, detail = await asyncio.to_thread(_like_feed_sync, cookies, uin, target_qq, feed_tid)
        elif action == "comment_feed":
            text = str(content or "").strip()
            if not text:
                return {"success": False, "description": "missing_content", "error": "写点评论内容。"}
            if len(text) > 200:
                return {"success": False, "description": "too_long", "error": "评论压到200字内。"}
            ok, detail = await asyncio.to_thread(_comment_sync, cookies, uin, target_qq, feed_tid, text)
        elif action == "reply_comment":
            text = str(content or "").strip()
            if not text:
                return {"success": False, "description": "missing_content", "error": "写点回复内容。"}
            if len(text) > 200:
                return {"success": False, "description": "too_long", "error": "回复压到200字内。"}
            ok, detail = await asyncio.to_thread(
                _comment_sync, cookies, uin, target_qq, feed_tid, text,
                {"comment_tid": comment_tid, "comment_qq": comment_qq,
                 "comment_nick": comment_nick})
        else:
            return {"success": False, "description": "bad_action",
                    "error": "action 只能是 like_feed / comment_feed / reply_comment。"}
        if not ok:
            return {"success": False, "description": "qzone_action_failed",
                    "error": "Qzone 没成功确认这次操作（" + detail + "）；不要当已成功，也不要连点重试。"}
        return {"success": True, "description": "qzone_action_ok",
                "content": "操作成功：" + action + "。别重复操作，也别在群里刷这件事。"}
    except (asyncio.TimeoutError, OSError, urllib.error.URLError, ValueError, RuntimeError,
            TypeError, KeyError) as exc:
        return {"success": False, "description": "qzone_action_failed",
                "error": "Qzone 操作失败：" + type(exc).__name__ + " " + str(exc)[:160]}
