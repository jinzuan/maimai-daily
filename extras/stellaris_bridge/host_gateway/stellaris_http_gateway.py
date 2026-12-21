"""Read-only (default) HTTP gateway for Yidhar/stellaris-mcp on the Windows host.

The MCP server is stdio-only and the game only accepts named-pipe clients on
this machine.  This gateway wraps one MCP subprocess in a tiny authenticated
loopback HTTP API so a remote agent host can use it through a private tunnel.
Standard library only.
"""
from __future__ import annotations

import argparse
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from typing import Any

READONLY_PREFIXES = ("stellaris_get_", "stellaris_list_", "stellaris_find_")
DEFAULT_MCP = str(Path.home() / "Documents" / "Paradox Interactive" / "Stellaris"
                  / "plugins" / "stellaris-mcp" / "mcp-server" / "dist" / "index.js")
DEFAULT_NODE = __import__("shutil").which("node") or r"C:\Program Files\nodejs\node.exe"
DEFAULT_STL = r"D:\Apps\StellarisLauncher\stl.exe"
GAME_PROCESS = "stellaris.exe"
GAME_PIPE = r"\\.\pipe\stellaris_mcp_bridge"
SHOT_SCRIPT = Path(__file__).with_name("stellaris_screenshot.ps1")


class McpError(RuntimeError):
    pass


class McpStdioClient:
    """Minimal newline-delimited JSON-RPC client for one MCP stdio process."""

    def __init__(self, node: str, server: str, timeout: float = 45.0):
        self.node, self.server, self.timeout = node, server, timeout
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._cv = threading.Condition()
        self._replies: dict[int, dict] = {}
        self._next_id = 0
        self._dead = True
        self._reader: threading.Thread | None = None

    def start(self) -> None:
        self._proc = subprocess.Popen(
            [self.node, self.server], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", bufsize=1)
        self._dead = False
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()
        self._request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                     "clientInfo": {"name": "stellaris-http-gateway", "version": "0.1"}})
        self._notify("notifications/initialized")
        listed = self._request("tools/list", {})
        self._tools = listed.get("result", {}).get("tools", [])

    def _notify(self, method: str) -> None:
        if not self._proc or not self._proc.stdin:
            raise McpError("mcp_not_started")
        self._proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method}) + "\n")
        self._proc.stdin.flush()

    def _read_loop(self) -> None:
        assert self._proc and self._proc.stdout
        for line in self._proc.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if isinstance(msg.get("id"), int):
                with self._cv:
                    self._replies[msg["id"]] = msg
                    self._cv.notify_all()
        with self._cv:
            self._dead = True
            self._cv.notify_all()

    def _request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if self._dead or not self._proc or not self._proc.stdin:
                raise McpError("mcp_not_running")
            self._next_id += 1
            rid = self._next_id
            try:
                self._proc.stdin.write(json.dumps(
                    {"jsonrpc": "2.0", "id": rid, "method": method, "params": params},
                    ensure_ascii=False) + "\n")
                self._proc.stdin.flush()
            except (BrokenPipeError, OSError) as exc:
                raise McpError("mcp_write_failed") from exc
            deadline = time.monotonic() + self.timeout
            with self._cv:
                while rid not in self._replies:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise McpError("mcp_timeout")
                    if self._dead and rid not in self._replies:
                        raise McpError("mcp_closed")
                    self._cv.wait(min(remaining, 1.0))
                return self._replies.pop(rid)

    def tools(self) -> list[dict[str, Any]]:
        return list(self._tools)

    def call(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        return self._request("tools/call", {"name": name, "arguments": arguments or {}})

    def close(self) -> None:
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self._proc.kill()


def read_only(name: str) -> bool:
    return any(name.startswith(prefix) for prefix in READONLY_PREFIXES)


def result_payload(response: dict[str, Any]) -> dict[str, Any]:
    """Convert an MCP tools/call reply to a small JSON payload without losing the text."""
    if "error" in response:
        return {"ok": False, "error": response["error"]}
    result = response.get("result") or {}
    texts = [item.get("text", "") for item in result.get("content", [])
             if isinstance(item, dict) and item.get("type") == "text"]
    text = "\n".join(texts)
    payload: dict[str, Any] = {"ok": not bool(result.get("isError")),
                               "is_error": bool(result.get("isError")), "text": text}
    if not payload["is_error"]:
        try:
            payload["data"] = json.loads(text)
        except ValueError:
            pass
    return payload


class Gateway:
    def __init__(self, client: McpStdioClient, token: str, allow_write: bool = False,
                 extra_tools: set[str] | None = None):
        self.client, self.token, self.allow_write = client, token, allow_write
        self.extra_tools = set(extra_tools or ())

    def allowed(self, name: str) -> bool:
        return self.allow_write or read_only(name) or name in self.extra_tools


def game_process_running() -> bool:
    try:
        cp = subprocess.run(["tasklist", "/FI", "IMAGENAME eq stellaris.exe", "/FO", "CSV", "/NH"],
                            capture_output=True, text=True, timeout=10,
                            encoding="utf-8", errors="replace")
        return "stellaris.exe" in (cp.stdout or "").lower()
    except (OSError, subprocess.SubprocessError):
        return False


def pipe_connected() -> bool:
    try:
        return "stellaris_mcp_bridge" in os.listdir(r"\\.\pipe")
    except OSError:
        return False


def _game_status(gateway: Gateway) -> dict[str, Any]:
    try:
        payload = result_payload(gateway.client.call("stellaris_get_status", {}))
    except McpError as exc:
        return {"ok": False, "error": str(exc)}
    if payload.get("ok") and isinstance(payload.get("data"), dict):
        return {"ok": True, "data": payload["data"], "text": payload.get("text", "")}
    return {"ok": False, "error": "named_pipe_unavailable",
            "text": str(payload.get("text") or "")[:600]}


def start_game(gateway: Gateway, timeout: float = 180.0) -> dict[str, Any]:
    """自己开：只有不在跑时用 stl launch 拉起，等 pipe+main_menu。"""
    if pipe_connected():
        st = _game_status(gateway)
        return {"ok": True, "already_running": True,
                "screen": (st.get("data") or {}).get("screen")}
    if game_process_running():
        return {"ok": False, "error": "game_running_without_bridge",
                "hint": "游戏在跑但没有命名管道；多半不是 stl launch 启的。先存盘退出再试。"}
    if not Path(DEFAULT_STL).exists():
        return {"ok": False, "error": "stl_missing"}
    try:
        proc = subprocess.Popen(
            [DEFAULT_STL, "launch", "--timeout", str(max(30, int(timeout)))],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        return {"ok": False, "error": "stl_launch_failed", "detail": type(exc).__name__}
    started_at = time.monotonic()
    deadline = started_at + timeout
    while time.monotonic() < deadline:
        if pipe_connected():
            break
        if proc.poll() is not None and proc.returncode not in (0, None) and not pipe_connected():
            return {"ok": False, "error": "stl_launch_failed", "returncode": proc.returncode}
        time.sleep(1.0)
    else:
        return {"ok": False, "error": "start_timeout", "seconds": int(timeout)}
    # 管道已通，等 get_status 能读到（stl launch 可能停在 loading）
    status_deadline = time.monotonic() + 60.0
    st: dict[str, Any] = {}
    while time.monotonic() < status_deadline:
        st = _game_status(gateway)
        screen = (st.get("data") or {}).get("screen")
        if st.get("ok") and screen not in (None, "", "unknown", "loading"):
            break
        time.sleep(2.0)
    return {"ok": True, "started": True,
            "screen": (st.get("data") or {}).get("screen"),
            "waited_seconds": round(time.monotonic() - started_at, 1)}


def stop_game(gateway: Gateway) -> dict[str, Any]:
    """自己关：在游戏里先存档→回主菜单→关闭 stellaris.exe；没开就 already_stopped。"""
    if not pipe_connected() and not game_process_running():
        return {"ok": True, "stopped": True, "already_stopped": True}
    if not pipe_connected():
        return {"ok": False, "error": "game_running_without_bridge",
                "hint": "游戏在跑但没有命名管道；不硬关，先存盘处理。"}
    st = _game_status(gateway)
    if not st.get("ok"):
        return {"ok": False, "error": "status_failed", "detail": st.get("error")}
    data = st.get("data") or {}
    saved_name = ""
    if data.get("in_game"):
        saved_name = "auto_close_" + time.strftime("%Y%m%d_%H%M%S", time.localtime())
        try:
            sd = result_payload(gateway.client.call("stellaris_save_game", {"name": saved_name}))
        except McpError as exc:
            return {"ok": False, "error": "save_failed", "detail": str(exc)}
        if not sd.get("ok"):
            return {"ok": False, "error": "save_failed",
                    "text": str(sd.get("text") or "")[:500]}
        try:
            ex = result_payload(gateway.client.call("stellaris_exit_to_main_menu", {"wait": True}))
        except McpError as exc:
            return {"ok": False, "error": "exit_to_main_menu_failed", "detail": str(exc)}
        if not ex.get("ok"):
            return {"ok": False, "error": "exit_to_main_menu_failed",
                    "text": str(ex.get("text") or "")[:500]}
    if game_process_running():
        try:
            subprocess.run(["taskkill", "/IM", GAME_PROCESS, "/F"], capture_output=True,
                           timeout=20)
        except (OSError, subprocess.SubprocessError) as exc:
            return {"ok": False, "error": "stop_failed", "detail": type(exc).__name__}
        for _ in range(20):
            if not game_process_running():
                break
            time.sleep(0.5)
        if game_process_running():
            return {"ok": False, "error": "stop_timeout"}
    return {"ok": True, "stopped": True, "saved": bool(saved_name), "saved_name": saved_name}


def take_screenshot(timeout: float = 30.0) -> dict[str, Any]:
    """Capture only the Stellaris client area; returns PNG base64 (token-gated caller)."""
    import tempfile

    pwsh = Path(os.environ.get("SystemRoot", r"C:\Windows")) / (
        r"System32\WindowsPowerShell\v1.0\powershell.exe")
    with tempfile.TemporaryDirectory(prefix="stellaris-shot-") as td:
        out = Path(td) / "shot.png"
        try:
            cp = subprocess.run(
                [str(pwsh), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                 "-File", str(SHOT_SCRIPT), "-Output", str(out)],
                capture_output=True, text=True, timeout=timeout, cwd=str(SHOT_SCRIPT.parent),
                encoding="utf-8", errors="replace",
            )
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": "screenshot_timeout"}
        lines = [x.strip() for x in (cp.stdout or "").splitlines() if x.strip()]
        info: dict[str, Any] = {}
        if lines:
            try:
                info = json.loads(lines[-1])
            except ValueError:
                info = {}
        if not out.exists() or out.stat().st_size == 0:
            return {"ok": False, "error": str(info.get("error") or "window_not_found")[:200]}
        data = out.read_bytes()
        if len(data) > 16 * 1024 * 1024:
            return {"ok": False, "error": "screenshot_too_large"}
        if data[:8] != b"\x89PNG\r\n\x1a\n":
            return {"ok": False, "error": "bad_screenshot_format"}
        return {"ok": True, "png_b64": base64.b64encode(data).decode("ascii"),
                "bytes": len(data), "width": info.get("width"), "height": info.get("height")}


def make_handler(gateway: Gateway):
    class Handler(BaseHTTPRequestHandler):
        server_version = "StellarisGateway/0.1"

        def log_message(self, fmt, *args):
            return

        def _send(self, code: int, obj: dict[str, Any]) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _authed(self) -> bool:
            header = self.headers.get("Authorization", "")
            if not gateway.token or header != "Bearer " + gateway.token:
                self._send(401, {"ok": False, "error": "unauthorized"})
                return False
            return True

        def do_GET(self):
            if self.path == "/health":
                self._send(200, {"ok": True, "service": "stellaris-http-gateway",
                                 "mode": "write" if gateway.allow_write else
                                         ("read_only+extra" if gateway.extra_tools else "read_only"),
                                 "extra_tool_count": len(gateway.extra_tools),
                                 "tool_count": len(gateway.client.tools())})
                return
            if not self._authed():
                return
            if self.path == "/v1/tools":
                self._send(200, {"ok": True, "tools": [{"name": t.get("name"),
                                                           "description": t.get("description", "")}
                                                          for t in gateway.client.tools()]})
                return
            if self.path == "/v1/status":
                self._call("stellaris_get_status", {})
                return
            self._send(404, {"ok": False, "error": "not_found"})

        def do_POST(self):
            if not self._authed():
                return
            if self.path == "/v1/control":
                if not gateway.allow_write:
                    self._send(403, {"ok": False, "error": "control_requires_write"})
                    return
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                    if length > 16_000:
                        raise ValueError("body_too_large")
                    body = json.loads(self.rfile.read(length).decode("utf-8"))
                    if not isinstance(body, dict):
                        raise ValueError("bad_json")
                    action = str(body.get("action") or "").strip().lower()
                except (ValueError, UnicodeError):
                    self._send(400, {"ok": False, "error": "bad_request"})
                    return
                if action == "start":
                    result = start_game(gateway)
                    self._send(200 if result.get("ok") else 503, result)
                    return
                if action == "stop":
                    result = stop_game(gateway)
                    self._send(200 if result.get("ok") else 503, result)
                    return
                self._send(400, {"ok": False, "error": "unknown_action"})
                return
            if self.path == "/v1/shot":
                result = take_screenshot()
                self._send(200 if result.get("ok") else 503, result)
                return
            if self.path != "/v1/call":
                self._send(404, {"ok": False, "error": "not_found"})
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if length > 1_000_000:
                    raise ValueError("body_too_large")
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                if not isinstance(body, dict):
                    raise ValueError("bad_json")
                name = str(body.get("name") or "")
                arguments = body.get("arguments") or {}
                if not isinstance(arguments, dict):
                    raise ValueError("bad_arguments")
            except (ValueError, UnicodeError):
                self._send(400, {"ok": False, "error": "bad_request"})
                return
            if not gateway.allowed(name):
                self._send(403, {"ok": False, "error": "tool_not_allowed", "name": name})
                return
            self._call(name, arguments)

        def _call(self, name: str, arguments: dict[str, Any]) -> None:
            if name not in {t.get("name") for t in gateway.client.tools()}:
                self._send(404, {"ok": False, "error": "unknown_tool", "name": name})
                return
            try:
                response = gateway.client.call(name, arguments)
            except McpError as exc:
                self._send(502, {"ok": False, "error": str(exc)})
                return
            self._send(200, result_payload(response))

    return Handler


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18999)
    parser.add_argument("--node", default=DEFAULT_NODE)
    parser.add_argument("--server", default=DEFAULT_MCP)
    parser.add_argument("--allow-write", action="store_true",
                        help="已显式批准时才允许非只读工具；默认拒绝")
    parser.add_argument("--allow-tool", action="append", default=[],
                        help="精确放行的非只读工具名，可重复；默认仍只读")
    args = parser.parse_args()
    token = __import__("os").environ.get("STELLARIS_BRIDGE_TOKEN", "")
    if not token:
        print("STELLARIS_BRIDGE_TOKEN is required", file=sys.stderr)
        return 2
    client = McpStdioClient(args.node, args.server)
    client.start()
    gateway = Gateway(client, token, args.allow_write, set(args.allow_tool))
    handler = make_handler(gateway)
    server = ThreadingHTTPServer((args.host, args.port), handler)
    server.daemon_threads = True
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
