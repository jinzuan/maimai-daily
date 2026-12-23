"""生活圈 economy/order/shop/exposure/WorldPack mixin（从 world.py 拆出，行为不变）。"""
from __future__ import annotations

import copy
import time
from typing import Any

from maimai_daily.world_const import LEDGER_CAP
from maimai_daily.world_utils import ID_RE, _text, _validate_attrs
from maimai_daily.world_pricing import quote_price


_INCOME_KINDS = {"sold", "refund", "scholarship", "salary", "wage", "prize", "allowance",
                 "grant", "stock_sold"}
_EXPENSE_KINDS = {"bought", "rented", "order_placed", "service_paid", "dryer_fee",
                  "food_bought", "medical_exam", "ate", "facility_fee", "stock_bought"}
_LEDGER_LABELS = {
    "facility_fee": "电费", "facility_consumable": "日用消耗", "ate": "吃饭",
    "food_bought": "买吃的", "bought": "购物", "order_placed": "网购",
    "service_paid": "服务费", "dryer_fee": "烘干", "medical_exam": "看病",
    "income_allowance": "生活费收入", "income_activity": "活动收入",
    "income_scholarship": "奖学金", "income_salary": "工资", "sold": "卖东西",
    "stock_bought": "股票买入", "stock_sold": "股票卖出",
}


def _ledger_flow(entry: dict[str, Any]) -> tuple[str, float]:
    kind = str(entry.get("kind") or "")
    amount = abs(float(entry.get("amount") or 0))
    direction = str(entry.get("direction") or "")
    if direction in ("income", "expense", "neutral"):
        return (direction, 0.0 if direction == "neutral" else amount)
    if kind == "order_cancelled" or kind.startswith("income") or kind in _INCOME_KINDS:
        return "income", amount
    if kind in _EXPENSE_KINDS:
        return "expense", amount
    return "other", amount


class WorldEconomyMixin:
    def add_ledger(self, kind: str, item_id: str, qty: int, amount: float,
                   now: float, note: str = "", direction: str | None = None) -> dict[str, Any]:
        entry = {"seq": int(self.data.get("ledger_seq", 0)) + 1, "ts": float(now),
                 "kind": _text(kind, 20), "item_id": _text(item_id, 32),
                 "qty": max(0, min(99, int(qty))), "amount": round(float(amount), 2),
                 "note": _text(note, 100)}
        if direction in ("income", "expense", "neutral"):
            entry["direction"] = direction
        self.data["ledger_seq"] = entry["seq"]
        self.data["ledger"].append(entry)
        if len(self.data["ledger"]) > LEDGER_CAP:
            self.data["ledger"] = self.data["ledger"][-LEDGER_CAP:]
        return entry

    def acquire_item(self, item: dict[str, Any], source: str, now: float,
                     amount: float = 0.0, note: str = "") -> dict[str, Any]:
        """唯一允许新增物品实例的入口之一：必须有合法来源并写账本。"""
        if source not in ("bought", "gifted", "rented", "produced", "admin", "seed"):
            raise ValueError("bad_source")
        sid = self.data["current_location"].get("location_id") or ""
        if sid not in self.data["scenes"]:
            raise LookupError("no_scene")
        base_id = _text(item.get("id"), 32) or _text(item.get("type"), 32) or "item"
        existing = {str(i.get("id")) for i in self.data["loose_items"].get(sid, [])}
        nid = base_id
        suffix = 2
        while nid in existing:
            nid = f"{base_id}_{suffix}"
            suffix += 1
        entry = {"id": nid, "name": _text(item.get("name"), 40) or nid,
                 "type": _text(item.get("type"), 32) or "item", "qty": 1,
                 "attrs": _validate_attrs(item.get("attrs"))}
        self._add_loose(sid, entry)
        self.mark_catalog_used(str(item.get("type") or ""), now)
        tx = self.add_ledger(source, nid, 1, amount, now, note)
        return {"item": entry, "ledger": tx}

    def take_loose_item(self, item_id: str) -> dict[str, Any]:
        sid = self.data["current_location"].get("location_id") or ""
        bucket = self.data["loose_items"].get(sid, [])
        for item in bucket:
            if item.get("id") == item_id:
                item["qty"] = int(item.get("qty", 1)) - 1
                self.data["loose_items"][sid] = [i for i in bucket if int(i.get("qty", 0)) > 0]
                return copy.deepcopy(item)
        raise KeyError(item_id)

    def ledger_tail(self, limit: int = 20) -> list[dict[str, Any]]:
        return copy.deepcopy(self.data["ledger"][-max(1, min(int(limit), 50)):])

    def ledger_summary(self, now: float | None = None, days: int | None = 30,
                       money: float | None = None) -> dict[str, Any]:
        """最近 N 天的收支汇总；账本来自同一份 world.ledger，不新开第二本。"""
        rows = self.data.get("ledger") or []
        if days is not None and now is not None:
            since = float(now) - max(1, int(days)) * 86400.0
            rows = [e for e in rows if float(e.get("ts") or 0) >= since]
        by_kind: dict[str, dict[str, Any]] = {}
        income = expense = other = 0.0
        for entry in rows:
            flow, amount = _ledger_flow(entry)
            if flow == "income":
                income += amount
            elif flow == "expense":
                expense += amount
            elif flow == "other":
                other += amount
            bucket = by_kind.setdefault(str(entry.get("kind") or "unknown"),
                                        {"count": 0, "income": 0.0, "expense": 0.0, "other": 0.0})
            bucket["count"] += 1
            bucket[flow] = round(float(bucket.get(flow, 0)) + amount, 2)
        loose = sum(int(i.get("qty", 0) or 0)
                    for bucket in (self.data.get("loose_items") or {}).values()
                    for i in bucket)
        avatar = self.data.get("avatar") or {}
        assets = {"loose_item_count": int(loose),
                  "worn_item_count": len(avatar.get("worn") or []),
                  "pocket_count": len(avatar.get("pockets") or [])}
        out = {"window_days": days, "count": len(rows),
               "income": round(income, 2), "expense": round(expense, 2),
               "other": round(other, 2), "net": round(income - expense, 2),
               "by_kind": by_kind, "assets": assets}
        if money is not None:
            out["money"] = round(float(money), 2)
        cash = ("，现金 %.2f" % out["money"]) if "money" in out else ""
        out["content"] = ("最近 %d 条流水：收入 %.2f、支出 %.2f%s。"
                          % (out["count"], out["income"], out["expense"], cash))
        if by_kind.get("income_allowance"):
            note = next((str(e.get("note") or "") for e in reversed(rows)
                         if e.get("kind") == "income_allowance" and e.get("note")), "")
            out["content"] += " 生活费收入 %.2f%s。" % (
                float(by_kind["income_allowance"].get("income") or 0.0),
                ("（%s）" % note) if note else "")
        exp_bits = []
        for kind, bucket in by_kind.items():
            amount = float(bucket.get("expense") or 0.0)
            if amount > 0:
                exp_bits.append("%s %.2f（%d笔）" % (
                    _LEDGER_LABELS.get(kind, kind), amount, int(bucket.get("count") or 0)))
        if exp_bits:
            out["content"] += " 支出构成：" + "、".join(exp_bits[:8]) + "。"
        return out

    def scene_services(self) -> list[dict[str, Any]]:
        sid = self.data["current_location"].get("location_id") or ""
        scene = self.data["scenes"].get(sid) or {}
        return copy.deepcopy(list(scene.get("services", {}).values()))

    # ---------------- rentals ----------------
    def add_rental(self, item_id: str, name: str, due_at: float, now: float) -> dict[str, Any]:
        self.data["rental_seq"] = int(self.data.get("rental_seq", 0)) + 1
        rid = f"rental_{self.data['rental_seq']}"
        rental = {"id": rid, "item_id": item_id, "name": name, "due_at": due_at,
                  "rented_at": now, "status": "active"}
        self.data["rentals"][rid] = rental
        return copy.deepcopy(rental)

    def advance_rentals(self, now: float) -> list[str]:
        due = []
        for rental in self.data["rentals"].values():
            if rental.get("status") == "active" and now >= rental.get("due_at", 0):
                rental["status"] = "due"
                due.append(str(rental.get("id")))
        return due

    def rental_list(self, now: float) -> list[dict[str, Any]]:
        self.advance_rentals(now)
        return copy.deepcopy(list(self.data["rentals"].values()))

    def return_rental(self, rental_id: str, now: float) -> dict[str, Any]:
        rental = self.data["rentals"].get(rental_id)
        if rental is None:
            raise KeyError(rental_id)
        self.advance_rentals(now)
        if rental.get("status") == "returned":
            raise ValueError("already_returned")
        try:
            self.take_loose_item(rental["item_id"])
        except KeyError:
            raise ValueError("item_not_loose")
        rental["status"] = "returned"
        rental["returned_at"] = now
        self.add_ledger("returned", rental["item_id"], 1, 0, now, rental_id)
        return copy.deepcopy(rental)

    # ---------------- orders & lazy delivery ----------------
    def place_order(self, type_id: str, name: str, price: float, fee: float,
                    eta_hours: float, location_id: str, attrs: dict[str, Any],
                    now: float) -> dict[str, Any]:
        if len(self.data["orders"]) >= 40:
            for oid, o in list(self.data["orders"].items()):
                if o.get("status") in ("picked", "cancelled"):
                    del self.data["orders"][oid]
                if len(self.data["orders"]) < 39:
                    break
        if len(self.data["orders"]) >= 40:
            raise ValueError("too_many_orders")
        if location_id not in self.data["scenes"]:
            raise ValueError("bad_location")
        self.data["order_seq"] = int(self.data.get("order_seq", 0)) + 1
        oid = f"order_{self.data['order_seq']}"
        order = {"id": oid, "type_id": type_id, "name": name,
                 "price": round(float(price), 2), "shipping_fee": round(float(fee), 2),
                 "ordered_at": now, "eta_at": now + max(0.0, float(eta_hours)) * 3600.0,
                 "arrival_location_id": location_id, "attrs": _validate_attrs(attrs),
                 "status": "pending"}
        self.data["orders"][oid] = order
        return copy.deepcopy(order)

    def advance_orders(self, now: float) -> None:
        for order in self.data["orders"].values():
            if order.get("status") == "pending" and now > order.get("ordered_at", 0):
                order["status"] = "in_transit"
            if order.get("status") == "in_transit" and now >= order.get("eta_at", 0):
                order["status"] = "arrived"
                order["arrived_at"] = now
                order["arrival_new"] = True

    def cancel_order(self, order_id: str, now: float) -> dict[str, Any]:
        order = self.data["orders"].get(order_id)
        if order is None:
            raise KeyError(order_id)
        self.advance_orders(now)
        if order.get("status") not in ("pending", "in_transit"):
            raise ValueError("already_arrived")
        order["status"] = "cancelled"
        order["refund"] = round(float(order.get("price", 0)) + float(order.get("shipping_fee", 0)), 2)
        return copy.deepcopy(order)

    def change_order_location(self, order_id: str, location_id: str,
                              now: float) -> dict[str, Any]:
        order = self.data["orders"].get(order_id)
        if order is None:
            raise KeyError(order_id)
        self.advance_orders(now)
        if order.get("status") not in ("pending", "in_transit"):
            raise ValueError("already_arrived")
        if location_id not in self.data["scenes"]:
            raise ValueError("bad_location")
        order["arrival_location_id"] = location_id
        return copy.deepcopy(order)

    def pick_order(self, order_id: str, now: float) -> dict[str, Any]:
        order = self.data["orders"].get(order_id)
        if order is None:
            raise KeyError(order_id)
        self.advance_orders(now)
        if order.get("status") != "arrived":
            raise ValueError("not_arrived")
        if order.get("arrival_location_id") != self.data["current_location"].get("location_id"):
            raise ValueError("wrong_location")
        got = self.acquire_item({"id": order["type_id"], "name": order["name"],
                                 "type": order["type_id"], "attrs": order.get("attrs", {})},
                                "bought", now, amount=0, note=order_id)
        order["status"] = "picked"
        order["picked_at"] = now
        return {"order": copy.deepcopy(order), **got}

    def order_list(self, now: float) -> list[dict[str, Any]]:
        self.advance_orders(now)
        return copy.deepcopy(list(self.data["orders"].values()))

    def take_order_notices(self, now: float) -> list[dict[str, Any]]:
        self.advance_orders(now)
        notices = []
        for order in self.data["orders"].values():
            if order.get("status") == "arrived" and order.get("arrival_new"):
                notices.append(copy.deepcopy(order))
                order["arrival_new"] = False
        return notices

    # ---------------- offline shop browsing ----------------
    def shop_items(self, query: str = "", now: float | None = None) -> list[dict[str, Any]]:
        sid = self.data["current_location"].get("location_id") or ""
        scene = self.data["scenes"].get(sid)
        if scene is None or scene.get("kind") not in ("shop", "food_street"):
            raise ValueError("not_in_shop")
        q = _text(query, 60).lower()
        out = []
        for cid, obj in scene.get("objects", {}).items():
            for item in obj.get("contents", []):
                name = str(item.get("name", ""))
                if q and q not in name.lower() and q not in str(item.get("type", "")).lower():
                    continue
                price = item.get("attrs", {}).get("price")
                if price is None:
                    price = self.data["catalog"].get(item.get("type"), {}).get("price_estimate", 0)
                row = {"id": item.get("id"), "name": name, "type": item.get("type", "item"),
                       "price": float(price or 0), "stock": int(item.get("qty", 1)),
                       "container_id": cid,
                       "food_id": (item.get("attrs") or {}).get("food_id")}
                quote = quote_price(self, str(item.get("type") or item.get("id") or "item"),
                                    float(price or 0), float(now if now is not None else time.time()),
                                    stock=int(item.get("qty", 1)))
                if quote.get("dynamic"):
                    row.update({"price": quote["price"], "base_price": quote["base_price"],
                                "price_factor": quote["price_factor"],
                                "price_reason": quote["price_reason"]})
                out.append(row)
        return out

    def shop_take(self, item_id: str, qty: int = 1) -> dict[str, Any]:
        sid = self.data["current_location"].get("location_id") or ""
        scene = self.data["scenes"].get(sid)
        if scene is None or scene.get("kind") not in ("shop", "food_street"):
            raise ValueError("not_in_shop")
        qty = max(1, int(qty))
        for obj in scene.get("objects", {}).values():
            for item in obj.get("contents", []):
                if item.get("id") == item_id:
                    if int(item.get("qty", 1)) < qty:
                        raise ValueError("insufficient_stock")
                    item["qty"] = int(item.get("qty", 1)) - qty
                    obj["contents"] = [i for i in obj["contents"] if int(i.get("qty", 0)) > 0]
                    price = item.get("attrs", {}).get("price")
                    if price is None:
                        price = self.data["catalog"].get(item.get("type"), {}).get("price_estimate", 0)
                    return {"item": copy.deepcopy(item), "price": float(price or 0), "qty": qty}
        raise KeyError(item_id)

    def collect_snow(self, now: float) -> dict[str, Any]:
        sid = self.data["current_location"].get("location_id") or ""
        scene = self.data["scenes"].get(sid)
        if scene is None or scene.get("exposure", "indoor") not in ("outdoor", "semi_open"):
            raise ValueError("not_outside")
        if "雪" not in str((self.data.get("weather") or {}).get("text", "")):
            raise ValueError("no_snow")
        return self.acquire_item({"id": "snow", "name": "雪", "type": "snow",
                                  "attrs": {"cold": True}}, "produced", now, amount=0,
                                 note="collect_snow")

    def make_snowman(self, now: float) -> dict[str, Any]:
        sid = self.data["current_location"].get("location_id") or ""
        bucket = self.data["loose_items"].get(sid, [])
        need = 2
        for item in bucket:
            if item.get("type") == "snow" and need > 0:
                take = min(int(item.get("qty", 1)), need)
                item["qty"] = int(item.get("qty", 1)) - take
                need -= take
        if need > 0:
            raise ValueError("not_enough_snow")
        self.data["loose_items"][sid] = [i for i in bucket if int(i.get("qty", 0)) > 0]
        return self.acquire_item({"id": "snowman", "name": "雪人", "type": "snowman"},
                                 "produced", now, amount=0, note="make_snowman")

    def use_dryer(self, dryer_id: str) -> dict[str, Any]:
        sid = self.data["current_location"].get("location_id") or ""
        scene = self.data["scenes"].get(sid)
        obj = scene.get("objects", {}).get(dryer_id) if scene else None
        if obj is None or not (obj.get("type") == "dryer" or obj.get("attrs", {}).get("dryer")):
            raise ValueError("not_a_dryer")
        av = self.data["avatar"]
        if not av["worn"]:
            raise ValueError("nothing_worn")
        for worn in av["worn"]:
            worn.setdefault("attrs", {})["wetness"] = 0.0
        return {"count": len(av["worn"]), "comfort": self.avatar_comfort()}

    # ---------------- declarative world packs ----------------
    def apply_pack(self, pack: dict[str, Any], now: float) -> dict[str, Any]:
        """应用声明式 WorldPack；整包失败回滚，不执行任何代码。"""
        if not isinstance(pack, dict):
            raise ValueError("bad_pack")
        pid = _text(pack.get("id"), 32)
        if not ID_RE.match(pid):
            raise ValueError("bad_pack_id")
        backup = copy.deepcopy(self.data)
        counts = {"scenes": 0, "plants": 0, "item_types": 0, "actions": 0}
        try:
            for item in pack.get("scenes") or []:
                self.set_scene(item, now, allow_new=True)
                counts["scenes"] += 1
            for item in pack.get("plants") or []:
                self.set_plant(item, now, allow_new=True)
                counts["plants"] += 1
            for item in pack.get("item_types") or []:
                self.register_item_type(item, now)
                counts["item_types"] += 1
            for item in pack.get("actions") or []:
                self.set_action(item)
                counts["actions"] += 1
        except (ValueError, KeyError, LookupError, TypeError):
            self.data = backup
            raise
        self.data["packs"][pid] = {"id": pid, "version": _text(pack.get("version"), 16) or "1",
                                    "applied_at": now, **counts}
        return {"id": pid, **counts}
