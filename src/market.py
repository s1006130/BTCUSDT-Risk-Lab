"""Read-only Bybit V5. No account endpoints or configurable hosts."""

import hashlib
import json
import random
import re
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal as D
from decimal import InvalidOperation
from email.utils import parsedate_to_datetime
from threading import Lock

import httpx

BASE = "https://api.bybit.com/v5/market/"
REVISION = "UTA-2026-10-15"
POPULAR = [
    "BTCUSDT",
    "ETHUSDT",
    "SOLUSDT",
    "BNBUSDT",
    "XRPUSDT",
    "DOGEUSDT",
    "ADAUSDT",
    "AVAXUSDT",
    "LINKUSDT",
    "DOTUSDT",
]
INTERVALS = {"1m": "1", "5m": "5", "15m": "15", "1h": "60", "1d": "D"}
ENDPOINTS = {"instruments-info", "risk-limit", "tickers", "kline", "mark-price-kline"}


class MarketError(Exception):
    pass


def num(value, positive=True):
    if isinstance(value, bool) or not isinstance(value, (str, D, int)):
        raise ValueError
    if not re.fullmatch(r"-?\d{1,18}(?:\.\d{1,18})?", str(value)):
        raise ValueError
    n = D(value)
    if not n.is_finite() or (positive and n <= 0):
        raise ValueError
    return n


def symbol_ok(s):
    return isinstance(s, str) and bool(re.fullmatch(r"[A-Z0-9_]{1,36}USDT", s))


@dataclass(frozen=True)
class InstrumentSpec:
    symbol: str
    base: str
    tick: D
    min_price: D
    max_price: D
    qty_step: D
    min_qty: D
    min_notional: D
    min_leverage: D
    max_leverage: D
    leverage_step: D


@dataclass(frozen=True)
class RiskTier:
    id: int
    cap: D
    mmr: D
    imr: D
    max_leverage: D
    deduction: D


@dataclass(frozen=True)
class TickerSnapshot:
    symbol: str
    mark: D
    last: D
    index: D
    change: D
    funding: D | None
    next_at: float | None
    exchange_time: float
    retrieved_at: float
    quality: str = "FRESH"


@dataclass(frozen=True)
class RuleSnapshot:
    spec: InstrumentSpec
    tiers: tuple[RiskTier, ...]
    retrieved_at: float
    expires_at: float
    version: str
    source: str = BASE
    revision: str = REVISION


@dataclass(frozen=True)
class Batch:
    data: dict
    exchange_time: float = 0
    retrieved_at: float = 0
    expires_at: float = 0
    error: str = ""
    source: str = ""
    schema: str = "v5.1"

    def valid(self, now):
        return bool(
            self.data
            and not self.error
            and self.exchange_time - 5 <= now <= self.expires_at
        )

    def ticker(self, symbol, now):
        t = self.data.get(symbol)
        return replace(t, quality="STALE") if t and not self.valid(now) else t


def instrument(row):
    s = row["symbol"]
    if (
        (row["contractType"], row["status"], row["settleCoin"], row["quoteCoin"])
        != ("LinearPerpetual", "Trading", "USDT", "USDT")
        or not symbol_ok(s)
        or row.get("isPreListing")
    ):
        return None
    p, q, lev = row["priceFilter"], row["lotSizeFilter"], row["leverageFilter"]
    spec = InstrumentSpec(
        s,
        row["baseCoin"],
        num(p["tickSize"]),
        num(p["minPrice"]),
        num(p["maxPrice"]),
        num(q["qtyStep"]),
        num(q["minOrderQty"]),
        num(q["minNotionalValue"]),
        num(lev["minLeverage"]),
        num(lev["maxLeverage"]),
        num(lev["leverageStep"]),
    )
    if (
        not isinstance(spec.base, str)
        or not spec.base
        or spec.max_price < spec.min_price
        or spec.min_leverage > spec.max_leverage
    ):
        raise ValueError
    return spec


def ticker(row, stamp, now):
    next_at = row.get("nextFundingTime")
    funding = row.get("fundingRate")
    if next_at and not stamp - 60 <= int(next_at) / 1000 <= stamp + 86400:
        raise ValueError
    return TickerSnapshot(
        row["symbol"],
        num(row["markPrice"]),
        num(row["lastPrice"]),
        num(row["indexPrice"]),
        num(row["price24hPcnt"], False),
        num(funding, False) if funding not in ("", None) else None,
        int(next_at) / 1000 if next_at else None,
        stamp,
        now,
    )


def tiers(rows, symbol):
    result: list[RiskTier] = []
    for row in sorted(rows, key=lambda a: num(a["riskLimitValue"])):
        lowest = not result
        if row["symbol"] != symbol or row["isLowestRisk"] != int(lowest):
            raise MarketError("ERR_TIER_UNSUPPORTED")
        deduction = row["mmDeduction"]
        t = RiskTier(
            int(row["id"]),
            num(row["riskLimitValue"]),
            num(row["maintenanceMargin"]),
            num(row["initialMargin"]),
            num(row["maxLeverage"]),
            D(0)
            if deduction == ""
            and (
                lowest
                or (
                    result[-1].deduction == 0
                    and result[-1].mmr == num(row["maintenanceMargin"])
                )
            )
            else num(deduction, False),
        )
        if not (
            t.id > 0
            and 0 < t.mmr <= t.imr <= 1
            and t.deduction >= 0
            and t.max_leverage >= 1
        ):
            raise ValueError
        if lowest and t.deduction != 0:
            raise ValueError
        if result and (
            result[-1].cap >= t.cap
            or result[-1].mmr > t.mmr
            or any(a.id == t.id for a in result)
        ):
            raise ValueError
        result.append(t)
    return tuple(result)


def candles(rows, stamp):
    out = {}
    for r in rows:
        start = int(r[0]) / 1000
        o, h, low, c = map(num, r[1:5])
        if (
            not (0 < start <= stamp and low <= min(o, c) <= max(o, c) <= h)
            or start in out
        ):
            raise ValueError
        out[start] = (o, h, low, c)
    return dict(sorted(out.items()))


def retry_after(value):
    try:
        return max(60, int(value))
    except ValueError:
        try:
            return max(
                60, (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds()
            )
        except (TypeError, ValueError, OverflowError):
            return 60


class Market:
    """One process-wide instance. Only public immutable data enters this cache."""

    def __init__(self, client=None, clock=time.time):
        self.client = client or httpx.Client(timeout=httpx.Timeout(8, connect=3))
        self.clock = clock
        self.cache: dict[tuple, tuple[float, Batch]] = {}
        self.locks: dict[tuple, Lock] = {}
        self.guard = Lock()
        self.blocked_until = 0.0
        self.block_reason = ""

    def _request(self, endpoint, params):
        for attempt in range(2):
            if self.clock() < self.blocked_until:
                raise MarketError(self.block_reason)
            try:
                r = self.client.get(BASE + endpoint, params=params)
                if r.status_code in (403, 429):
                    delay = retry_after(r.headers.get("Retry-After", "60"))
                    self.blocked_until = self.clock() + max(
                        delay, 600 if r.status_code == 403 else 60
                    )
                    self.block_reason = f"HTTP {r.status_code} · 已暫停請求"
                    raise MarketError(self.block_reason)
                if r.status_code != 200:
                    if r.status_code < 500 or attempt:
                        raise MarketError(f"HTTP {r.status_code}")
                else:
                    d = json.loads(r.content, parse_float=D)
                    code = d["retCode"]
                    if type(code) is not int or code != 0:
                        msg = f"retCode {code}" if type(code) is int else "回應格式錯誤"
                        if code in (10006, 10429, 10009):
                            self.block_reason = msg
                            self.blocked_until = self.clock() + retry_after(
                                r.headers.get("Retry-After", "60")
                            )
                        raise MarketError(msg)
                    result = d["result"]
                    if result["category"] != "linear" or not isinstance(
                        result["list"], list
                    ):
                        raise ValueError
                    if params.get("symbol") != result.get(
                        "symbol", params.get("symbol")
                    ):
                        raise ValueError
                    stamp = int(d["time"]) / 1000
                    if stamp <= 0 or stamp > self.clock() + 5:
                        raise MarketError("交易所時間異常")
                    return result, stamp
            except httpx.TransportError as exc:
                if attempt:
                    raise MarketError("網路或 TLS 連線失敗") from exc
            time.sleep(0.25 * 2**attempt + random.uniform(0, 0.1))
        raise MarketError("連線失敗")

    def _load(self, path, symbol, interval, max_age):
        params = {"category": "linear"}
        if symbol:
            params["symbol"] = symbol
        if interval:
            params.update(interval=interval, limit="120")
        if path == "instruments-info":
            params["limit"] = "1000"
        rows = []
        seen = set()
        stamps = []
        for _ in range(15):
            result, stamp = self._request(path, params)
            stamps.append(stamp)
            rows.extend(result["list"])
            cursor = result.get("nextPageCursor", "")
            if not cursor:
                break
            if not isinstance(cursor, str) or cursor in seen or len(cursor) > 2048:
                raise MarketError("分頁游標異常")
            seen.add(cursor)
            params["cursor"] = cursor
        else:
            raise MarketError("分頁超限")
        stamp = min(stamps)
        now = self.clock()
        data: dict = {}
        if path == "risk-limit":
            if rows:
                data[symbol] = tiers(rows, symbol)
        elif interval:
            if result["symbol"] != symbol:
                raise ValueError
            data = candles(rows, stamp)
        else:
            for row in rows:
                try:
                    if not symbol_ok(row["symbol"]):
                        continue
                    record = (
                        instrument(row)
                        if path == "instruments-info"
                        else ticker(row, stamp, now)
                    )
                    if record:
                        if record.symbol in data:
                            raise MarketError("重複商品")
                        data[record.symbol] = record
                except (KeyError, TypeError, InvalidOperation, ValueError):
                    # Exclude an incomplete symbol, never fill its fields with another price.
                    continue
        if not data:
            raise MarketError("回應缺少可用資料")
        expires = min(now, stamp) + max_age
        if now > expires:
            raise MarketError("交易所快照已過期")
        return Batch(data, stamp, now, expires, source=BASE + path)

    def read(self, path, symbol="", interval="", force=False):
        if path not in ENDPOINTS or (
            path in ("risk-limit", "kline", "mark-price-kline")
            and not symbol_ok(symbol)
        ):
            raise ValueError("不支援的市場請求")
        if path.endswith("kline") and interval not in INTERVALS.values():
            raise ValueError("不支援的週期")
        ttl, age = {
            "tickers": (7, 30),
            "instruments-info": (600, 900),
            "risk-limit": (180, 900),
        }.get(path, (40, 120))
        key = (path, symbol, interval)
        with self.guard:
            lock = self.locks.setdefault(key, Lock())
        with lock:
            until, old = self.cache.get(key, (0.0, Batch({})))
            now = self.clock()
            if now < self.blocked_until:
                return replace(old, error=self.block_reason)
            if now < until and (not force or now - old.retrieved_at < 2 or old.error):
                return old
            try:
                batch = self._load(path, symbol, interval, age)
            except (
                MarketError,
                ValueError,
                KeyError,
                TypeError,
                IndexError,
                AttributeError,
                OverflowError,
                InvalidOperation,
            ) as e:
                msg = str(e) if isinstance(e, MarketError) else "回應格式錯誤"
                batch = replace(old, error=msg)
                ttl = 7
            self.cache[key] = (self.clock() + ttl, batch)
            return batch

    def rules(self, catalog, symbol):
        if not catalog.valid(self.clock()) or symbol not in catalog.data:
            raise MarketError(catalog.error or "ERR_RULE_STALE")
        batch = self.read("risk-limit", symbol)
        if not batch.valid(self.clock()):
            raise MarketError(batch.error or "ERR_RULE_STALE")
        spec = catalog.data[symbol]
        items = batch.data[symbol]
        version = hashlib.sha256(repr((REVISION, spec, items)).encode()).hexdigest()
        return RuleSnapshot(
            spec,
            items,
            batch.retrieved_at,
            min(batch.expires_at, catalog.expires_at),
            version,
        )
