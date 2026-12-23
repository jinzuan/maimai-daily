"""v0.23 小范围动态物价：可解释、有上下限、保留价格历史。

只在 `world_state["price_state"]["enabled"]` 为 True 时启用；默认关，避免影响既有精确价格。
"""
from __future__ import annotations

import hashlib
from typing import Any
from maimai_daily.timeutil import local_dt

FACTOR_MIN = 0.85
FACTOR_MAX = 1.15
MARKET_MIN = 0.90
MARKET_MAX = 1.10
DAILY_STEP = 0.03
STOCK_WEIGHT = 0.06
TARGET_STOCK = 8
PRICE_HISTORY_CAP = 120


def dynamic_enabled(store: Any) -> bool:
    state = store.data.get("price_state")
    return isinstance(state, dict) and state.get("enabled") is True


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _day(now: float) -> int:
    return int(float(now) // 86400)


def _noise(key: str, day: int) -> float:
    digest = hashlib.sha256(f"{day}:{key}".encode("utf-8")).digest()
    return round(int.from_bytes(digest[:4], "big") / 0xFFFFFFFF * 2.0 - 1.0, 4)


def _hour_factor(hour: int) -> tuple[float, str]:
    if 11 <= hour < 13:
        return 0.012, "午间消费高峰"
    if 17 <= hour < 20:
        return 0.015, "傍晚消费高峰"
    if 0 <= hour < 6:
        return -0.012, "夜间客流少"
    return 0.0, ""


def quote_price(store: Any, key: str, base_price: float, now: float,
                stock: int | None = None, target_stock: int = TARGET_STOCK) -> dict[str, Any]:
    """返回动态价；不启用时价格保持不变。历史仅在新的一天第一次报价时追加。"""
    base = round(float(base_price), 2)
    if base <= 0:
        return {"dynamic": False, "price": base, "base_price": base, "price_factor": 1.0,
                "price_reason": "非正价格不走动态定价"}
    if not dynamic_enabled(store):
        return {"dynamic": False, "price": base, "base_price": base, "price_factor": 1.0,
                "price_reason": "动态物价未启用（固定价）"}
    state = store.data.setdefault("price_state", {})
    items = state.setdefault("items", {})
    history = state.setdefault("history", [])
    day = _day(now)
    item = items.get(key)
    changed = item is None or int(item.get("day", -1)) != day
    if changed:
        prev = float((item or {}).get("factor") or 1.0)
        step = round(_noise(key, day) * DAILY_STEP, 4)
        market = round(_clamp(prev + step, MARKET_MIN, MARKET_MAX), 3)
        item = {"day": day, "factor": market, "prev_factor": prev,
                "updated_at": float(now)}
        items[key] = item
    market = float(item.get("factor") or 1.0)
    hour = local_dt(float(now)).hour
    time_f, time_note = _hour_factor(hour)
    stock_f = 0.0
    stock_note = ""
    if stock is not None:
        target = max(1, int(target_stock))
        stock_f = round(_clamp((target - int(stock)) / target, -1.0, 1.0) * STOCK_WEIGHT, 4)
        stock_note = "货架 %d/%d 件" % (int(stock), target)
    total = round(_clamp(market + time_f + stock_f, FACTOR_MIN, FACTOR_MAX), 3)
    notes = ["行情系数 %.3f" % market]
    if time_note:
        notes.append("%s %+.1f%%" % (time_note, time_f * 100))
    if stock is not None:
        notes.append("%s %+.1f%%" % (stock_note, stock_f * 100))
    reason = "；".join(notes)
    price = max(0.01, round(base * total, 2))
    if changed:
        history.append({"day": day, "ts": round(float(now), 2), "key": str(key),
                        "base_price": base, "price": price, "factor": total, "reason": reason})
        if len(history) > PRICE_HISTORY_CAP:
            del history[:-PRICE_HISTORY_CAP]
    return {"dynamic": True, "price": price, "base_price": base, "price_factor": total,
            "price_reason": reason, "market_factor": market, "day": day}


def advance_prices(store: Any, now: float) -> int:
    """每日推进：按 catalog 的基准价刷新一次行情，留历史。返回报价数。"""
    if not dynamic_enabled(store):
        return 0
    count = 0
    for tid, entry in (store.data.get("catalog") or {}).items():
        try:
            base = float(entry.get("price_estimate") or 0)
        except (TypeError, ValueError):
            continue
        if base > 0:
            quote_price(store, str(tid), base, now)
            count += 1
    return count


def catalog_quote(store: Any, type_id: str, entry: dict[str, Any], now: float) -> dict[str, Any]:
    """catalog 条目的动态报价（未启用时仍是固定 base）."""
    try:
        base = float(entry.get("price_estimate") or 0)
    except (TypeError, ValueError):
        base = 0.0
    return quote_price(store, str(type_id), base, now)


def record_price_trade(store: Any, type_id: str, quote: dict[str, Any],
                       actual_price: float, now: float, kind: str) -> None:
    """记录成交价历史（有界200条；只有动态价开启时记录每笔）."""
    if not isinstance(quote, dict) or not quote.get("dynamic"):
        return
    state = store.data.setdefault("price_state", {})
    trades = state.setdefault("trades", [])
    trades.append({"ts": round(float(now), 2), "key": str(type_id), "kind": str(kind),
                   "unit_price": round(float(actual_price), 2),
                   "base_price": quote.get("base_price"),
                   "factor": quote.get("price_factor"),
                   "reason": quote.get("price_reason", "")})
    if len(trades) > 200:
        del trades[:-200]
