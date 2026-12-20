"""v0.23 一键按人设模拟适配：生成收入/预算草稿 → 预览 → 修改 → 应用 → 撤销。

只有管理员（现有 admin bearer）可调；草稿不会自动覆盖生产 world_state。
人设原文只用于本次 host 模型提示词，不写入草稿/审计（只存 chars 与 sha256 前12位指纹）。
"""
from __future__ import annotations

import asyncio
import copy
from contextlib import suppress
import hashlib
import json
from pathlib import Path
import time
from typing import Any

from maimai_daily.host_adapter import host_generate
from maimai_daily.income_sources import normalize_income_source
from maimai_daily.summary import model_response_text

DRAFT_FILE = "persona_fit_draft.json"
UNDO_FILE = "persona_fit_undo.json"
AUDIT_FILE = "persona_fit_audit.json"


def _path(plugin: Any, name: str) -> Path:
    return Path(plugin._data_dir()) / name


def _read(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path: Path, payload: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _audit(plugin: Any, action: str, detail: dict[str, Any]) -> None:
    path = _path(plugin, AUDIT_FILE)
    rows = _read(path, [])
    if not isinstance(rows, list):
        rows = []
    rows.append({"ts": time.time(), "action": action, **detail})
    _write(path, rows[-100:])


def _fallback_sources(now: float) -> list[dict[str, Any]]:
    """模型/人设读取失败时的默认大学生模板；还需经过 normalize 校验。"""
    return [
        {"id": "family_allowance", "name": "家里给的生活费", "kind": "allowance",
         "frequency": "monthly", "amount_min": 1200, "amount_max": 1800,
         "success_chance": 1.0, "requirements": {},
         "note": "稳定底：吃饭和固定开销；按实际人设可在草稿里改。"},
        {"id": "campus_part_time", "name": "校园兼职", "kind": "part_time",
         "frequency": "weekly", "amount_min": 60, "amount_max": 120,
         "duration_minutes": 120, "energy_cost": 0.12, "success_chance": 0.85,
         "cooldown_hours": 48, "requirements": {"min_energy": 0.25},
         "note": "花时间/精力，有概率没排上；不是稳定收入。"},
        {"id": "semester_scholarship", "name": "学期奖学金", "kind": "scholarship",
         "frequency": "semester", "amount_min": 500, "amount_max": 2000,
         "success_chance": 0.15, "requirements": {"min_health": 0.4},
         "note": "条件性：成绩/综合表现（软模拟，非必然到账）。"},
        {"id": "campus_contest", "name": "校园创意大赛", "kind": "contest",
         "frequency": "once", "amount_min": 200, "amount_max": 1000,
         "success_chance": 0.2, "deadline_at": now + 90 * 86400,
         "note": "一次性、有截止；没获奖也留下尝试经历。"},
    ]


def _prompt(profile: str, now: float) -> list[dict[str, str]]:
    system = ("你是生活线软模拟的数值设计助手。只输出一个 JSON 对象，不要 Markdown、不要解释。"
              "内容必须遵守：amount_min/amount_max 0~5000；duration_minutes 0~480；"
              "energy_cost 0~0.5；success_chance 0~1；requirements 仅 min_energy/max_stress/"
              "min_health/min_satiety(0~1)；kind 仅 allowance/part_time/job/scholarship/contest；"
              "frequency 仅 once/daily/weekly/monthly/semester。"
              "必须有一条无门槛月生活费等保底，不能把角色写死；不要生成真实银行/投资/借款。")
    user = ("请按下面的人设摘要，生成 income_sources（数组，1~8 条）和一个预算说明 budget（对象）："
            "生活费为稳定底，兼职/工作/奖学金/大赛是条件性额外收入。"
            "每条含 id/name/kind/frequency/amount_min/amount_max/success_chance/requirements/note；"
            "可带 duration_minutes/energy_cost/cooldown_hours/deadline_at(Unix秒)。\n"
            "人设摘要（只用于本次草稿，不要复述原文）：\n" + profile + "\n当前时间戳: " + str(now))
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _extract_json(text: str) -> dict[str, Any]:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no_json_object")
    obj = json.loads(text[start:end + 1])
    if not isinstance(obj, dict):
        raise ValueError("json_not_object")
    return obj


def _normalize_sources(raw_list: Any, now: float) -> tuple[list[dict[str, Any]], list[str]]:
    sources: list[dict[str, Any]] = []
    warnings: list[str] = []
    seen: set[str] = set()
    if not isinstance(raw_list, list):
        return [], ["income_sources 不是数组"]
    for i, raw in enumerate(raw_list[:10]):
        try:
            src = normalize_income_source(raw, now)
        except ValueError as exc:
            warnings.append("source[%d] 无效：%s" % (i, exc))
            continue
        if src["id"] in seen:
            warnings.append("重复 id 已跳过：%s" % src["id"])
            continue
        seen.add(src["id"])
        sources.append(src)
    return sources, warnings


def _as_draft(raw: dict[str, Any], now: float) -> dict[str, Any]:
    sources, warns = _normalize_sources(raw.get("income_sources"), now)
    warnings = [str(x)[:200] for x in (raw.get("warnings") or []) if isinstance(x, str)][:20]
    warnings.extend(warns[:30])
    return {"version": 1, "id": str(raw.get("id") or ("pf-%d" % int(now)))[:64],
            "created_at": raw.get("created_at") or now, "updated_at": now,
            "status": str(raw.get("status") or "draft"),
            "origin": str(raw.get("origin") or "fallback")[:40],
            "persona_meta": raw.get("persona_meta") if isinstance(raw.get("persona_meta"), dict) else {},
            "income_sources": sources, "budget": raw.get("budget") if isinstance(raw.get("budget"), dict) else {},
            "warnings": warnings}


async def _persona_meta(plugin: Any) -> tuple[str, dict[str, Any]]:
    try:
        current = await plugin.ctx.personality.get_current()
    except (AttributeError, TypeError, ValueError, RuntimeError, OSError, KeyError):
        current = None
    if not current:
        return "", {"chars": 0, "fingerprint": "none", "available": False}
    if isinstance(current, str):
        text = current
    else:
        try:
            text = json.dumps(current, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError):
            text = str(current)
    text = text[:2000]
    return text, {"chars": len(text), "available": True,
                  "fingerprint": hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]}


async def _generate_draft(plugin: Any, force_fallback: bool = False) -> dict[str, Any]:
    now = time.time()
    profile, meta = await _persona_meta(plugin)
    origin = "fallback"
    warnings: list[str] = []
    raw_obj: dict[str, Any] | None = None
    if not force_fallback and meta["available"]:
        with suppress(Exception):
            result = await host_generate(plugin.ctx, plugin.config, _prompt(profile, now),
                                         temperature=0.3, max_tokens=1400)
            raw_obj = _extract_json(model_response_text(result))
            origin = "model"
        if raw_obj is None:
            warnings.append("模型不可用或草稿无效，自动降级为默认大学生模板。")
    else:
        warnings.append("无可用人设文本或模型，使用默认大学生模板。")
    if raw_obj is None:
        raw_obj = {"income_sources": _fallback_sources(now),
                   "budget": {"note": "默认大学生模板：按月生活费 + 条件性兼职/奖助/大赛。"}}
    draft = _as_draft({**raw_obj, "origin": origin, "persona_meta": meta,
                       "warnings": warnings}, now)
    if not draft["income_sources"]:
        draft["income_sources"], more = _normalize_sources(_fallback_sources(now), now)
        draft["warnings"].extend([x for x in more[:10]])
        draft["origin"] = "fallback"
    return draft


def _run_generate(plugin: Any) -> dict[str, Any]:
    loop = getattr(plugin, "_loop", None)
    if loop is None or loop.is_closed():
        raise RuntimeError("no_event_loop")
    future = asyncio.run_coroutine_threadsafe(_generate_draft(plugin), loop)
    draft = future.result(timeout=85)
    _write(_path(plugin, DRAFT_FILE), draft)
    _audit(plugin, "generate", {"origin": draft.get("origin"),
                                "count": len(draft.get("income_sources") or []),
                                "persona_fp": draft.get("persona_meta", {}).get("fingerprint")})
    return {"draft": draft}


def get_draft(plugin: Any) -> dict[str, Any]:
    draft = _read(_path(plugin, DRAFT_FILE), None)
    if not isinstance(draft, dict):
        return {"draft": None, "hint": "还没有草稿；先点『按人设生成草稿』。"}
    return {"draft": draft}


def save_draft(plugin: Any, payload: dict[str, Any]) -> dict[str, Any]:
    raw = payload.get("draft")
    if not isinstance(raw, dict):
        raise ValueError("bad_draft")
    draft = _as_draft(raw, time.time())
    if not draft["income_sources"]:
        raise ValueError("no_valid_income_sources")
    draft["status"] = "draft"
    _write(_path(plugin, DRAFT_FILE), draft)
    return {"draft": draft}


def apply_draft(plugin: Any) -> dict[str, Any]:
    draft = _read(_path(plugin, DRAFT_FILE), None)
    if not isinstance(draft, dict):
        raise ValueError("no_draft")
    now = time.time()
    sources, warns = _normalize_sources(draft.get("income_sources"), now)
    if not sources:
        raise ValueError("no_valid_income_sources")
    world_path = Path(plugin._data_dir()) / "world_state.json"
    data = _read(world_path, None)
    if not isinstance(data, dict):
        raise ValueError("world_state_missing")
    previous = copy.deepcopy(data.get("income_sources") or {})
    _write(_path(plugin, UNDO_FILE), {"ts": now, "previous": previous})
    data["income_sources"] = {s["id"]: s for s in sources}
    tmp = world_path.with_suffix(world_path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(world_path)
    draft.update({"status": "applied", "applied_at": now, "warnings": warns[:30]})
    _write(_path(plugin, DRAFT_FILE), draft)
    _audit(plugin, "apply", {"count": len(sources), "ids": [s["id"] for s in sources]})
    return {"applied": True, "count": len(sources), "draft": draft}


def undo_draft(plugin: Any) -> dict[str, Any]:
    undo = _read(_path(plugin, UNDO_FILE), None)
    if not isinstance(undo, dict):
        raise ValueError("nothing_to_undo")
    world_path = Path(plugin._data_dir()) / "world_state.json"
    data = _read(world_path, None)
    if not isinstance(data, dict):
        raise ValueError("world_state_missing")
    data["income_sources"] = undo.get("previous") or {}
    tmp = world_path.with_suffix(world_path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(world_path)
    _audit(plugin, "undo", {"count": len(data["income_sources"])})
    return {"restored": True, "count": len(data["income_sources"])}


def admin_op(plugin: Any, op: str, payload: dict[str, Any]) -> dict[str, Any]:
    """挂到既有 admin maintenance 通道；op 前缀 personafit_。"""
    if op == "personafit_generate":
        return _run_generate(plugin)
    if op == "personafit_get":
        return get_draft(plugin)
    if op == "personafit_save":
        return save_draft(plugin, payload)
    if op == "personafit_apply":
        return apply_draft(plugin)
    if op == "personafit_undo":
        return undo_draft(plugin)
    if op.startswith("guardian_"):
        from maimai_daily.guardian import admin_op as guardian_admin_op
        return guardian_admin_op(plugin, op, payload)
    raise ValueError("unknown_op")
