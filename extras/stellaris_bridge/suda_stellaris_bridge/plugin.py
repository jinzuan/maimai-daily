"""麦麦的 Stellaris 桥（v0.2.1；默认只读，可选写）。

MaiBot 插件侧：通过宿主机 HTTP 网关（token）调用 Yidhar stellaris-mcp。
默认只开放只读工具；`allow_write=true` + 网关 `--allow-write` 后
`stellaris_act` 才放行写工具。
"""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any
import urllib.error
import urllib.request

from maibot_sdk import Field, MaiBotPlugin, PluginConfigBase, Tool

logger = logging.getLogger(__name__)
READONLY_PREFIXES = ("stellaris_get_", "stellaris_list_", "stellaris_find_")


class StellarisSection(PluginConfigBase):
    name: str = Field(default="suda_stellaris_bridge", description="插件名")
    config_version: str = Field(default="0.1.0", description="配置版本")
    enabled: bool = Field(default=True, description="启用 Stellaris 桥接")
    gateway_url: str = Field(default="http://127.0.0.1:18999", description="宿主机 HTTP 网关")
    token_file: str = Field(default="token.txt",
                            description="网关 token 文件（不放仓库）")
    timeout_seconds: int = Field(default=45, description="HTTP 超时秒数")
    allow_write: bool = Field(default=False,
                              description="开放写工具（stelllaris_act）；网关也必须 --allow-write")


class StellarisBridgeConfig(PluginConfigBase):
    plugin: StellarisSection = Field(default_factory=StellarisSection)


def _token(cfg: StellarisSection) -> str:
    path = Path(str(cfg.token_file))
    if not path.is_absolute():
        path = Path(__file__).resolve().parent / path
    return path.read_text(encoding="utf-8").strip()


def _request(cfg: StellarisSection, method: str, path: str,
             body: dict[str, Any] | None = None, timeout: float | None = None) -> dict[str, Any]:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        str(cfg.gateway_url).rstrip("/") + path, data=data, method=method,
        headers={"Authorization": "Bearer " + _token(cfg),
                 **({"Content-Type": "application/json"} if data else {})})
    try:
        with urllib.request.urlopen(req, timeout=int(timeout if timeout is not None
                                                      else cfg.timeout_seconds)) as resp:
            obj = json.loads(resp.read().decode("utf-8", "replace"))
            return obj if isinstance(obj, dict) else {"ok": False, "error": "bad_gateway_json"}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            detail = json.loads(raw)
        except ValueError:
            detail = {}
        return {"ok": False, "error": f"http_{exc.code}", "detail": detail}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"ok": False, "error": type(exc).__name__}
    except ValueError:
        return {"ok": False, "error": "bad_gateway_json"}


def _callback(cfg: StellarisSection, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """默认只允许只读前缀；cfg.allow_write=true 时放行 stellaris_*（网关再检查）。"""
    name = str(tool)
    if not name.startswith("stellaris_"):
        return {"ok": False, "error": "tool_not_allowed", "name": tool}
    if not getattr(cfg, "allow_write", False) and not name.startswith(READONLY_PREFIXES):
        return {"ok": False, "error": "tool_not_allowed", "name": tool}
    try:
        return _request(cfg, "POST", "/v1/call", {"name": name, "arguments": arguments})
    except OSError:
        return {"ok": False, "error": "bridge_request_failed"}


class StellarisBridgePlugin(MaiBotPlugin):
    config_model = StellarisBridgeConfig

    async def on_load(self) -> None:
        logger.info("麦麦的 Stellaris 桥 v0.2.1 已装载（allow_write=%s）", self._cfg().allow_write)

    async def on_unload(self) -> None:
        logger.info("麦麦的 Stellaris 只读桥已卸载")

    async def on_config_update(self, scope: str, config_data: dict, version: str) -> None:
        logger.info("Stellaris 桥接配置更新: scope=%s version=%s", scope, version)

    def _cfg(self) -> StellarisSection:
        return self.config.plugin

    def _off(self) -> dict[str, Any] | None:
        if not self._cfg().enabled:
            return {"success": False, "description": "disabled", "error": "Stellaris 桥接已停用。"}
        return None

    @Tool(
        "stellaris_status",
        brief_description="看麦麦当前群星状态（是否在游戏/画面）；只读",
        detailed_description=(
            "通过宿主机原生桥只读查询群星当前状态。先用它；返回 screen（main_menu / in_game 等）、没开就用 stellaris_power(action='start')、"
            "in_game 等。没开游戏或宿主机桥断开时会返回错误，别假装玩过。"
        ),
        parameters={},
        timeout_ms=50000,
    )
    async def tool_stellaris_status(self, **kwargs: Any) -> dict[str, Any]:
        del kwargs
        off = self._off()
        if off:
            return off
        cfg = self._cfg()
        r = await asyncio.to_thread(_request, cfg, "GET", "/v1/status")
        if not r.get("ok"):
            err = r.get("error") or r.get("text") or "bridge_error"
            out = {"success": False, "description": "bridge_error",
                   "error": str(err)[:300], "text": str(r.get("text") or "")[:1500]}
            if "Named Pipe" in str(err) + str(r.get("text") or ""):
                out["hint"] = ("游戏现在没开或桥没通。想玩可用 stellaris_power(action='start') "
                               "自己打开；玩完用 action='stop' 关掉。")
            return out
        data = r.get("data")
        text = r.get("text") or ""
        if not data:
            return {"success": True, "description": "ok", "content": text[:2000], "text": text[:2000]}
        return {"success": True, "description": "ok",
                "content": "群星状态：" + json.dumps(data, ensure_ascii=False)[:2000], "status": data}

    @Tool(
        "stellaris_power",
        brief_description="自己开/关群星游戏（不是网关）",
        detailed_description=(
            "action=start：用宿主机 stl launch 启动群星，等命名管道和主菜单（通常几十秒；已开则 already_running）。"
            "到主菜单后可自己玩：用 stellaris_read(tool='stellaris_list_saves') 看老存档，"
            "再 stellaris_act(tool='stellaris_load_game', arguments='{}') 读最新（被拒就换兼容的 campaign/file）；"
            "开新局用 stellaris_act(tool='stellaris_new_game', arguments='{...}')："
            "想选已有国家，先 stellaris_read(tool='stellaris_list_empire_designs') 查 key，给 empire='<key>'；"
            "想自定义国家，用 stellaris_act(tool='stellaris_save_empire_design', ...) 先 validate_only 后再 new_game。"
            "任何时候可用 stellaris_act(tool='stellaris_save_game', arguments='{}') 存档。"
            "action=stop：在游戏里会先自动存档（auto_close_时间）→回主菜单→关闭 stellaris.exe；"
            "不在游戏里就直接关；没开返回 already_stopped。游戏不必一直挂着：想玩再 start，走前 stop。"
            "需 allow_write=true 且网关 --allow-write。"
        ),
        parameters={"action": {"type": "string", "required": True, "description": "start / stop"}},
        timeout_ms=240000,
    )
    async def tool_stellaris_power(self, action: str = "", **kwargs: Any) -> dict[str, Any]:
        del kwargs
        off = self._off()
        if off:
            return off
        cfg = self._cfg()
        if not getattr(cfg, "allow_write", False):
            return {"success": False, "description": "write_disabled",
                    "error": "自助开关需插件 allow_write=true 且网关 --allow-write。"}
        act = str(action or "").strip().lower()
        if act not in ("start", "stop"):
            return {"success": False, "description": "bad_action", "error": "action 只能是 start / stop。"}
        r = await asyncio.to_thread(_request, cfg, "POST", "/v1/control", {"action": act}, 240.0)
        if not r.get("ok"):
            detail = r.get("detail") if isinstance(r.get("detail"), dict) else {}
            msg = detail.get("error") or r.get("error") or "power_error"
            hint = str(detail.get("hint") or r.get("hint") or "")[:500]
            return {"success": False, "description": "power_error", "error": str(msg)[:300],
                    "hint": hint, "detail": detail}
        if act == "start":
            if r.get("already_running"):
                text = "群星已经开着；直接用 stellaris_status 看状态。"
            else:
                text = ("群星已启动（%s）。接着：stellaris_read(tool='stellaris_list_saves') 看存档，"
                        "stellaris_act(tool='stellaris_load_game', arguments='{}') 继续最新，"
                        "或 stellaris_act(tool='stellaris_new_game', arguments='{}') 开新局。"
                        "玩完记得 stellaris_power(action='stop') 关掉。") % (r.get("screen") or "启动中")
        else:
            text = ("群星已关闭（没开则无需关）。" if not r.get("already_stopped")
                    else "群星本来就是关着的。")
        return {"success": True, "description": "ok", "content": text, **r}

    @Tool(
        "stellaris_tools",
        brief_description="列出麦麦可用的群星只读工具名与简介（可按关键词筛）",
        detailed_description=(
            "只读。返回 Yidhar stellaris-mcp 的工具名和短描述，可按 query 关键词过滤。"
            "确认名字后用 stellaris_read(tool=..., arguments='{...}') 调。"
        ),
        parameters={"query": {"type": "string", "description": "可选关键词，如 fleet / research / events"}},
        timeout_ms=50000,
    )
    async def tool_stellaris_tools(self, query: str = "", **kwargs: Any) -> dict[str, Any]:
        del kwargs
        off = self._off()
        if off:
            return off
        r = await asyncio.to_thread(_request, self._cfg(), "GET", "/v1/tools")
        if not r.get("ok"):
            return {"success": False, "description": "bridge_error", "error": str(r.get("error"))[:300]}
        q = str(query or "").strip().lower()
        rows = [t for t in (r.get("tools") or []) if not q or q in
                ((t.get("name") or "") + " " + (t.get("description") or "")).lower()]
        rows = rows[:60]
        return {"success": True, "description": "ok", "count": len(rows),
                "content": "\n".join(f"{t.get('name')}: {(t.get('description') or '')[:180]}" for t in rows),
                "tools": [{"name": t.get("name"), "description": (t.get("description") or "")[:180]}
                          for t in rows]}

    @Tool(
        "stellaris_read",
        brief_description="调用群星只读查询工具（如 get_status / get_research_state / get_fleets）",
        detailed_description=(
            "只读查询：tool 必须是 stellaris_get_* / stellaris_list_* / stellaris_find_* 的完整名字；"
            "arguments 是 JSON 对象字符串，默认 '{}'。先用 stellaris_tools 查名字。"
            "写动作（暂停/科研/事件选择/新游戏等）用 stellaris_act；需 allow_write=true 且网关 --allow-write。"
        ),
        parameters={
            "tool": {"type": "string", "required": True, "description": "以 stellaris_get_/list_/find_ 开头的只读工具名"},
            "arguments": {"type": "string", "description": "JSON 对象字符串，例如 {\"section\":\"overview\"}"},
            "max_chars": {"type": "integer", "description": "返回文本最多字符，500-12000，默认6000"},
        },
        timeout_ms=60000,
    )
    async def tool_stellaris_read(self, tool: str = "", arguments: str = "{}",
                                  max_chars: int = 6000, **kwargs: Any) -> dict[str, Any]:
        del kwargs
        off = self._off()
        if off:
            return off
        try:
            args = json.loads(arguments or "{}")
            if not isinstance(args, dict):
                raise ValueError
        except ValueError:
            return {"success": False, "description": "bad_arguments", "error": "arguments 要 JSON object。"}
        name = str(tool or "").strip()
        if not name.startswith(READONLY_PREFIXES):
            return {"success": False, "description": "tool_not_allowed",
                    "error": "目前只开放 stellaris_get_/list_/find_ 只读工具。"}
        cap = max(500, min(12000, int(max_chars or 6000)))
        r = await asyncio.to_thread(_callback, self._cfg(), name, args)
        if not r.get("ok"):
            err = r.get("error") or "bridge_error"
            text = r.get("text") or ""
            return {"success": False, "description": "bridge_error",
                    "error": str(err)[:300], "text": text[:cap]}
        text = str(r.get("text") or "")
        return {"success": True, "description": "ok", "content": text[:cap],
                "truncated": len(text) > cap, "text": text[:cap]}

    @Tool(
        "stellaris_act",
        brief_description="执行群星写操作（需宿主机与插件同时开放 allow_write）",
        detailed_description=(
            "改变群星状态：pause、调速、选科研、事件选择、移动舰队、行星 building、新游戏/存档/读档等。"
            "只有 allow_write=true 且网关 --allow-write 才可用；调前先用 stellaris_status / stellaris_read "
            "确认状态，parameters 用 stellaris_tools 查（不要猜）。arguments 是 JSON 对象字符串。"
            "这是你自己的游戏：可自己决定 new_game / load_game / save_game / exit_to_main_menu；走前先存档（stellaris_power(action='stop') 会自动存）。"
        ),
        parameters={
            "tool": {"type": "string", "required": True, "description": "写工具完整名，如 stellaris_set_paused"},
            "arguments": {"type": "string", "description": "JSON 对象字符串，默认 '{}'"},
            "max_chars": {"type": "integer", "description": "返回文本最多字符，500-12000，默认6000"},
        },
        timeout_ms=60000,
    )
    async def tool_stellaris_act(self, tool: str = "", arguments: str = "{}",
                                 max_chars: int = 6000, **kwargs: Any) -> dict[str, Any]:
        del kwargs
        off = self._off()
        if off:
            return off
        cfg = self._cfg()
        if not getattr(cfg, "allow_write", False):
            return {"success": False, "description": "write_disabled",
                    "error": "写操作未开放：插件 allow_write=true 且宿主机网关 --allow-write 才可用。"}
        try:
            args = json.loads(arguments or "{}")
            if not isinstance(args, dict):
                raise ValueError
        except ValueError:
            return {"success": False, "description": "bad_arguments", "error": "arguments 要 JSON object。"}
        name = str(tool or "").strip()
        if not name.startswith("stellaris_"):
            return {"success": False, "description": "tool_not_allowed",
                    "error": "tool 需是 stellaris_ 开头。"}
        cap = max(500, min(12000, int(max_chars or 6000)))
        r = await asyncio.to_thread(_callback, cfg, name, args)
        if not r.get("ok"):
            return {"success": False, "description": "bridge_error",
                    "error": str(r.get("error") or "bridge_error")[:300], "text": str(r.get("text") or "")[:cap]}
        text = str(r.get("text") or "")
        return {"success": True, "description": "ok", "content": text[:cap],
                "truncated": len(text) > cap, "text": text[:cap]}


def create_plugin() -> StellarisBridgePlugin:
    return StellarisBridgePlugin()
