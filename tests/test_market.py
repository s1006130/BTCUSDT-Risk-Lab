import httpx
import pytest

from src.market import Market, tiers

NOW = 1800000000
SYMBOL = "BTCUSDT"
ROW = dict(
    symbol=SYMBOL,
    markPrice="100",
    lastPrice="99",
    indexPrice="101",
    price24hPcnt="0.02",
)


def response(rows=None, **changes):
    d = dict(
        retCode=0,
        time=NOW * 1000,
        result=dict(category="linear", list=[ROW] if rows is None else rows),
    )
    return httpx.Response(200, json=d | changes)


def feed(*items):
    clock = [NOW]
    hits = []

    def get(req):
        hits.append(req)
        assert req.method == "GET" and req.url.host == "api.bybit.com"
        item = items[len(hits) - 1]
        if isinstance(item, Exception):
            raise item
        return item

    return (
        Market(httpx.Client(transport=httpx.MockTransport(get)), lambda: clock[0]),
        hits,
        clock,
    )


@pytest.mark.parametrize(
    "bad",
    [
        response(retCode=10001),
        response(time=(NOW + 6) * 1000),
        response(time=(NOW - 31) * 1000),
        response([ROW | {"markPrice": "NaN"}]),
        response([ROW | {"markPrice": "0"}]),
        response(result={"category": "inverse", "list": [ROW]}),
        httpx.Response(200, text="oops"),
        response([]),
    ],
)
def test_reject(bad):
    market, _, _ = feed(bad)
    b = market.read("tickers")
    assert not b.data and b.error


@pytest.mark.parametrize("status", [403, 429])
def test_backoff(status):
    m, hits, clock = feed(
        response(),
        httpx.Response(status, headers={"Retry-After": "700"}),
        response(time=(NOW + 709) * 1000),
    )
    b = m.read("tickers")
    t = b.data[SYMBOL]
    assert (t.mark, t.last, t.index, t.change * 100) == (100, 99, 101, 2)
    assert b.valid(NOW + 30) and not b.valid(NOW + 31)
    assert m.read("tickers") is b
    clock[0] += 8
    bad = m.read("tickers")
    assert bad.ticker(SYMBOL, clock[0]).quality == "STALE"
    assert not bad.valid(clock[0]) and bad.retrieved_at == NOW
    clock[0] += 600
    assert str(status) in m.read("instruments-info").error and len(hits) == 2
    clock[0] = NOW + 709
    assert m.read("tickers").valid(clock[0])


def test_cursor():
    r = response(result=dict(category="linear", list=[], nextPageCursor="abc"))
    m, h, _ = feed(r, r)
    assert "游標" in m.read("instruments-info").error and len(h) == 2


@pytest.mark.parametrize(
    "item",
    [httpx.ConnectError("TLS"), httpx.ReadTimeout("timeout"), httpx.Response(503)],
)
def test_retry(monkeypatch, item):
    monkeypatch.setattr("src.market.time.sleep", lambda n: None)
    m, h, _ = feed(item, item)
    assert m.read("tickers").error and len(h) == 2


def test_deduction():
    row = dict(
        symbol=SYMBOL,
        riskLimitValue="10",
        id=1,
        initialMargin="0.02",
        maintenanceMargin="0.01",
        isLowestRisk=1,
        maxLeverage="50",
        mmDeduction="",
    )
    next_row = row | dict(id=2, isLowestRisk=0, riskLimitValue="20")
    assert tiers([row, next_row], SYMBOL)[1].deduction == 0
    with pytest.raises(ValueError):
        tiers([row, next_row | dict(maintenanceMargin="0.015")], SYMBOL)


def test_kline_time_order_and_validation():
    row = [str(NOW * 1000), "2", "3", "1", "2.5"]
    past = [str((NOW - 60) * 1000), *row[1:]]

    def k(items, symbol=SYMBOL):
        return response(result=dict(category="linear", symbol=symbol, list=items))

    m, _, _ = feed(k([row, past]), k([row], "ETHUSDT"), k([row, row]))
    assert list(m.read("kline", SYMBOL, "1").data) == [NOW - 60, NOW]
    assert m.read("kline", SYMBOL, "5").error
    assert m.read("mark-price-kline", SYMBOL, "15").error
    with pytest.raises(ValueError):
        m.read("kline", "https://invalid", "1")


def test_pages_and_invalid_contracts():
    first = response(result=dict(category="linear", list=[], nextPageCursor="more"))
    data = dict(
        symbol=SYMBOL,
        baseCoin="BTC",
        quoteCoin="USDT",
        settleCoin="USDT",
        status="Trading",
        contractType="LinearPerpetual",
        priceFilter=dict(minPrice="0.1", maxPrice="100000", tickSize="0.1"),
        lotSizeFilter=dict(qtyStep="0.1", minOrderQty="1", minNotionalValue="1"),
        leverageFilter=dict(minLeverage="1", maxLeverage="50", leverageStep="0.01"),
    )
    m, h, _ = feed(
        first,
        response(
            [
                data,
                data | {"status": "Closed", "symbol": "ETHUSDT"},
                data | {"contractType": "LinearFutures", "symbol": "SOLUSDT"},
            ]
        ),
    )
    batch = m.read("instruments-info")
    assert list(batch.data) == [SYMBOL] and h[1].url.params["cursor"] == "more"
    assert not batch.valid(NOW + 901)
    with pytest.raises(ValueError):
        m.read("positions")


def test_first_failure_then_recovery():
    m, h, clock = feed(response(retCode=10006), response(time=(NOW + 75) * 1000))
    assert not m.read("tickers").data
    assert not m.read("tickers").data and len(h) == 1
    clock[0] += 75
    assert m.read("tickers").valid(clock[0])
