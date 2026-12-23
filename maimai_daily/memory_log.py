"""分层记忆账本：每日小结全文保留 7 天，更旧压成索引；要事卡常驻。"""
from __future__ import annotations

from datetime import date, datetime, timedelta
import json
from pathlib import Path
import re
from typing import Any


def _parse_date(v: str) -> date:
    return datetime.strptime(v, "%Y-%m-%d").date()


class MemoryLedger:
    KEEP_DAYS = 7
    KEEP_PUBLIC_DAYS = 30
    MONTH_TO_YEAR_DAYS = 365
    MAX_SUMMARY_CHARS = 1200
    MAX_INDEX_CHARS = 600

    def __init__(self, data: dict[str, Any] | None = None, now_date: str | None = None):
        self.data: dict[str, Any] = data or {
            "days": {}, "indexes": [], "majors": [], "public_days": {},
            "year_indexes": [], "longterm_indexes": [],
        }
        for k in ("days", "indexes", "majors", "public_days", "year_indexes", "longterm_indexes"):
            self.data.setdefault(k, {} if k in ("days", "public_days") else [])
        self.data.setdefault("schema_version", 1)
        self.today = now_date or date.today().isoformat()
        self.budgets: dict[str, int] = {"day": 8400, "month": 7200, "year": 6000, "longterm": 3000, "public": 6000}

    @classmethod
    def load(cls, path: str | Path) -> "MemoryLedger":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        version = raw.get("schema_version", 1) if isinstance(raw, dict) else None
        if type(version) is not int or version != 1:
            raise ValueError("memory_schema_unsupported")
        return cls(raw)

    def save(self, path: str | Path) -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(p)

    def add_daily_summary(self, day: str, text: str, tags: list[str] | None = None,
                          importance: float = 0.5, mood: str = "") -> dict[str, Any]:
        clean = re.sub(r"\s+", " ", text).strip()[: self.MAX_SUMMARY_CHARS]
        entry = {"date": day, "text": clean, "tags": list(tags or []),
                 "importance": max(0.0, min(1.0, importance)), "mood": mood, "access_count": 0}
        self.data["days"][day] = entry
        return entry

    def add_major_event(self, day: str, title: str, detail: str, tags: list[str] | None = None) -> dict[str, Any]:
        major = {"id": f"major-{len(self.data['majors']) + 1}", "date": day, "title": title[:120],
                 "detail": detail[: self.MAX_SUMMARY_CHARS], "tags": list(tags or []), "importance": 1.0}
        self.data["majors"].append(major)
        return major

    def set_budgets(self, *, day: int = 8400, month: int = 7200, year: int = 6000,
                    longterm: int = 3000, public: int = 6000) -> dict[str, dict[str, int]]:
        """设置每层总字数容量（正数，至少 200）；返回压缩前后占用。"""
        chosen = {"day": max(200, int(day)), "month": max(200, int(month)),
                  "year": max(200, int(year)), "longterm": max(200, int(longterm)), "public": max(200, int(public))}
        self.budgets = chosen
        return self.budget_report()

    def budget_report(self) -> dict[str, Any]:
        """只读水位：各层已用字数、上限、占用率；不自动删改内容。"""
        tiers = {"day": list(self.data["days"].values()), "month": self.data["indexes"],
                 "year": self.data["year_indexes"], "longterm": self.data["longterm_indexes"],
                 "public": list(self.data["public_days"].values())}
        used = {k: sum(len(str(e.get("text", ""))) for e in v) for k, v in tiers.items()}
        ratios = {k: round(used[k] / self.budgets[k], 3) for k in used}
        near = [k for k, r in ratios.items() if r >= 0.85]
        return {"budgets": dict(self.budgets), "used": used, "ratios": ratios,
                "max_ratio": max(ratios.values(), default=0.0), "near_limit": near}

    @staticmethod
    def _trim_tier(entries: list[dict[str, Any]], budget: int, on_remove=None) -> dict[str, int]:
        total = sum(len(str(e.get("text", ""))) for e in entries)
        if total <= budget:
            return {"before": total, "after": total, "trimmed": 0, "removed": 0}
        excess = total - budget
        order = sorted(entries, key=lambda e: (float(e.get("importance", 0.5)), int(e.get("access_count", 0)),
                                              str(e.get("date") or e.get("period") or e.get("id") or "")))
        trimmed = removed = 0
        for e in order:
            if excess <= 0:
                break
            text = str(e.get("text", ""))
            if len(text) <= 40:
                continue
            cut = min(excess, len(text) - 40)
            kept = len(text) - cut
            e["text"] = text[: max(0, kept - 1)].rstrip() + "…"
            e["compressed"] = True
            excess -= cut
            trimmed += 1
        for e in sorted(entries, key=lambda e: (float(e.get("importance", 0.5)), int(e.get("access_count", 0)))):
            if excess <= 0:
                break
            text = str(e.get("text", ""))
            if on_remove is not None:
                on_remove(e)
            if e in entries:
                entries.remove(e)
            excess -= len(text)
            removed += 1
        after = sum(len(str(e.get("text", ""))) for e in entries)
        return {"before": total, "after": after, "trimmed": trimmed, "removed": removed}

    def enforce_budgets(self) -> dict[str, dict[str, int]]:
        """手动保底：超预算时压最不重要/最少回忆的条目；不在自动流程里调用（自整理优先）。"""
        return {
            "day": self._trim_tier(list(self.data["days"].values()), self.budgets["day"],
                                     lambda e: self.data["days"].pop(e.get("date", ""), None)),
            "month": self._trim_tier(self.data["indexes"], self.budgets["month"]),
            "year": self._trim_tier(self.data["year_indexes"], self.budgets["year"]),
            "longterm": self._trim_tier(self.data["longterm_indexes"], self.budgets["longterm"]),
            "public": self._trim_tier(list(self.data["public_days"].values()), self.budgets["public"],
                                      lambda e: self.data["public_days"].pop(e.get("date", ""), None)),
        }

    def add_public_summary(self, day: str, text: str) -> dict[str, Any]:
        """公开版与私域每日小结分开存；由麦麦自己愿意公开的那份，不含私域原文。"""
        clean = re.sub(r"\s+", " ", text).strip()[: self.MAX_SUMMARY_CHARS]
        entry = {"date": day, "text": clean}
        self.data["public_days"][day] = entry
        return entry

    def edit_memory(self, kind: str, key: str, text: str = "", *, title: str = "",
                    delete: bool = False) -> dict[str, Any]:
        """维护入口：改/删 day、public_day、major、index（调用方负责保存）。"""
        kind = (kind or "").strip().lower()
        key = (key or "").strip()
        if kind in ("day", "public_day"):
            bucket = self.data["days" if kind == "day" else "public_days"]
            entry = bucket.get(key)
            if not isinstance(entry, dict):
                raise KeyError(key)
            if delete:
                del bucket[key]
                return {"kind": kind, "key": key, "deleted": True}
            clean = re.sub(r"\s+", " ", text).strip()[: self.MAX_SUMMARY_CHARS]
            if not clean:
                raise ValueError("empty_text")
            entry["text"] = clean
            if kind == "day":
                entry["edited"] = True
            return {"kind": kind, "key": key, "text": clean}
        if kind in ("major", "index", "year_index", "longterm"):
            coll = self.data["majors" if kind == "major" else
                             ("year_indexes" if kind == "year_index" else
                              ("longterm_indexes" if kind == "longterm" else "indexes"))]
            item = next((x for x in coll if x.get("id") == key), None)
            if item is None:
                raise KeyError(key)
            if delete:
                coll.remove(item)
                return {"kind": kind, "key": key, "deleted": True}
            if kind == "major" and title.strip():
                item["title"] = title.strip()[:120]
            clean = re.sub(r"\s+", " ", text).strip()[: self.MAX_SUMMARY_CHARS]
            if clean:
                item["detail" if kind == "major" else "text"] = clean
                if kind == "year_index":
                    item["full_chars"] = len(clean)
            if not (clean or (kind == "major" and title.strip())):
                raise ValueError("empty_text")
            return {"kind": kind, "key": key, "edited": True}
        raise ValueError("unknown_kind")

    def prune(self, today: str | None = None, keep_days: int = KEEP_DAYS) -> list[str]:
        """把超过 keep_days 的每日小结压成按月索引并删原文。返回被归档的日期。"""
        today_s = today or self.today
        cutoff = _parse_date(today_s) - timedelta(days=keep_days - 1)
        expired = sorted(d for d in self.data["days"] if _parse_date(d) < cutoff)
        if not expired:
            self.prune_years(today_s)
            return []
        groups: dict[str, list[dict[str, Any]]] = {}
        for day in expired:
            groups.setdefault(day[:7], []).append(self.data["days"].pop(day))
        for month, entries in groups.items():
            text = "；".join(e["text"][:120] for e in sorted(entries, key=lambda x: x["date"]))
            idx = {"id": f"idx-{month}", "period": month, "text": text[: self.MAX_INDEX_CHARS],
                   "tags": sorted({t for e in entries for t in e.get("tags", [])}),
                   "source_dates": [e["date"] for e in entries],
                   "importance": max(e.get("importance", 0.5) for e in entries), "access_count": 0}
            existing = next((x for x in self.data["indexes"] if x["id"] == idx["id"]), None)
            if existing:
                existing["text"] = (existing["text"] + "；" + text)[: self.MAX_INDEX_CHARS]
                existing["source_dates"] = sorted(set(existing["source_dates"] + idx["source_dates"]))
                existing["tags"] = sorted(set(existing["tags"] + idx["tags"]))
            else:
                self.data["indexes"].append(idx)
        self.prune_years(today_s)
        return expired

    def prune_public(self, today: str | None = None, keep_days: int = KEEP_PUBLIC_DAYS) -> list[str]:
        """公开版只保留最近 N 天，防止 public_days 无界增长。"""
        today_s = today or self.today
        cutoff = _parse_date(today_s) - timedelta(days=max(1, keep_days) - 1)
        expired = sorted(d for d in self.data["public_days"] if _parse_date(d) < cutoff)
        for day in expired:
            del self.data["public_days"][day]
        return expired

    @staticmethod
    def retention_days(entry: dict[str, Any]) -> int:
        """遗忘曲线近似：重要度与回忆次数越多，年索引留得越久（1–8 年）。"""
        imp = max(0.0, min(1.0, float(entry.get("importance", 0.5))))
        access = max(0, min(10, int(entry.get("access_count", 0))))
        return int(365 + 1460 * imp + 60 * access)

    def _promote_longterm(self, yi: dict[str, Any]) -> bool:
        """年索引到期时，高重要/常回忆的内容浓缩进长期层；其余自然淡出。"""
        imp = float(yi.get("importance", 0.5))
        access = int(yi.get("access_count", 0))
        if imp < 0.7 and access < 3:
            return False
        year = str(yi.get("period") or yi.get("id") or "")[:4]
        lid = f"lt-{year}"
        entry = {"id": lid, "period": year, "text": str(yi.get("text", ""))[:300],
                 "tags": list(yi.get("tags", [])), "importance": imp, "access_count": access}
        existing = next((x for x in self.data["longterm_indexes"] if x.get("id") == lid), None)
        if existing:
            existing["text"] = (str(existing.get("text", "")) + "；" + entry["text"])[:self.MAX_INDEX_CHARS]
            existing["importance"] = max(float(existing.get("importance", 0.5)), imp)
            existing["access_count"] = int(existing.get("access_count", 0)) + access
            existing["tags"] = sorted(set(existing.get("tags", [])) | set(entry["tags"]))
        else:
            self.data["longterm_indexes"].append(entry)
        return True

    def prune_years(self, today: str | None = None) -> dict[str, list[str]]:
        """月索引满 365 天压进年索引；年索引超过遗忘曲线保留期再删。"""
        today_d = _parse_date(today or self.today)
        return {"months_to_years": self._prune_months_to_years(today_d),
                "expired_years": self._prune_expired_years(today_d)}

    def _prune_months_to_years(self, today_d) -> list[str]:
        old_months = []
        for idx in self.data["indexes"]:
            period = str(idx.get("period") or "")
            try:
                month_d = datetime.strptime(period + "-01", "%Y-%m-%d").date()
            except ValueError:
                continue
            if (today_d - month_d).days > self.MONTH_TO_YEAR_DAYS:
                old_months.append(idx)
        if old_months:
            groups: dict[str, list[dict[str, Any]]] = {}
            for idx in old_months:
                groups.setdefault(str(idx["period"])[:4], []).append(idx)
            for year, items in groups.items():
                text = "；".join(str(x.get("text", ""))[:120] for x in sorted(items, key=lambda x: x.get("period", "")))
                tags = sorted({t for x in items for t in x.get("tags", [])})
                yid = f"yidx-{year}"
                existing = next((x for x in self.data["year_indexes"] if x.get("id") == yid), None)
                if existing:
                    existing["text"] = (str(existing.get("text", "")) + "；" + text)[:self.MAX_INDEX_CHARS]
                    existing["full_chars"] = len(existing["text"])
                    existing["tags"] = sorted(set(existing.get("tags", [])) | set(tags))
                    max_imp = max(float(x.get("importance", 0.5)) for x in items)
                    existing["importance"] = max(float(existing.get("importance", 0.5)), max_imp)
                    extra_access = sum(int(x.get("access_count", 0)) for x in items)
                    existing["access_count"] = int(existing.get("access_count", 0)) + extra_access
                else:
                    self.data["year_indexes"].append({
                        "id": yid, "period": year, "text": text[:self.MAX_INDEX_CHARS], "tags": tags,
                        "importance": max(float(x.get("importance", 0.5)) for x in items),
                        "access_count": sum(int(x.get("access_count", 0)) for x in items),
                        "full_chars": len(text[:self.MAX_INDEX_CHARS]),
                    })
            self.data["indexes"] = [x for x in self.data["indexes"] if x not in old_months]
        return [str(x.get("id")) for x in old_months]

    def _prune_expired_years(self, today_d) -> list[str]:
        expired: list[str] = []
        for yi in list(self.data["year_indexes"]):
            try:
                year_end = date(int(str(yi.get("period"))[:4]), 12, 31)
            except (TypeError, ValueError):
                continue
            age = (today_d - year_end).days
            if age <= 0:
                continue
            ttl = self.retention_days(yi)
            ratio = 1.0 - age / ttl
            if ratio <= 0:
                expired.append(str(yi.get("id")))
                self._promote_longterm(yi)
                self.data["year_indexes"].remove(yi)
                continue
            # 缓和遗忘：不整条删除，而是随剩余比例逐步截短年索引正文。
            full_chars = int(yi.get("full_chars") or len(str(yi.get("text", ""))) or 1)
            target = max(40, int(full_chars * ratio))
            text = str(yi.get("text", ""))
            if len(text) > target:
                yi["text"] = text[:target].rstrip() + "…"
            yi["forgotten"] = round(1.0 - ratio, 3)
        return expired

    def search(self, query: str, limit: int = 5,
               clarity: float | None = None) -> list[dict[str, Any]]:
        terms = [t.lower() for t in re.split(r"\s+", query.strip()) if t.strip()]
        if not terms:
            return []
        c = 1.0 if clarity is None else max(0.2, min(1.0, float(clarity)))
        recent_boost = (1.0 - c) * 0.35
        hits: list[tuple[float, dict[str, Any]]] = []
        for day, e in self.data["days"].items():
            blob = (e["text"] + " " + " ".join(e.get("tags", []))).lower()
            score = sum(blob.count(t) for t in terms)
            if score:
                hits.append((score + e.get("importance", 0.5) * 0.5 + 1.0 + recent_boost,
                             {"type": "day_summary", **e}))
        for idx in self.data["indexes"]:
            blob = (idx["text"] + " " + " ".join(idx.get("tags", []))).lower()
            score = sum(blob.count(t) for t in terms)
            if score:
                hits.append((score * 0.5 + idx.get("importance", 0.5) * 0.3 + recent_boost * 0.5,
                             {"type": "period_index", **idx}))
        for idx in self.data.get("year_indexes", []):
            blob = (idx["text"] + " " + " ".join(idx.get("tags", []))).lower()
            score = sum(blob.count(t) for t in terms)
            if score:
                hits.append((score * 0.25 + idx.get("importance", 0.5) * 0.2, {"type": "year_index", **idx}))
        for idx in self.data.get("longterm_indexes", []):
            blob = (idx["text"] + " " + " ".join(idx.get("tags", []))).lower()
            score = sum(blob.count(t) for t in terms)
            if score:
                hits.append((score * 0.1 + idx.get("importance", 0.5) * 0.1, {"type": "longterm_index", **idx}))
        for m in self.data["majors"]:
            blob = (m["title"] + " " + m["detail"] + " " + " ".join(m.get("tags", []))).lower()
            score = sum(blob.count(t) for t in terms)
            if score:
                hits.append((score + 2.0, {"type": "major_event", **m}))
        hits.sort(key=lambda x: x[0], reverse=True)
        effective_limit = int(limit) if c >= 0.999 else max(1, round(int(limit) * (0.5 + 0.5 * c)))
        out = []
        for _, item in hits[:effective_limit]:
            self._bump_access(item)
            out.append(item)
        return out

    def _bump_access(self, item: dict[str, Any]) -> None:
        """被回忆就加次数——日/月/年/长期都算，供遗忘曲线使用。"""
        typ = item.get("type")
        if typ == "day_summary":
            entry = self.data["days"].get(item.get("date"))
        elif typ == "period_index":
            entry = next((x for x in self.data["indexes"] if x.get("id") == item.get("id")), None)
        elif typ == "year_index":
            entry = next((x for x in self.data["year_indexes"] if x.get("id") == item.get("id")), None)
        elif typ == "longterm_index":
            entry = next((x for x in self.data["longterm_indexes"] if x.get("id") == item.get("id")), None)
        elif typ == "major_event":
            entry = next((x for x in self.data["majors"] if x.get("id") == item.get("id")), None)
        else:
            entry = None
        if entry is not None:
            entry["access_count"] = int(entry.get("access_count", 0)) + 1
            item["access_count"] = entry["access_count"]

    def get_day(self, day: str) -> dict[str, Any] | None:
        e = self.data["days"].get(day)
        if e:
            e["access_count"] = e.get("access_count", 0) + 1
        return e
