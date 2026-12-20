"""Explicit live smoke. Run separately from deterministic pytest."""

import time
from datetime import UTC, datetime

from src.market import BASE, POPULAR, Market, MarketError


def stamp(t):
    return datetime.fromtimestamp(t, UTC).isoformat()


def main():
    market = Market()
    specs = market.read("instruments-info")
    print(BASE, "category=linear · timestamps UTC")
    print("instruments-info", stamp(specs.exchange_time), len(specs.data), specs.error)
    rules = {}
    for s in POPULAR:
        try:
            r = market.rules(specs, s)
            t = r.tiers[0]
            print(
                "risk-limit",
                s,
                stamp(r.retrieved_at),
                "tick/qtyStep/tier/cap/mmr/imr/deduction/maxLev",
                r.spec.tick,
                r.spec.qty_step,
                t.id,
                t.cap,
                t.mmr,
                t.imr,
                t.deduction,
                t.max_leverage,
                r.version[:12],
            )
            rules[s] = r
        except MarketError as exc:
            print(s, exc)
    assert len(rules) >= 5 and all(s in rules for s in POPULAR[:3])
    last = 0
    for i in range(3):
        if i:
            time.sleep(10)
        b = market.read("tickers")
        print(
            "tickers",
            stamp(b.exchange_time),
            "retrieved",
            stamp(b.retrieved_at),
            b.error,
        )
        assert b.valid(time.time()) and b.exchange_time > last
        last = b.exchange_time
        for s in rules:
            t = b.data[s]
            print(
                s,
                "mark/last/index/24hRatio/fundingRatio",
                t.mark,
                t.last,
                t.index,
                t.change,
                t.funding,
            )
    for path in ("mark-price-kline", "kline"):
        k = market.read(path, "BTCUSDT", "15")
        print(path, "BTCUSDT 15m", stamp(k.exchange_time), len(k.data), k.error)
        assert k.valid(time.time()) and len(k.data) == 120


if __name__ == "__main__":
    main()
