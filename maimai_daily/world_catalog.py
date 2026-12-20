"""生活圈 catalog（物品类型注册、搜索、购物车/收藏、GC、二手挂单）。"""
from __future__ import annotations

import copy
from typing import Any

from maimai_daily.world_const import CATALOG_TTL_DAYS, MAX_CATALOG
from maimai_daily.world_utils import ID_RE, _text, _validate_attrs, finite_price


class WorldCatalogMixin:
    def register_item_type(self, payload: dict[str, Any], now: float) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("bad_payload")
        tid = _text(payload.get("id"), 32)
        if not ID_RE.match(tid):
            raise ValueError("bad_type_id")
        if tid not in self.data["catalog"] and len(self.data["catalog"]) >= MAX_CATALOG:
            self.catalog_gc(now)
        if tid not in self.data["catalog"] and len(self.data["catalog"]) >= MAX_CATALOG:
            raise ValueError("catalog_full")
        name = _text(payload.get("name"), 40)
        if not name:
            raise ValueError("empty_type_name")
        tags = payload.get("tags") or []
        if not isinstance(tags, list) or len(tags) > 8:
            raise ValueError("bad_tags")
        tags = [_text(t, 20) for t in tags if _text(t, 20)]
        try:
            price = float(payload.get("price_estimate", 0))
        except (TypeError, ValueError):
            raise ValueError("bad_price")
        if not 0 <= price <= 100000:
            raise ValueError("bad_price")
        old_entry = self.data["catalog"].get(tid) or {}
        entry = {"id": tid, "name": name, "category": _text(payload.get("category"), 30),
                 "tags": tags, "attrs": _validate_attrs(payload.get("attrs")),
                 "price_estimate": round(price, 2),
                 "price_source": _text(payload.get("price_source"), 20) or "model_estimate",
                 "source": _text(payload.get("source"), 20) or "model_generated",
                 "created_at": old_entry.get("created_at", now),
                 "last_seen_at": old_entry.get("last_seen_at", now),
                 "last_interacted_at": old_entry.get("last_interacted_at", now),
                 "favorite": bool(payload.get("favorite", old_entry.get("favorite", False))),
                 "in_cart": bool(payload.get("in_cart", old_entry.get("in_cart", False))),
                 "owned": bool(payload.get("owned", old_entry.get("owned", False))),
                 "locked": bool(payload.get("locked", old_entry.get("locked", False))),
                 "use_count": int(old_entry.get("use_count", 0)),
                 "used_at": old_entry.get("used_at")}
        self.data["catalog"][tid] = entry
        return self._catalog_summary(entry)

    @staticmethod
    def _catalog_summary(entry: dict[str, Any]) -> dict[str, Any]:
        return {k: entry.get(k) for k in ("id", "name", "category", "tags", "price_estimate",
                                          "price_source", "source", "favorite", "in_cart", "owned")}

    def catalog_search(self, query: str, category: str, now: float,
                       limit: int = 8) -> list[dict[str, Any]]:
        q = _text(query, 60).lower()
        cat = _text(category, 30)
        hits = []
        for entry in self.data["catalog"].values():
            hay = " ".join([entry.get("name", ""), entry.get("category", ""),
                            " ".join(entry.get("tags", []))]).lower()
            if (not q or q in hay) and (not cat or entry.get("category") == cat):
                hits.append(entry)
        hits.sort(key=lambda e: (-int(e.get("favorite", False)), -float(e.get("last_seen_at", 0))))
        for entry in hits[:max(1, min(int(limit), 20))]:
            entry["last_seen_at"] = now
        return [self._catalog_summary(e) for e in hits[:max(1, min(int(limit), 20))]]

    def catalog_interact(self, type_id: str, action: str, now: float) -> dict[str, Any]:
        entry = self.data["catalog"].get(type_id)
        if entry is None:
            raise KeyError(type_id)
        mapping = {"favorite": ("favorite", True), "unfavorite": ("favorite", False),
                   "cart": ("in_cart", True), "uncart": ("in_cart", False),
                   "own": ("owned", True), "unown": ("owned", False),
                   "lock": ("locked", True), "unlock": ("locked", False)}
        if action in mapping:
            key, val = mapping[action]
            entry[key] = val
        elif action != "view":
            raise ValueError("bad_catalog_action")
        entry["last_interacted_at"] = now
        entry["last_seen_at"] = now
        return self._catalog_summary(entry)

    def catalog_gc(self, now: float, ttl_days: int = CATALOG_TTL_DAYS) -> list[str]:
        cutoff = now - max(1, int(ttl_days)) * 86400
        removed = []
        for tid, entry in list(self.data["catalog"].items()):
            protected = any(entry.get(k) for k in ("favorite", "in_cart", "owned", "locked"))
            if entry.get("used_at") or int(entry.get("use_count") or 0) > 0:
                continue
            if "use_count" not in entry and "used_at" not in entry:
                continue  # 旧存档没有使用记录：无法判断是否用过，保守保留。
            last_seen = float(entry.get("last_seen_at", 0))
            last_in = float(entry.get("last_interacted_at", 0))
            if not protected and last_seen < cutoff and last_in < cutoff:
                removed.append(tid)
                del self.data["catalog"][tid]
        return removed

    def mark_catalog_used(self, type_id: str, now: float) -> None:
        entry = self.data.get("catalog", {}).get(type_id)
        if entry is None:
            return
        entry["use_count"] = int(entry.get("use_count", 0)) + 1
        entry["used_at"] = now

    def add_listing(self, payload: dict[str, Any], now: float) -> dict[str, Any]:
        if len(self.data["market_listings"]) >= 50:
            raise ValueError("too_many_listings")
        lid = _text(payload.get("id"), 32)
        if not ID_RE.match(lid):
            raise ValueError("bad_listing_id")
        name = _text(payload.get("name"), 40)
        if not name:
            raise ValueError("empty_listing_name")
        price = finite_price(payload.get("price", 0))
        entry = {"id": lid, "type_id": _text(payload.get("type_id"), 32) or "item",
                 "name": name, "price": round(price, 2),
                 "condition": _text(payload.get("condition"), 20) or "used",
                 "seller": _text(payload.get("seller"), 30) or "匿名", "listed_at": now}
        self.data["market_listings"][lid] = entry
        return copy.deepcopy(entry)

    def browse_listings(self, query: str = "") -> list[dict[str, Any]]:
        q = _text(query, 60).lower()
        rows = [e for e in self.data["market_listings"].values()
                if not q or q in e["name"].lower() or q in e["type_id"].lower()]
        rows.sort(key=lambda e: (float(e.get("price", 0)), e.get("id", "")))
        return copy.deepcopy(rows[:20])

    def take_listing(self, listing_id: str) -> dict[str, Any]:
        entry = self.data["market_listings"].pop(listing_id, None)
        if entry is None:
            raise KeyError(listing_id)
        return entry
