"""Personal-use Zerodha Kite Connect market-data integration.

Analysis-only: this module intentionally exposes no order-placement methods.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from typing import Any

import pandas as pd
from mp_v4_freshness import FRESH_SECONDS, CLOCK_SKEW_SECONDS, evaluate_tick, timestamp

MAX_INSTRUMENTS_PER_SOCKET = 3000
MAX_WEBSOCKET_CONNECTIONS = 3
MAX_TOTAL_INSTRUMENTS = MAX_INSTRUMENTS_PER_SOCKET * MAX_WEBSOCKET_CONNECTIONS
_HISTORY_LOCK = threading.Lock()
_LAST_HISTORY = 0.0

def normalize_sdk_timestamp(stamp):
    """SDK decodes UNIX time using host-local datetime.fromtimestamp."""
    if not isinstance(stamp, datetime):
        return stamp
    return stamp.astimezone(ZoneInfo("Asia/Kolkata"))


def make_kite(api_key: str, access_token: str | None = None):
    from kiteconnect import KiteConnect
    kite = KiteConnect(api_key=api_key, timeout=10)
    if access_token:
        kite.set_access_token(access_token)
    return kite


def build_login_url(api_key: str) -> str:
    return make_kite(api_key).login_url()


def exchange_request_token(api_key: str, api_secret: str, request_token: str) -> dict:
    if not all([api_key, api_secret, request_token]):
        raise ValueError("API Key, API Secret અને Request Token જરૂરી છે.")
    kite = make_kite(api_key)
    return kite.generate_session(request_token, api_secret)


def load_equity_instruments(api_key: str, access_token: str, exchanges=("NSE", "BSE")) -> pd.DataFrame:
    kite = make_kite(api_key, access_token)
    frames = []
    for exchange in exchanges:
        rows = kite.instruments(exchange)
        if rows:
            frame = pd.DataFrame(rows)
            frame["exchange"] = exchange
            frames.append(frame)
    if not frames:
        return pd.DataFrame(columns=["instrument_token", "exchange", "tradingsymbol", "name", "segment", "instrument_type"])
    data = pd.concat(frames, ignore_index=True)
    if "instrument_type" in data:
        from mp_v51_identity import series_of
        typ=data["instrument_type"].astype(str).str.upper()
        units=data["exchange"].eq("NSE") & data["tradingsymbol"].map(series_of).isin({"RR","RT","IV","ID"}) & typ.isin({"REIT","INVIT"})
        data = data[(typ.eq("EQ") | units | data.get("segment", pd.Series("", index=data.index)).astype(str).str.upper().eq("INDICES"))]
    data = data.drop_duplicates(subset=["exchange", "tradingsymbol", "instrument_token"], keep="first")
    data["instrument_token"] = pd.to_numeric(data["instrument_token"], errors="coerce")
    data = data.dropna(subset=["instrument_token"])
    data["instrument_token"] = data["instrument_token"].astype("int64")
    return data.sort_values(["exchange", "tradingsymbol"]).reset_index(drop=True)


class LiveTickerManager:
    """Thread-safe quote subscriber using up to 3 sockets (maximum 9,000 tokens)."""
    def __init__(self):
        self._lock = threading.RLock()
        self._ticks: dict[int, dict[str, Any]] = {}
        self._tickers = []
        self._status = "DISCONNECTED"
        self._message = ""
        self._started_at = None
        self._tokens: list[int] = []
        self._token_set = set()
        self._candles: dict[int, list[dict[str, Any]]] = {}
        self._current_candles: dict[int, dict[str, Any]] = {}
        self._last_cumulative_volume: dict[int, int] = {}

    def start(self, api_key: str, access_token: str, tokens: list[int]):
        clean = list(dict.fromkeys(int(x) for x in tokens if int(x) > 0))[:MAX_TOTAL_INSTRUMENTS]
        if not clean:
            raise ValueError("Live subscription માટે valid instrument tokens મળ્યા નથી.")
        with self._lock:
            if self._tickers:
                if clean == self._tokens and self._status in {"CONNECTING", "CONNECTED", "CONNECTED_NO_TICKS"}:
                    return
                self.stop()
            from kiteconnect import KiteTicker
            self._status = "CONNECTING"
            self._message = "Connecting to Kite WebSocket connections…"
            self._ticks.clear()
            self._candles.clear()
            self._current_candles.clear()
            self._last_cumulative_volume.clear()
            self._tokens = clean
            self._token_set = set(clean)
            chunks = [clean[i:i + MAX_INSTRUMENTS_PER_SOCKET] for i in range(0, len(clean), MAX_INSTRUMENTS_PER_SOCKET)]
            self._tickers = []

            for chunk in chunks:
                ticker = KiteTicker(api_key, access_token, reconnect=True, reconnect_max_tries=50, reconnect_max_delay=60)

                def on_ticks(ws, ticks):
                    now = datetime.now(ZoneInfo("Asia/Kolkata")).isoformat()
                    with self._lock:
                        if ws not in self._tickers:
                            return
                        for tick in ticks:
                            token = int(tick.get("instrument_token", 0))
                            if token in self._token_set:
                                record = dict(tick)
                                for key in ("exchange_timestamp", "last_trade_time"):
                                    record[key] = normalize_sdk_timestamp(record.get(key))
                                record["received_at"] = now
                                previous_tick = self._ticks.get(token, {})
                                old_exchange = timestamp(previous_tick.get("exchange_timestamp"))
                                new_exchange = timestamp(record.get("exchange_timestamp"))
                                if old_exchange is not None and (new_exchange is None or new_exchange < old_exchange):
                                    continue
                                self._ticks[token] = record
                                self._update_one_minute_candle(token, record)
                        self._status = "CONNECTED"
                        self._message = f"Receiving live ticks; {len(self._tickers)} WebSocket(s), {len(self._ticks):,} instruments updated."

                def on_connect(ws, response, subscribed=chunk):
                    with self._lock:
                        if ws not in self._tickers:
                            return
                    # Reconnect invalidates local sampled candle continuity.
                    with self._lock:
                        for token in subscribed:
                            self._ticks.pop(token,None)
                            self._candles.pop(token,None)
                            self._current_candles.pop(token,None)
                            self._last_cumulative_volume.pop(token,None)
                    ws.subscribe(subscribed)
                    ws.set_mode(ws.MODE_FULL, subscribed)
                    with self._lock:
                        self._status = "CONNECTED_NO_TICKS"
                        self._message = f"WebSocket connected; waiting for first tick. {len(self._tickers)} socket(s), {len(self._tokens):,} subscriptions (FULL mode: exchange timestamps)."

                def on_close(ws, code, reason):
                    with self._lock:
                        if ws not in self._tickers:
                            return
                        if self._status != "STOPPING":
                            self._status = "DISCONNECTED"
                            self._message = f"WebSocket closed: {code} {reason}"

                def on_error(ws, code, reason):
                    with self._lock:
                        if ws not in self._tickers:
                            return
                        self._status = "ERROR"
                        self._message = f"WebSocket error: {code} {reason}"

                ticker.on_ticks = on_ticks
                ticker.on_connect = on_connect
                ticker.on_close = on_close
                ticker.on_error = on_error
                self._tickers.append(ticker)
                try:
                    # The official client runs the shared Twisted reactor in a background thread.
                    ticker.connect(threaded=True)
                except Exception as exc:
                    with self._lock:
                        self._status = "ERROR"
                        self._message = f"{type(exc).__name__}: {exc}"
                    raise
            self._started_at = datetime.now(ZoneInfo("Asia/Kolkata")).isoformat(timespec="seconds")

    def _update_one_minute_candle(self, token: int, tick: dict[str, Any]):
        """Build 1-minute OHLCV bars from ticks; volume uses cumulative-volume deltas."""
        stamp = tick.get("last_trade_time") 
        if not isinstance(stamp, datetime):
            return
        if not evaluate_tick(tick, datetime.now(ZoneInfo("Asia/Kolkata")))["trade_fresh"]:
            return
        if stamp.tzinfo is None:
            stamp = normalize_sdk_timestamp(stamp)
        stamp = stamp.astimezone(ZoneInfo("Asia/Kolkata"))
        age = (datetime.now(ZoneInfo("Asia/Kolkata")) - stamp).total_seconds()
        if not -CLOCK_SKEW_SECONDS <= age <= FRESH_SECONDS:
            return
        bucket = stamp.replace(second=0, microsecond=0)
        price = tick.get("last_price")
        if price is None:
            return
        try:
            price = float(price)
            if not (price > 0):
                return
        except (TypeError, ValueError):
            return
        cumulative = tick.get("volume_traded")
        try:
            cumulative = int(cumulative) if cumulative is not None else None
        except (TypeError, ValueError):
            cumulative = None
        current = self._current_candles.get(token)
        if current is not None and bucket < current["Datetime"]:
            return
        previous = self._last_cumulative_volume.get(token)
        delta = max(0, cumulative - previous) if cumulative is not None and previous is not None and cumulative >= previous else 0
        if cumulative is not None:
            self._last_cumulative_volume[token] = cumulative
        if current is None or current["Datetime"] != bucket:
            if current is not None:
                self._candles.setdefault(token, []).append(current)
                self._candles[token] = self._candles[token][-1500:]
            current = {"Datetime": bucket, "Open": price, "High": price, "Low": price,
                       "Close": price, "Volume": delta}
            self._current_candles[token] = current
        else:
            current["High"] = max(current["High"], price)
            current["Low"] = min(current["Low"], price)
            current["Close"] = price
            current["Volume"] += delta

    def tick_snapshot(self, token):
        with self._lock:
            return dict(self._ticks.get(int(token), {}))

    def tick_and_candles(self, token):
        # Copy the matching tick and candle records atomically; pandas work stays
        # outside the socket lock so analysis does not stall incoming WebSocket ticks.
        with self._lock:
            tick = dict(self._ticks.get(int(token), {}))
            rows = self._candle_rows(token, True)
        return tick, self._candle_frame(rows)

    def candle_count(self, token):
        with self._lock:
            return len(self._candles.get(int(token), [])) + int(int(token) in self._current_candles)

    def _candle_rows(self, token, include_current):
        rows = list(self._candles.get(int(token), []))
        current = self._current_candles.get(int(token))
        if include_current and current is not None:
            rows.append(dict(current))
        return rows

    def candle_snapshot(self, token: int, include_current: bool = True) -> pd.DataFrame:
        with self._lock:
            rows = self._candle_rows(token, include_current)
        return self._candle_frame(rows)

    @staticmethod
    def _candle_frame(rows):
        if not rows:
            return pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"])
        frame = pd.DataFrame(rows).drop_duplicates(subset=["Datetime"], keep="last")
        frame = frame.set_index("Datetime").sort_index()
        return frame[["Open", "High", "Low", "Close", "Volume"]].astype(float)

    def stop(self):
        with self._lock:
            tickers = list(self._tickers)
            self._tickers = []
            self._tokens = []
            self._token_set.clear()
            self._ticks.clear()
            self._candles.clear()
            self._current_candles.clear()
            self._last_cumulative_volume.clear()
            self._status = "STOPPING"
            self._message = "Stopping WebSocket connections…"
        for ticker in tickers:
            try:
                ticker.close()
            except Exception:
                pass
        with self._lock:
            self._status = "DISCONNECTED"
            self._message = "WebSocket stopped by user."

    def snapshot(self) -> tuple[str, str, dict[int, dict[str, Any]], list[int]]:
        with self._lock:
            return self._status, self._message, dict(self._ticks), list(self._tokens)

    def clear(self):
        with self._lock:
            self._ticks.clear()


def fetch_historical_candles(api_key: str, access_token: str, instrument_token: int, days: int = 60, interval: str = "minute") -> pd.DataFrame:
    """Fetch on-demand historical candles for a selected instrument only."""
    kite = make_kite(api_key, access_token)
    global _LAST_HISTORY
    end = datetime.now(ZoneInfo("Asia/Kolkata"))
    start = end - timedelta(days=int(days))
    limits = {"minute": 59, "3minute": 99, "5minute": 99, "10minute": 99,
              "15minute": 199, "30minute": 199, "60minute": 399, "day": 365}
    if interval not in limits or days <= 0:
        raise ValueError("Unsupported historical request")
    rows = []
    cursor = start
    while cursor < end:
        chunk_end = min(end, cursor + timedelta(days=limits[interval]))
        with _HISTORY_LOCK:
            time.sleep(max(0, 0.36 - (time.monotonic() - _LAST_HISTORY)))
            _LAST_HISTORY = time.monotonic()
        rows.extend(kite.historical_data(int(instrument_token), cursor, chunk_end, interval, continuous=False, oi=False) or [])
        cursor = chunk_end
    if not rows:
        return pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"])
    frame = pd.DataFrame(rows)
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce", utc=True).dt.tz_convert("Asia/Kolkata")
    frame = frame.dropna(subset=["date"]).drop_duplicates("date", keep="last").set_index("date").sort_index()
    frame = frame.rename(columns={"open":"Open", "high":"High", "low":"Low", "close":"Close", "volume":"Volume"})
    return frame[["Open", "High", "Low", "Close", "Volume"]].apply(pd.to_numeric, errors="coerce").dropna(subset=["Open", "High", "Low", "Close"])
