"""只读本机后台：基于 status() + world.snapshot() 的仪表盘与 Bearer 鉴权 HTTP 服务。"""
from __future__ import annotations

import hmac
import hashlib
import ipaddress
import json
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading
import time
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from maimai_daily.world import WorldStore
from maimai_daily.sync_lock import STATE_LOCK
from maimai_daily.observation_tables import build_observation_tables
from maimai_daily.metric_history import HISTORY_NAME, chart_history
from maimai_daily.observer_ui import OBSERVER_HTML, admin_dashboard_html
from maimai_daily.feelings import describe_feelings
from maimai_daily.world_map import map_data
from maimai_daily.lifeprivacy import visible_life_status
from maimai_daily.runtime_health import runtime_health_report


OBSERVER_PATHS = ("/observer", "/observer/", "/api/observer/snapshot",
                  "/api/observer/metrics-history", "/api/v1/status")


def _norm_ip(value: str) -> str:
    raw = str(value or "").strip()
    try:
        parsed = ipaddress.ip_address(raw)
        if getattr(parsed, "ipv4_mapped", None) is not None:
            return str(parsed.ipv4_mapped)
        return str(parsed)
    except ValueError:
        return raw


def _manifest_version() -> str:
    try:
        path = Path(__file__).resolve().parent.parent / "_manifest.json"
        return str(json.loads(path.read_text(encoding="utf-8")).get("version") or "unknown")
    except (OSError, ValueError, TypeError):
        return "unknown"


def _scene_details(store: WorldStore) -> dict[str, dict[str, Any]]:
    """观察层用的场景/物品详细目录；只读快照，供页面逐层点开。"""
    plants_by_scene: dict[str, list[dict[str, Any]]] = {}
    for pid, plant in store.data.get("plants", {}).items():
        plants_by_scene.setdefault(str(plant.get("location") or ""), []).append({
            "id": pid, "name": plant.get("name", pid), "species": plant.get("species", ""),
            "stage_percent": round(float(plant.get("stage", 0.0)) * 100),
            "water_percent": round(float(plant.get("water", 0.0)) * 100)})
    details: dict[str, dict[str, Any]] = {}
    for sid, scene in store.data["scenes"].items():
        objects = []
        for oid, obj in scene.get("objects", {}).items():
            contents = [{"id": c.get("id", ""), "name": c.get("name", ""),
                         "type": c.get("type", ""), "qty": c.get("qty", 1),
                         "attrs": c.get("attrs") or {}} for c in obj.get("contents", [])]
            objects.append({"id": oid, "name": obj.get("name", oid),
                            "type": obj.get("type", "object"), "hint": obj.get("hint", ""),
                            "detail": obj.get("detail", ""), "capacity": obj.get("capacity", 0),
                            "attrs": obj.get("attrs") or {}, "contents": contents})
        details[sid] = {"id": sid, "name": scene.get("name", sid),
                        "kind": scene.get("kind", "room"), "tier": scene.get("tier", ""),
                        "floor": scene.get("floor"), "floor_label": scene.get("floor_label", ""),
                        "exposure": scene.get("exposure", "indoor"), "path": store.location_path(sid),
                        "hint": scene.get("hint", ""), "objects": objects,
                        "services": list(scene.get("services", {}).values()),
                        "plants": plants_by_scene.get(sid, [])}
    return details


def build_dashboard(svc: Any, store: WorldStore, now: float, month: int,
                    hour: int, timezone: str = "",
                    data_dir: str | Path | None = None) -> dict[str, Any]:
    status = svc.status()
    world = store.snapshot(now, month, hour, svc.engine.state)
    scenes = []
    for sid, scene in store.data["scenes"].items():
               scenes.append({"id": sid, "name": scene.get("name", sid),
                       "kind": scene.get("kind", "room"), "parent_id": scene.get("parent_id"),
                       "tier": scene.get("tier", ""), "floor": scene.get("floor"),
                       "floor_label": scene.get("floor_label", ""),
                       "exposure": scene.get("exposure", "indoor"),
                       "objects": len(scene.get("objects", {})),
                       "path": store.location_path(sid),
                       "current": sid == world.get("location_id")})
    avatar = store.avatar_status()
    inventory = {"worn": [{"name": w.get("name"), "slot": w.get("slot"),
                            "layer": w.get("layer"),
                            "wetness": w.get("attrs", {}).get("wetness", 0)}
                           for w in avatar.get("worn", [])],
                 "bag": (avatar.get("bag") or {}).get("name") if avatar.get("bag") else None,
                 "pockets": len(avatar.get("pockets", [])),
                 "accessories": {k: v.get("name") for k, v in avatar.get("accessories", {}).items()}}
    buf = svc.engine.state.day_buffer
    notes = [str(x.get("text", "")) for x in buf[-10:]]
    feelings = describe_feelings(status, {
        "hygiene": avatar.get("hygiene"), "comfort": avatar.get("comfort"),
        "body_temp_c": avatar.get("body_temp_c"),
        "ambient_temp_c": world.get("ambient_temp_c"), "now": now,
        "environment": world.get("environment")})
    current_id = str(world.get("location_id") or "")
    state = getattr(getattr(svc, "engine", None), "state", None)
    money = getattr(state, "money", None)
    history_dir = getattr(svc, "dir", None)
    try:
        metrics_history = (chart_history(Path(history_dir) / HISTORY_NAME, now)
                           if history_dir else {"available": False, "hours": 24, "count": 0,
                                                "fields": [], "samples": [], "latest": {}})
    except (OSError, ValueError, TypeError):
        metrics_history = {"available": False, "hours": 24, "count": 0,
                           "fields": [], "samples": [], "latest": {}}
    dash = {"generated_at": now, "timezone": timezone, "status": status,
            "world": world, "scenes": scenes, "scene_details": _scene_details(store),
            "inventory": inventory, "health": store.health_summary(),
            "medical": store.medical_summary(now), "recent_notes": notes,
            "feelings": feelings, "sensory": world.get("sensory") or {},
            "map": map_data(store, current_id),
            "metrics_history": metrics_history,
            "tables": build_observation_tables(store, world, now,
                                                money=float(money) if money is not None else None,
                                                state=state, timezone=timezone)}
    if data_dir is not None:
        try:
            dash["runtime"] = runtime_health_report(data_dir, now)
        except (OSError, ValueError, TypeError, KeyError):
            dash["runtime"] = {"state": "unknown", "alerts": [], "checked_at": now}
    return dash


class AdminServer:
    def __init__(self, host: str, port: int, token: str,
                 snapshot: Callable[[], dict[str, Any]],
                 config_center: Any | None = None, ai_token: str = "",
                 ai_write: bool = False,
                 maintenance: Callable[[str, dict], dict[str, Any]] | None = None,
                 observer_public: bool = False,
                 set_observer_public: Callable[[bool], None] | None = None,
                 metrics_history_provider: Callable[..., dict[str, Any]] | None = None,
                 observer_block_ips: list[str] | None = None,
                 observer_host_key: str = ""):
        self.host = host
        self.port = int(port)
        self._token = token
        self._snapshot = snapshot
        self._config_center = config_center
        self._ai_token = ai_token
        self._ai_write = bool(ai_write)
        self._maintenance = maintenance
        self.observer_public = bool(observer_public)
        self._set_observer_public = set_observer_public
        self._metrics_history_provider = metrics_history_provider
        self.observer_block_ips = {_norm_ip(x) for x in (observer_block_ips or [])
                                   if str(x).strip()}
        self.observer_host_key = str(observer_host_key or "")
        self._events: list[dict[str, Any]] = []
        self._maintenance_idem: dict[str, tuple[str, Any]] = {}
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> dict[str, Any]:
        if self._httpd is not None:
            return {"host": self.host, "port": self.port}

        self._httpd = ThreadingHTTPServer((self.host, self.port), _AdminHandler)
        self._httpd.admin = self
        self.port = int(self._httpd.server_address[1])
        self._thread = threading.Thread(target=self._httpd.serve_forever,
                                        name="life-admin", daemon=True)
        self._thread.start()
        return {"host": self.host, "port": self.port}

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None

    def named_html(self, text: str) -> str:
        """观测窗/管理页的静态文案用运行时显示名（config_center 的 plugin.display_name）。"""
        cc = self._config_center
        name = str(getattr(getattr(getattr(cc, "config", None), "plugin", None),
                           "display_name", "") or "").strip()
        if name and name != "麦麦":
            return text.replace("麦麦", escape(name))
        return text


class _AdminHandler(BaseHTTPRequestHandler):
    @property
    def admin(self) -> Any:
        return self.server.admin  # type: ignore[attr-defined]
    def log_message(self, _fmt: str, *_args: Any) -> None:
        return

    def _send(self, code: int, body: bytes, ctype: str,
              extra_headers: dict[str, str] | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'unsafe-inline'; "
                         "style-src 'unsafe-inline'; connect-src 'self'; "
                         "frame-ancestors 'none'; base-uri 'none'")
        for name, value in (extra_headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, payload: Any) -> None:
        self._send(code, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _authorized(self) -> bool:
        token = str(getattr(self.admin, "_token", "") or "")
        if not token:
            return False
        given = self.headers.get("Authorization", "")
        return hmac.compare_digest(given.encode("utf-8"), ("Bearer " + token).encode("utf-8"))

    def _ai_role(self) -> str:
        given = self.headers.get("Authorization", "")
        token = str(getattr(self.admin, "_token", "") or "")
        if token and hmac.compare_digest(given.encode("utf-8"),
                                         ("Bearer " + token).encode("utf-8")):
            return "admin"
        if self.admin._ai_token and hmac.compare_digest(
                given.encode("utf-8"), ("Bearer " + self.admin._ai_token).encode("utf-8")):
            return "ai"
        return ""

    def _observer_allowed(self) -> bool:
        return bool(self.admin.observer_public or self._authorized())

    def _host_cookie_value(self) -> str:
        key = self.admin.observer_host_key
        return hashlib.sha256(("observer-host:" + key).encode()).hexdigest() if key else ""

    def _host_cookie_ok(self) -> bool:
        expected = self._host_cookie_value()
        if not expected:
            return False
        for part in self.headers.get("Cookie", "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == "maimai_daily_host" and hmac.compare_digest(value, expected):
                return True
        return False

    def _observer_client_ip(self) -> str:
        peer = (self.client_address[0] if self.client_address else "")
        if peer in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            return _norm_ip((self.headers.get("X-Real-IP") or "").strip() or peer)
        return _norm_ip(peer)

    def _observer_gate(self, path: str) -> bool:
        """Return True after sending an unlock redirect / fake-stop redirect."""
        key = self.admin.observer_host_key
        if key:
            given = (parse_qs(urlparse(self.path).query).get("host_key") or [""])[0]
            if given and hmac.compare_digest(given.encode("utf-8"), key.encode("utf-8")):
                cookie = ("maimai_daily_host=" + self._host_cookie_value()
                          + "; Path=/; Max-Age=31536000; HttpOnly; SameSite=Lax")
                self._send(303, b"", "text/plain; charset=utf-8",
                           {"Location": path, "Set-Cookie": cookie})
                return True
        if (self._observer_client_ip() in self.admin.observer_block_ips
                and not self._host_cookie_ok() and not self._authorized()):
            self._send(302, b"", "text/plain; charset=utf-8",
                       {"Location": "/observer-stopped.html"})
            return True
        return False

    def _body(self) -> bytes:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ValueError("bad_length")
        if length < 0 or length > 65536:
            raise ValueError("body_too_large")
        return self.rfile.read(length)

    def _history_json(self, query: dict[str, list[str]]) -> None:
        provider = self.admin._metrics_history_provider
        if provider is None:
            self._json(404, {"error": "metrics_history_unavailable"})
            return
        try:
            hours = float((query.get("hours") or ["24"])[0])
            group = str((query.get("group") or ["core"])[0])
            level = str((query.get("level") or ["standard"])[0])
            payload = provider(hours=hours, group=group, level=level)
        except (TypeError, ValueError, KeyError, OSError):
            self._json(400, {"error": "bad_metrics_history_query"})
            return
        self._json(200, payload)

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send(200, self.admin.named_html(DASHBOARD_HTML).encode("utf-8"),
                       "text/html; charset=utf-8")
            return
        if path == "/api/health":
            self._json(200, {"ok": True})
            return
        if path == "/api/v1/status":
            if self._observer_gate(path):
                return
            query = parse_qs(urlparse(self.path).query)
            if str((query.get("version") or ["1"])[0]) not in ("1", ""):
                self._json(400, {"error": "unsupported_api_version"})
                return
            if not (self._authorized() or self._observer_allowed()):
                self._json(401, {"error": "unauthorized"})
                return
            try:
                with STATE_LOCK:
                    snap = self.admin._snapshot()
            except (OSError, ValueError, TypeError, KeyError, RuntimeError):
                self._json(500, {"error": "snapshot_failed"})
                return
            world = snap.get("world") or {}
            self._json(200, {
                "api_version": 1, "readonly": True,
                "plugin_version": _manifest_version(),
                "generated_at": snap.get("generated_at"),
                "status": visible_life_status(snap.get("status") or {}),
                "world": {"name": world.get("name"), "exposure": world.get("exposure"),
                          "ambient_temp_c": world.get("ambient_temp_c"),
                          "environment": world.get("environment") or {}}})
            return
        if path in OBSERVER_PATHS and self._observer_gate(path):
            return
        if path in ("/observer", "/observer/"):
            if not self._observer_allowed():
                self._json(401, {"error": "observer_private"})
                return
            self._send(200, self.admin.named_html(OBSERVER_HTML).encode("utf-8"),
                       "text/html; charset=utf-8")
            return
        if path == "/api/observer/snapshot":
            if not self._observer_allowed():
                self._json(401, {"error": "observer_private"})
                return
            try:
                with STATE_LOCK:
                    payload = self.admin._snapshot()
            except (OSError, ValueError, TypeError, KeyError, RuntimeError):
                self._json(500, {"error": "snapshot_failed"})
                return
            self._json(200, payload)
            return
        if path == "/api/observer/metrics-history":
            if not self._observer_allowed():
                self._json(401, {"error": "observer_private"})
                return
            self._history_json(parse_qs(urlparse(self.path).query))
            return
        if path == "/api/snapshot":
            if not self._authorized():
                self._json(401, {"error": "unauthorized"})
                return
            try:
                with STATE_LOCK:
                    payload = self.admin._snapshot()
            except (OSError, ValueError, TypeError, KeyError, RuntimeError):
                self._json(500, {"error": "snapshot_failed"})
                return
            self._json(200, payload)
            return
        if path in ("/api/ai/status", "/api/ai/logs"):
            role = self._ai_role()
            if not role:
                self._json(401, {"error": "unauthorized"})
                return
            if path == "/api/ai/logs":
                self._json(200, {"role": role, "lines": self.admin._events[-50:]})
                return
            try:
                with STATE_LOCK:
                    snap = self.admin._snapshot()
            except (OSError, ValueError, TypeError, KeyError, RuntimeError):
                self._json(500, {"error": "snapshot_failed"})
                return
            self._json(200, {"role": role,
                             "can_write": role == "admin" or self.admin._ai_write,
                             "snapshot": snap, "events": self.admin._events[-20:]})
            return
        if path in ("/api/config", "/api/config/audit"):
            if not self._authorized():
                self._json(401, {"error": "unauthorized"})
                return
            cc = self.admin._config_center
            if cc is None:
                self._json(404, {"error": "no_config_center"})
                return
            if path == "/api/config":
                self._json(200, cc.snapshot())
            else:
                self._json(200, {"audit": cc.audit_tail()})
            return
        if path == "/api/admin/observer":
            if not self._authorized():
                self._json(401, {"error": "unauthorized"})
                return
            self._json(200, {"public": bool(self.admin.observer_public)})
            return
        self._json(404, {"error": "not_found"})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            raw_body = self._body()
        except ValueError:
            self._json(400, {"error": "bad_body"})
            return
        if path.startswith("/api/observer"):
            self._json(405, {"error": "observer_read_only"})
            return
        if path == "/api/admin/observer":
            if not self._authorized():
                self._json(401, {"error": "unauthorized"})
                return
            try:
                data = json.loads(raw_body.decode("utf-8") or "{}")
                if not isinstance(data, dict) or type(data.get("public")) is not bool:
                    raise ValueError("bad_public")
                if self.admin._set_observer_public is not None:
                    self.admin._set_observer_public(data["public"])
                self.admin.observer_public = data["public"]
            except (ValueError, TypeError):
                self._json(400, {"error": "bad_public"})
                return
            except OSError:
                self._json(500, {"error": "observer_setting_save_failed"})
                return
            event = {"ts": time.time(), "role": "admin", "op": "observer_public",
                     "public": data["public"]}
            self.admin._events.append(event)
            self.admin._events = self.admin._events[-100:]
            self._json(200, {"ok": True, "public": data["public"]})
            return
        if path == "/api/ai/maintenance":
            role = self._ai_role()
            if not role:
                self._json(401, {"error": "unauthorized"})
                return
            if role == "ai" and not self.admin._ai_write:
                self._json(403, {"error": "read_only"})
                return
            if self.admin._maintenance is None:
                self._json(503, {"error": "maintenance_unavailable"})
                return
            try:
                raw = raw_body
                data = json.loads(raw.decode("utf-8") or "{}")
                if not isinstance(data, dict):
                    raise ValueError("bad_json_body")
                op = str(data.get("op") or "")
                payload = data.get("payload") or {}
                if not isinstance(payload, dict):
                    raise ValueError("bad_payload")
                request_id = str(data.get("request_id") or "").strip()[:120]
                idem_key = change_hash = ""
                if request_id:
                    idem_key = hashlib.sha256(request_id.encode("utf-8")).hexdigest()[:40]
                    change_hash = hashlib.sha256(json.dumps(
                        {"op": op, "payload": payload}, sort_keys=True,
                        ensure_ascii=False).encode("utf-8")).hexdigest()[:40]
                    old = self.admin._maintenance_idem.get(idem_key)
                    if old is not None:
                        if old[0] != change_hash:
                            self._json(409, {"error": "idempotency_conflict"})
                            return
                        self._json(200, {"ok": True, "role": role, "result": old[1],
                                         "replayed": True})
                        return
                with STATE_LOCK:
                    result = self.admin._maintenance(op, payload)
                if idem_key:
                    self.admin._maintenance_idem[idem_key] = (change_hash, result)
                    if len(self.admin._maintenance_idem) > 100:
                        self.admin._maintenance_idem.pop(next(iter(
                            self.admin._maintenance_idem)))
            except (ValueError, TypeError, KeyError) as exc:
                self._json(400, {"error": str(exc)})
                return
            except (OSError, RuntimeError):
                self._json(500, {"error": "maintenance_failed"})
                return
            event = {"ts": time.time(), "role": role, "op": op, "ok": True}
            self.admin._events.append(event)
            self.admin._events = self.admin._events[-100:]
            self._json(200, {"ok": True, "role": role, "result": result})
            return
        if not path.startswith("/api/config/"):
            self._json(404, {"error": "not_found"})
            return
        if not self._authorized():
            self._json(401, {"error": "unauthorized"})
            return
        cc = self.admin._config_center
        if cc is None:
            self._json(404, {"error": "no_config_center"})
            return
        try:
            raw = raw_body
            data = json.loads(raw.decode("utf-8") or "{}")
            if not isinstance(data, dict):
                raise ValueError("bad_json_body")
            with STATE_LOCK:
                if path == "/api/config/preview":
                    result = cc.preview(data.get("changes") or {})
                elif path == "/api/config/apply":
                    result = cc.apply(data.get("changes") or {},
                                      str(data.get("reason") or ""),
                                      request_id=str(data.get("request_id") or ""))
                elif path == "/api/config/undo":
                    result = cc.undo(data.get("seq"))
                else:
                    self._json(404, {"error": "not_found"})
                    return
            self._json(200, result)
        except (ValueError, TypeError, KeyError) as exc:
            self._json(400, {"error": str(exc)})
        except (OSError, RuntimeError):
            self._json(500, {"error": "config_failed"})

    def _method_not_allowed(self) -> None:
        self._json(405, {"error": "method_not_allowed"})

    do_PUT = _method_not_allowed
    do_PATCH = _method_not_allowed
    do_DELETE = _method_not_allowed

DASHBOARD_HTML = admin_dashboard_html()
