"""v0.58 纸面虚拟股市：模型定义的虚构公司；不是真实股市/投资建议。"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from maimai_daily.timeutil import local_dt
from maimai_daily.world_utils import ID_RE, _text, finite_price

MAX_STOCKS = 20
MAX_EXPOSURE = 0.80
PRICE_HISTORY_CAP = 60


def _market(store: Any) -> dict[str, Any]:
    m = store.data.get("stock_market")
    if not isinstance(m, dict):
        m = {}
        store.data["stock_market"] = m
    m.setdefault("stocks", {})
    m.setdefault("holdings", {})
    m.setdefault("trades", [])
    m.setdefault("enabled", True)
    return m


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def stock_define(store: Any, payload: dict[str, Any], now: float) -> dict[str, Any]:
    m = _market(store)
    stocks = m["stocks"]
    sid = _text(payload.get("id"), 16).lower()
    if not sid or not ID_RE.match(sid):
        raise ValueError("bad_stock_id")
    if sid not in stocks and len(stocks) >= MAX_STOCKS:
        raise ValueError("stock_limit")
    old = stocks.get(sid) or {}
    name = _text(payload.get("name"), 40) or str(old.get("name") or sid)
    base = finite_price(payload.get("base_price", old.get("base_price", 0)))
    if base <= 0 or base > 100000:
        raise ValueError("bad_stock_price")
    try:
        vol = _clamp(float(payload.get("volatility", old.get("volatility", 0.03))), 0.001, 0.1)
        drift = _clamp(float(payload.get("drift", old.get("drift", 0.0))), -0.002, 0.002)
    except (TypeError, ValueError):
        raise ValueError("bad_stock_params")
    price = finite_price(old.get("price") or base)
    history = list(old.get("history") or [])
    day = local_dt(now).strftime("%Y-%m-%d")
    if not history:
        history.append({"ts": round(now, 2), "day": day, "price": price,
                        "change_pct": 0.0, "reason": "初始报价"})
    entry = {"id": sid, "name": name, "sector": _text(payload.get("sector"), 24),
             "description": _text(payload.get("description"), 160),
             "base_price": base, "price": price, "prev_price": old.get("prev_price", price),
             "volatility": round(vol, 4), "drift": round(drift, 5),
             "history": history[-PRICE_HISTORY_CAP:]}
    stocks[sid] = entry
    if not m.get("last_day"):
        m["last_day"] = day
    return dict(entry)


def advance_stock_market(store: Any, now: float) -> int:
    """每天推进一次（确定性噪声）；上下限 ±vol，纸面游戏."""
    m = store.data.get("stock_market")
    if not isinstance(m, dict) or not m.get("enabled", True):
        return 0
    stocks = m.get("stocks") or {}
    if not isinstance(stocks, dict) or not stocks:
        return 0
    day = local_dt(now).strftime("%Y-%m-%d")
    if m.get("last_day") == day:
        return 0
    count = 0
    for sid, stock in stocks.items():
        if not isinstance(stock, dict):
            continue
        try:
            price = float(stock.get("price") or stock.get("base_price") or 0)
            vol = _clamp(float(stock.get("volatility", 0.03)), 0.001, 0.1)
            drift = _clamp(float(stock.get("drift", 0.0)), -0.002, 0.002)
        except (TypeError, ValueError):
            continue
        if price <= 0:
            continue
        digest = hashlib.sha256(f"{day}:{sid}".encode("utf-8")).digest()
        noise = int.from_bytes(digest[:4], "big") / 0xFFFFFFFF * 2.0 - 1.0
        base = max(0.01, float(stock.get("base_price") or price))
        reversion = 0.02 * ((base - price) / base)
        change = _clamp(noise * vol + drift + reversion, -0.15, 0.15)
        new_price = round(max(base * 0.25, min(base * 4.0, price * (1.0 + change))), 2)
        stock["prev_price"] = price
        stock["price"] = new_price
        stock["change_pct"] = round((new_price / price - 1.0) * 100.0, 2)
        history = stock.setdefault("history", [])
        history.append({"ts": round(now, 2), "day": day, "price": new_price,
                        "change_pct": stock["change_pct"], "reason": "虚构行情波动"})
        del history[:-PRICE_HISTORY_CAP]
        count += 1
    m["last_day"] = day
    return count


def _holding_value(m: dict[str, Any]) -> float:
    stocks = m.get("stocks") or {}
    holdings = m.get("holdings") or {}
    total = 0.0
    for sid, rec in holdings.items():
        if isinstance(rec, dict) and isinstance(stocks.get(sid), dict):
            total += float(rec.get("qty", 0) or 0) * float(stocks[sid].get("price", 0) or 0)
    return round(total, 2)


def _stock(store: Any, sid: str) -> tuple[dict[str, Any], dict[str, Any]]:
    m = _market(store)
    sid = str(sid or "").strip().lower()
    stock = (m.get("stocks") or {}).get(sid)
    if not isinstance(stock, dict):
        raise KeyError(sid or "stock")
    return m, stock


def stock_action(store: Any, svc: Any, action: str, payload: str, now: float) -> dict[str, Any]:
    """life_world stock_* 入口；返回 content + 结构化数据."""
    data = json.loads(payload or "{}")
    m = _market(store)
    if action != "stock_define":
        advance_stock_market(store, now)
    if action in ("stock_list", "stock_history"):
        if action == "stock_history":
            rows = list(m.get("trades") or [])[-30:]
            return {"success": True, "description": "ok", "content": f"最近 {len(rows)} 笔纸面股市成交。",
                    "trades": rows, "note": "纸面虚拟市场，不接真实券商，不是投资建议。"}
        rows = []
        for sid, stock in sorted((m.get("stocks") or {}).items()):
            if not isinstance(stock, dict):
                continue
            held = (m.get("holdings") or {}).get(sid) or {}
            rows.append({"id": sid, "name": stock.get("name"), "sector": stock.get("sector"),
                         "price": stock.get("price"), "change_pct": stock.get("change_pct", 0),
                         "holding_qty": int(held.get("qty", 0) or 0)})
        names = "、".join(f"{r['name']}({r['id']}) {r['price']}（{r['change_pct']:+.2f}%）"
                          for r in rows) or "还没有纸面股票；可用 stock_define 定义虚构公司。"
        return {"success": True, "description": "ok", "content": names, "stocks": rows,
                "cash_holdings_value": _holding_value(m),
                "note": "纸面虚拟市场，不接真实券商，不是投资建议。"}
    if action == "stock_define":
        info = stock_define(store, data, now)
        return {"success": True, "description": "ok",
                "content": f"已登记虚构公司 {info['name']}({info['id']})，{info['price']}。",
                "stock": info, "note": "纸面虚拟市场，不是真实股票。"}
    sid = str(data.get("id") or data.get("stock_id") or "").strip().lower()
    m, stock = _stock(store, sid)
    price = float(stock.get("price") or 0)
    if action == "stock_quote":
        return {"success": True, "description": "ok", "content": f"{stock['name']} 现价 {price}。",
                "stock": dict(stock), "history": list(stock.get("history") or [])[-15:],
                "holding": dict((m.get("holdings") or {}).get(sid) or {})}
    qty = int(data.get("qty") or 0)
    if qty <= 0 or qty > 100000:
        raise ValueError("bad_stock_qty")
    money = float(svc.engine.state.money)
    if action == "stock_buy":
        gross = round(price * qty, 2)
        fee = round(max(0.01, gross * 0.001), 2)
        total = round(gross + fee, 2)
        if total > money:
            raise ValueError("insufficient_money")
        current = _holding_value(m)
        if current + gross > (money + current) * MAX_EXPOSURE + 0.001:
            raise ValueError("stock_risk_limit")
        held = (m.get("holdings") or {}).get(sid) or {"qty": 0, "avg_cost": 0.0}
        old_qty = int(held.get("qty", 0) or 0)
        new_qty = old_qty + qty
        held["avg_cost"] = round((old_qty * float(held.get("avg_cost", 0) or 0)
                                  + gross) / new_qty, 4)
        held["qty"] = new_qty
        m.setdefault("holdings", {})[sid] = held
        svc.engine.state.money = round(money - total, 2)
        store.add_ledger("stock_bought", sid, qty, total, now, f"price={price};fee={fee}")
        m.setdefault("trades", []).append({"ts": now, "id": sid, "side": "buy", "qty": qty,
                                           "price": price, "fee": fee, "total": total})
        text = f"纸面买入了{stock['name']}×{qty}，价{price}，手续费{fee}，共{total}。"
    elif action == "stock_sell":
        held = (m.get("holdings") or {}).get(sid) or {}
        if int(held.get("qty", 0) or 0) < qty:
            raise ValueError("not_enough_shares")
        gross = round(price * qty, 2)
        fee = round(max(0.01, gross * 0.001), 2)
        net = round(gross - fee, 2)
        held["qty"] = int(held.get("qty", 0)) - qty
        if held["qty"] <= 0:
            (m.get("holdings") or {}).pop(sid, None)
        svc.engine.state.money = round(money + net, 2)
        store.add_ledger("stock_sold", sid, qty, net, now, f"price={price};fee={fee}")
        m.setdefault("trades", []).append({"ts": now, "id": sid, "side": "sell", "qty": qty,
                                           "price": price, "fee": fee, "total": net})
        text = f"纸面卖出了{stock['name']}×{qty}，价{price}，手续费{fee}，净得{net}。"
    else:
        raise ValueError("unknown_stock_action")
    del m["trades"][:-200]
    return {"success": True, "description": "ok", "content": text,
            "stock": {"id": sid, "name": stock.get("name"), "price": price},
            "holding": dict((m.get("holdings") or {}).get(sid) or {}),
            "cash": svc.engine.state.money, "note": "纸面虚拟市场，不构成投资建议。"}
