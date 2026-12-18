"""WebSocket quote/trade freshness; never promote cached historical prices to live."""
from datetime import datetime
from math import isfinite
from zoneinfo import ZoneInfo

FRESH_SECONDS = 60
CLOCK_SKEW_SECONDS = 5
IST = ZoneInfo("Asia/Kolkata")

def timestamp(value):
    try:
        if value is None:
            return None
        if not isinstance(value, datetime):
            value = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return (value.replace(tzinfo=IST) if value.tzinfo is None else value.astimezone(IST))
    except (ValueError, TypeError, OverflowError):
        return None

def age_seconds(now, value):
    stamp = timestamp(value)
    if stamp is None:
        return None
    try:
        age = (timestamp(now) - stamp).total_seconds()
        return age if isfinite(age) else None
    except (ValueError, TypeError, OverflowError):
        return None

def within_window(age):
    return age is not None and -CLOCK_SKEW_SECONDS <= age <= FRESH_SECONDS

def evaluate_tick(tick, now, market_open=True):
    tick = tick or {}
    receive = age_seconds(now, tick.get("received_at"))
    exchange = age_seconds(now, tick.get("exchange_timestamp"))
    trade = age_seconds(now, tick.get("last_trade_time"))
    try:
        price = float(tick.get("last_price", 0))
        valid_price = isfinite(price) and price > 0
    except (TypeError, ValueError):
        valid_price = False
    quote_fresh = bool(market_open and valid_price and within_window(receive) and within_window(exchange))
    trade_fresh = bool(quote_fresh and within_window(trade))
    if not market_open:
        status = "MARKET CLOSED"
    elif not tick:
        status = "NO TICK"
    elif not quote_fresh:
        status = "STALE / INVALID TICK"
    elif not trade_fresh:
        status = "FRESH QUOTE / OLD OR MISSING TRADE"
    else:
        status = "LIVE"
    return {"quote_fresh": quote_fresh, "trade_fresh": trade_fresh, "receive_age": receive,
            "exchange_age": exchange, "trade_age": trade, "status": status}

def candle_matches_fresh_trade(candle_start, tick, now, market_open=True):
    """A bar starts at minute boundary; use actual trade timestamp, not bar age."""
    if not evaluate_tick(tick, now, market_open)["trade_fresh"]:
        return False
    trade = timestamp(tick.get("last_trade_time"))
    candle = timestamp(candle_start)
    return candle is not None and candle == trade.replace(second=0, microsecond=0)
