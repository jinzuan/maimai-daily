"""v0.29 生理参数历史：10分钟一次的轻量 JSONL 快照，供 observer 真实曲线。"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

HISTORY_NAME = "metrics_history.jsonl"
CORE_FIELDS = ("energy", "mood", "stress", "social_battery", "satiety", "hydration",
               "bladder", "bowel", "health", "dehydration", "blood_glucose", "weight",
               "eye_strain", "digestive_comfort", "stomach_fullness")
HORMONE_FIELDS = ("dopamine", "noradrenaline", "adrenaline", "cortisol", "serotonin",
                  "oxytocin", "melatonin", "ghrelin", "leptin", "insulin", "endorphin")
BRAIN_FIELDS = ("prefrontal", "limbic", "reward", "memory", "visual", "language")
DEFAULT_HOURS = 24.0
MAX_HOURS = 336.0  # 14天保留期
LEVEL_LIMIT = {"simple": 3, "standard": 6, "detail": None}
GROUP_FIELDS = {
    "core": ("energy", "mood", "satiety", "hydration", "stress", "social_battery",
             "bladder", "bowel", "health", "dehydration", "digestive_comfort",
             "stomach_fullness", "eye_strain", "sleep_quality"),
    "needs": ("energy", "satiety", "hydration", "social_battery", "bladder", "bowel"),
    "emotion": ("mood", "stress"),
    "body": ("health", "dehydration", "sleep_quality", "digestive_comfort",
             "eye_strain", "stomach_fullness"),
    "hormones": ("h_cortisol", "h_melatonin", "h_insulin", "h_ghrelin", "h_leptin",
                 "h_dopamine", "h_serotonin", "h_oxytocin", "h_noradrenaline",
                 "h_adrenaline", "h_endorphin"),
    "brain": ("brain_prefrontal", "brain_limbic", "brain_reward", "brain_memory",
              "brain_visual", "brain_language"),
    "environment": ("env_freshness", "env_odor", "env_co2_load", "env_temp_load"),
    "thermo": ("env_core_temp_c", "env_air_speed_mps", "env_ach_effective",
               "env_window_open", "env_outdoor_temp_c", "env_outdoor_wind_kmh",
               "env_temp_c", "env_humidity"),
}
CHART_FIELDS = GROUP_FIELDS["core"][:6]


def _num(value: Any) -> float | None:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return round(f, 4) if math.isfinite(f) else None


def snapshot(state: Any, now: float, env: dict[str, Any] | None = None) -> dict[str, Any]:
    sleep = getattr(state, "sleep", None)
    activity = getattr(state, "activity", None)
    rec: dict[str, Any] = {"ts": float(now), "date": str(getattr(state, "date", "") or ""),
                           "sleep_stage": str(getattr(sleep, "stage", "") or ""),
                           "sleep_quality": _num(getattr(sleep, "quality", None)),
                           "activity_kind": str(getattr(activity, "kind", "") or "idle")}
    for name in CORE_FIELDS:
        rec[name] = _num(getattr(state, name, None))
    h = getattr(state, "hormones", None) or {}
    b = getattr(state, "brain_regions", None) or {}
    for name in HORMONE_FIELDS:
        rec["h_" + name] = _num(h.get(name)) if isinstance(h, dict) else None
    for name in BRAIN_FIELDS:
        rec["brain_" + name] = _num(b.get(name)) if isinstance(b, dict) else None
    if isinstance(env, dict):
        indoor = env.get("indoor") if isinstance(env.get("indoor"), dict) else env
        for key, source in (("env_temp_c", "temp_c"), ("env_humidity", "humidity"),
                            ("env_co2_ppm", "co2_ppm"), ("env_pm25_ug_m3", "pm25_ug_m3")):
            rec[key] = _num(indoor.get(source))
        fresh = env.get("freshness")
        if fresh is None:
            from maimai_daily.world_environment import air_freshness
            fresh = air_freshness(indoor)
        rec["env_freshness"] = _num(fresh)
        rec["env_odor"] = _num(env.get("odor"))
        rec["env_heat_w"] = _num(env.get("heat_w"))
        if rec.get("env_co2_ppm") is not None:
            rec["env_co2_load"] = _num(max(0.0, min(1.0, (rec["env_co2_ppm"] - 420.0) / 1600.0)))
        if rec.get("env_temp_c") is not None:
            rec["env_temp_load"] = _num(max(0.0, min(1.0, abs(rec["env_temp_c"] - 23.0) / 10.0)))
        for key in ("air_speed_mps", "ach_effective", "window_open",
                    "outdoor_temp_c", "outdoor_wind_kmh"):
            rec["env_" + key] = _num(indoor.get(key))
    ad = getattr(state, "env_adaptation", None)
    rec["env_core_temp_c"] = _num(ad.get("core_temp_c")) if isinstance(ad, dict) else None
    return rec


def _rows(path: str | Path, *, strict: bool = False) -> list[dict[str, Any]]:
    out = []
    try:
        text = Path(path).read_text(encoding="utf-8", errors="strict" if strict else "replace")
    except OSError:
        if strict:
            raise
        return []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and _num(row.get("ts")) is not None:
            out.append(row)
    return out


def prune_history(path: str | Path, now: float, keep_days: float = 14.0) -> int:
    p = Path(path)
    cutoff = float(now) - float(keep_days) * 86400.0
    kept = []
    # Read-only charts can tolerate missing data. A rewrite must never assume an empty history.
    for row in _rows(p, strict=True):
        if float(row["ts"]) >= cutoff:
            kept.append(json.dumps(row, ensure_ascii=False, separators=(",", ":")))
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
    tmp.replace(p)
    return len(kept)


def append_sample(path: str | Path, state: Any, now: float, *,
                  keep_days: float = 14.0, max_bytes: int = 2_000_000,
                  env: dict[str, Any] | None = None) -> dict[str, Any]:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    rec = snapshot(state, now, env=env)
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
    try:
        if p.stat().st_size > max_bytes:
            prune_history(p, now, keep_days=keep_days)
    except OSError:
        pass
    return rec


def load_recent(path: str | Path, now: float, *, hours: float = DEFAULT_HOURS,
                limit: int = 600) -> list[dict[str, Any]]:
    cutoff = float(now) - float(hours) * 3600.0
    rows = [r for r in _rows(path) if float(r["ts"]) >= cutoff]
    return rows[-max(1, int(limit)):]


def chart_fields(group: str = "core", level: str = "standard") -> list[str]:
    fields = list(GROUP_FIELDS.get(group, GROUP_FIELDS["core"]))
    limit = LEVEL_LIMIT.get(level, LEVEL_LIMIT["standard"])
    if limit is not None:
        fields = fields[:limit]
    return fields


def _downsample(rows: list[dict[str, Any]], max_points: int = 600) -> list[dict[str, Any]]:
    if len(rows) <= max_points:
        return rows
    step = (len(rows) - 1) / (max_points - 1)
    out = [rows[round(i * step)] for i in range(max_points - 1)]
    out.append(rows[-1])
    return out


def chart_history(path: str | Path, now: float, *, hours: float = DEFAULT_HOURS,
                  group: str = "core", level: str = "standard") -> dict[str, Any]:
    """给 observer 的轻量历史；可选参数组/复杂档位/1–336h时间窗，下采样≤600点。"""
    try:
        hours = max(1.0, min(MAX_HOURS, float(hours)))
    except (TypeError, ValueError):
        hours = DEFAULT_HOURS
    if group not in GROUP_FIELDS:
        group = "core"
    if level not in LEVEL_LIMIT:
        level = "standard"
    fields = chart_fields(group, level)
    raw = load_recent(path, now, hours=hours, limit=100000)
    rows = _downsample(raw)
    samples = []
    for row in rows:
        item = {"ts": row["ts"], "sleep_stage": row.get("sleep_stage", ""),
                "activity_kind": row.get("activity_kind", "")}
        for name in fields:
            item[name] = _num(row.get(name))
        samples.append(item)
    latest = samples[-1] if samples else {}
    return {"available": bool(samples), "hours": round(hours, 1), "max_hours": MAX_HOURS,
            "retention_days": round(MAX_HOURS / 24), "group": group, "level": level,
            "count": len(samples), "raw_count": len(raw), "fields": fields,
            "samples": samples, "latest": {k: latest.get(k) for k in fields if latest}}
