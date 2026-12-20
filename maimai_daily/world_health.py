"""高级健康：通用的声明式指标、时间曲线与异常提示（仅生活记录，不是医疗建议）。"""
from __future__ import annotations

import copy
from datetime import datetime, timedelta
import math
from typing import Any
from maimai_daily.timeutil import local_dt

from maimai_daily.world_utils import ID_RE, _text

MAX_HEALTH_METRICS = 20
MAX_HEALTH_OBS = 2000
MAX_HEALTH_EFFECTS = 40
DEVICE_SOURCES = ("device", "sensor", "device_measurement")
CYCLE_FLOWS = ("spotting", "light", "medium", "heavy", "none")


def _health_num(value: Any, code: str) -> float:
    if type(value) not in (int, float) or not math.isfinite(float(value)):
        raise ValueError(code)
    return float(value)


class WorldHealthMixin:
    def health_define(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("bad_payload")
        metrics = self.data.setdefault("health_metrics", {})
        hid = _text(payload.get("id"), 32)
        if not ID_RE.match(hid) or (hid not in metrics and len(metrics) >= MAX_HEALTH_METRICS):
            raise ValueError("bad_metric_id")
        name = _text(payload.get("name"), 40)
        if not name:
            raise ValueError("empty_metric_name")
        low = _health_num(payload.get("min"), "bad_health_min")
        high = _health_num(payload.get("max"), "bad_health_max")
        norm_low = _health_num(payload.get("norm_low", low), "bad_health_norm")
        norm_high = _health_num(payload.get("norm_high", high), "bad_health_norm")
        if not (low <= norm_low <= norm_high <= high) or low == high:
            raise ValueError("bad_health_range")
        entry = {"id": hid, "name": name, "unit": _text(payload.get("unit"), 20),
                 "min": low, "max": high, "norm_low": norm_low, "norm_high": norm_high,
                 "note": _text(payload.get("note"), 120)}
        metrics[hid] = entry
        return copy.deepcopy(entry)

    @staticmethod
    def _health_flag(metric: dict[str, Any], value: float) -> str:
        if value < float(metric.get("norm_low", metric.get("min", 0))):
            return "low"
        if value > float(metric.get("norm_high", metric.get("max", 0))):
            return "high"
        return "normal"

    def health_observe(self, metric_id: str, value: float, at: float, source: str = "self_report",
                       note: str = "") -> dict[str, Any]:
        metric = self.data.get("health_metrics", {}).get(metric_id)
        if metric is None:
            raise KeyError(metric_id)
        if source in DEVICE_SOURCES and not self.health_has_sensor():
            raise ValueError("no_health_sensor")
        value = _health_num(value, "bad_health_value")
        at = _health_num(at, "bad_health_time")
        if value < float(metric["min"]) or value > float(metric["max"]):
            raise ValueError("value_out_of_range")
        obs = self.data.setdefault("health_obs", [])
        obs.append({"metric": metric_id, "value": round(value, 3), "at": at,
                    "source": _text(source, 20) or "self_report", "note": _text(note, 100)})
        if len(obs) > MAX_HEALTH_OBS:
            del obs[:len(obs) - MAX_HEALTH_OBS]
        return {"metric": metric_id, "value": round(value, 3),
                "flag": self._health_flag(metric, value)}

    def health_has_sensor(self) -> bool:
        avatar = self.data.get("avatar", {})
        worn = list(avatar.get("worn", []))
        worn += list(avatar.get("accessories", {}).values())
        for item in worn:
            attrs = item.get("attrs", {}) if isinstance(item, dict) else {}
            if attrs.get("sensor") or attrs.get("health_sensor"):
                return True
        return False

    def health_effect_define(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("bad_payload")
        effects = self.data.setdefault("health_effects", {})
        eid = _text(payload.get("id"), 32)
        if not ID_RE.match(eid) or (eid not in effects and len(effects) >= MAX_HEALTH_EFFECTS):
            raise ValueError("bad_effect_id")
        metric = self.data.get("health_metrics", {}).get(_text(payload.get("metric_id"), 32))
        if metric is None:
            raise KeyError("metric_not_found")
        source = _text(payload.get("source"), 40)
        if not source:
            raise ValueError("empty_effect_source")
        span = float(metric["max"]) - float(metric["min"])
        entry = {"id": eid, "metric_id": metric["id"], "source": source,
                 "per_hour": 0.0, "delta": 0.0, "note": _text(payload.get("note"), 100)}
        for key in ("below", "above", "per_hour", "delta"):
            if payload.get(key) is not None:
                entry[key] = _health_num(payload[key], "bad_health_effect")
        for key in ("equals", "contains"):
            if payload.get(key) is not None:
                entry[key] = _text(payload[key], 80)
        if abs(entry["per_hour"]) > max(1.0, span) or abs(entry["delta"]) > max(1.0, span):
            raise ValueError("health_effect_too_large")
        if entry["per_hour"] == 0 and entry["delta"] == 0:
            raise ValueError("empty_health_effect")
        effects[eid] = entry
        return copy.deepcopy(entry)

    def health_effect_list(self) -> list[dict[str, Any]]:
        return copy.deepcopy(list(self.data.get("health_effects", {}).values()))

    def health_effect_delete(self, effect_id: str) -> bool:
        return self.data.setdefault("health_effects", {}).pop(effect_id, None) is not None

    def health_apply(self, context: dict[str, Any], hours: float,
                     now: float) -> list[dict[str, Any]]:
        effects = self.data.get("health_effects", {})
        applied = []
        for effect in effects.values():
            source = effect["source"]
            if source not in context or context[source] is None:
                continue
            value = context[source]
            if "below" in effect and not float(value) < float(effect["below"]):
                continue
            if "above" in effect and not float(value) > float(effect["above"]):
                continue
            if "equals" in effect and str(value) != str(effect["equals"]):
                continue
            if "contains" in effect and str(effect["contains"]) not in str(value):
                continue
            metric = self.data.get("health_metrics", {}).get(effect["metric_id"])
            if metric is None:
                continue
            rows = [o for o in self.data.get("health_obs", [])
                    if o.get("metric") == effect["metric_id"]]
            if rows:
                before = float(rows[-1].get("value", 0))
            else:
                before = (float(metric.get("norm_low", metric["min"]))
                          + float(metric.get("norm_high", metric["max"]))) / 2
            after = before + float(effect.get("per_hour", 0)) * float(hours) + float(effect.get("delta", 0))
            after = max(float(metric["min"]), min(float(metric["max"]), after))
            after = round(after, 3)
            self.data.setdefault("health_obs", []).append(
                {"metric": effect["metric_id"], "value": after, "at": now,
                 "source": "auto:" + source, "note": effect["note"] or effect["id"]})
            obs = self.data["health_obs"]
            if len(obs) > MAX_HEALTH_OBS:
                del obs[:len(obs) - MAX_HEALTH_OBS]
            applied.append({"effect": effect["id"], "metric": effect["metric_id"],
                            "from": round(before, 3), "to": after})
        return applied

    def health_summary(self) -> dict[str, Any]:
        metrics = self.data.get("health_metrics", {})
        observations = self.data.get("health_obs", [])
        out = []
        for mid, metric in metrics.items():
            rows = [o for o in observations if o.get("metric") == mid]
            item = {"id": mid, "name": metric.get("name", mid), "unit": metric.get("unit", ""),
                    "norm_low": metric.get("norm_low"), "norm_high": metric.get("norm_high"),
                    "count": len(rows)}
            if rows:
                latest = rows[-1]
                value = float(latest.get("value", 0))
                item.update({"latest": value, "at": latest.get("at"),
                             "flag": self._health_flag(metric, value),
                             "source": latest.get("source")})
                if len(rows) >= 2:
                    delta = round(value - float(rows[0].get("value", 0)), 3)
                    item["delta"] = delta
                    item["trend"] = "up" if delta > 0 else "down" if delta < 0 else "flat"
            out.append(item)
        return {"metrics": out, "disclaimer": "仅生活记录，不构成医疗诊断或建议"}

    def health_series(self, metric_id: str, limit: int = 100) -> list[dict[str, Any]]:
        if metric_id not in self.data.get("health_metrics", {}):
            raise KeyError(metric_id)
        rows = [o for o in self.data.get("health_obs", []) if o.get("metric") == metric_id]
        return copy.deepcopy(rows[-max(1, min(int(limit), 500)):])

    def cycle_log(self, payload: dict[str, Any], now: float) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("bad_payload")
        date_text = _text(payload.get("date"), 10) or local_dt(now).strftime("%Y-%m-%d")
        try:
            datetime.strptime(date_text, "%Y-%m-%d")
        except ValueError:
            raise ValueError("bad_cycle_date")
        flow = _text(payload.get("flow"), 16) or "none"
        if flow not in CYCLE_FLOWS:
            raise ValueError("bad_cycle_flow")
        symptoms = payload.get("symptoms") or []
        if not isinstance(symptoms, list) or len(symptoms) > 20:
            raise ValueError("bad_cycle_symptoms")
        row = {"date": date_text, "flow": flow,
               "symptoms": [_text(x, 40) for x in symptoms if _text(x, 40)],
               "note": _text(payload.get("note"), 200)}
        rows = [r for r in self.data.get("cycle_logs", []) if r.get("date") != date_text]
        rows.append(row)
        rows.sort(key=lambda r: r["date"])
        self.data["cycle_logs"] = rows[-400:]
        return copy.deepcopy(row)

    def cycle_delete(self, date_text: str) -> bool:
        rows = self.data.get("cycle_logs", [])
        kept = [r for r in rows if r.get("date") != date_text]
        if len(kept) == len(rows):
            return False
        self.data["cycle_logs"] = kept
        return True

    def cycle_summary(self, today: str | None = None) -> dict[str, Any]:
        rows = copy.deepcopy(self.data.get("cycle_logs", []))
        period = [r for r in rows if r.get("flow") in ("light", "medium", "heavy")]
        starts = []
        prev_day = None
        for row in period:
            day = datetime.strptime(row["date"], "%Y-%m-%d").date()
            if prev_day is None or (day - prev_day).days > 1:
                starts.append(day)
            prev_day = day
        lengths = [(starts[i] - starts[i - 1]).days for i in range(1, len(starts))]
        avg = round(sum(lengths) / len(lengths), 1) if lengths else None
        latest = starts[-1].isoformat() if starts else None
        try:
            today_day = (datetime.strptime(today, "%Y-%m-%d").date() if today
                         else local_dt(datetime.now().timestamp()).date())
        except ValueError:
            raise ValueError("bad_cycle_date")
        days_since = (today_day - starts[-1]).days if starts else None
        next_est = ((starts[-1] + timedelta(days=avg)).isoformat()
                    if avg is not None and latest else None)
        return {"entry_count": len(rows), "period_days": len(period),
                "cycle_lengths": lengths, "avg_cycle_days": avg,
                "last_period_start": latest, "days_since_start": days_since,
                "next_estimate": next_est, "recent": rows[-14:],
                "disclaimer": "仅生活记录，不构成医疗判断或建议"}
