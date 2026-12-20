"""Treat all open positions as of a single ticker batch. No private caches."""

import time
from decimal import Decimal as D
from decimal import localcontext

from src.domain import RiskResult, calculate
from src.market import MarketError
from src.persistence import decode


def portfolio(rows, market, ticks, alert, clock=time.time):
    active = [row for row in rows if row["state"] == "OPEN"]
    rules = {}
    specs = market.read("instruments-info")
    for row in active:
        symbol = row["symbol"]
        try:
            rules[symbol] = market.rules(specs, symbol)
        except MarketError:
            rules[symbol] = None
    now = clock()
    result = {}
    for row in active:
        rec = decode(row)
        s = rec.position.symbol
        result[row["id"]] = calculate(
            rec.position, ticks.ticker(s, now), rules[s], rec.fee, now=now, alert=alert
        )
    return result


def totals(results: dict) -> tuple[int, int, int, D | None]:
    risks: list[RiskResult] = list(results.values())
    unknown = sum(not r.ok for r in risks)
    near = sum(r.status == "接近" for r in risks)
    touched = sum(r.status == "已觸及" for r in risks)
    if not risks or unknown or len({r.snapshot_at for r in risks}) != 1:
        return near, touched, unknown, None
    with localcontext() as ctx:
        ctx.prec = 90
        return (
            near,
            touched,
            unknown,
            sum((r.pnl for r in risks if r.pnl is not None), start=D(0)),
        )
