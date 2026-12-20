from dataclasses import replace
from decimal import Decimal as D
from fractions import Fraction as F

import pytest

from src.domain import FeeInput, Position, amount, calculate, required_margin
from src.market import InstrumentSpec, RiskTier, RuleSnapshot, TickerSnapshot

NOW = 1800000000
P = Position("BTCUSDT", "Long", D(40000), D(1), D(50), D(3000), True)
FEE = FeeInput(D(".00055"), NOW)
T = TickerSnapshot(P.symbol, D(40000), D(35000), D(40500), D(0), None, None, NOW, NOW)
SPEC = InstrumentSpec(
    P.symbol,
    "BTC",
    D(".1"),
    D(".1"),
    D(1000000),
    D(".001"),
    D(".001"),
    D(5),
    D(1),
    D(100),
    D(".01"),
)
A = RiskTier(1, D(50000), D(".005"), D(".01"), D(100), D(0))
B = RiskTier(2, D(100000), D(".01"), D(".02"), D(50), D(250))
R = RuleSnapshot(SPEC, (A, B), NOW, NOW + 900, "v")


def risk(p=P, t=T, r=R, f=FEE):
    return calculate(p, t, r, f, now=NOW)


def test_official():
    a = risk()
    assert a.display == D("36380.25")
    assert a.mark == 40000 and a.pnl == 0 and a.status == "未觸及"
    assert a.distance.quantize(D(".000001")) == D(".090494")


def oracle(p, f, tier):
    # Independent rational implementation, no rounding or Decimal operations.
    value = F(p.entry) * F(p.quantity)
    initial = value / F(p.leverage)
    if p.side == "Long":
        return (value - initial - F(p.extra) / (1 - F(f.rate)) - F(tier.deduction)) / (
            F(p.quantity) * (1 - F(tier.mmr))
        )
    return (value + initial + F(p.extra) / (1 + F(f.rate)) + F(tier.deduction)) / (
        F(p.quantity) * (1 + F(tier.mmr))
    )


@pytest.mark.parametrize("side", ["Long", "Short"])
@pytest.mark.parametrize(
    "sym,price,step,mmr,rate",
    [
        ("ETHUSDT", "2400", ".01", ".005", ".00055"),
        ("SOLUSDT", "140", ".1", ".01", ".0007"),
    ],
)
@pytest.mark.parametrize("mode", ["target", "stress"])
def test_crosscheck(side, sym, price, step, mmr, rate, mode):
    p = replace(
        P,
        symbol=sym,
        entry=D(price),
        quantity=D(2),
        leverage=D(7),
        extra=D("1.78"),
        side=side,
    )
    f = replace(FEE, rate=D(rate))
    t = replace(T, symbol=sym, mark=p.entry + D(1))
    tier = replace(A, mmr=D(mmr))
    r = replace(R, spec=replace(SPEC, symbol=sym, qty_step=D(step)), tiers=(tier,))
    res = risk(p, t, r, f)
    assert abs(F(res.lp) - oracle(p, f, tier)) < F(1, 10**60)
    assert res.pnl == (2 if side == "Long" else -2)
    goal = p.entry * (D(".7") if side == "Long" else D("1.3"))
    plan = required_margin(p, t, r, f, goal, mode, now=NOW)
    assert (
        plan.ok
        and plan.added > 0
        and plan.one_step_less_met is False
        and p.extra == D("1.78")
    )
    for delta, want in [(plan.added, True), (plan.added - D(".01"), False)]:
        lp = oracle(replace(p, extra=p.extra + delta), f, tier)
        diff = (lp - F(goal)) * (1 if side == "Short" else -1)
        assert (diff >= 0 if mode == "target" else diff > 0) == want


@pytest.mark.parametrize("side,goal", [("Long", 38000), ("Short", 42000)])
def test_equality(side, goal):
    p = replace(P, side=side, extra=D(0))
    fee = replace(FEE, rate=D(0))

    def solve(mode, t=T, target=D(goal)):
        return required_margin(p, t, R, fee, target, mode, now=NOW)

    equal = solve("target")
    strict = solve("stress")
    assert equal.resultant_lp == goal and strict.added == equal.added + D(".01")
    assert solve("target", target=T.mark).reason_code == "TARGET_ALREADY_MET"
    touched = replace(T, mark=D(goal))
    assert risk(replace(p, extra=equal.total), touched, R, fee).status == "已觸及"
    assert solve("target", touched).reason_code == "ERR_ALREADY_TOUCHED"
    assert solve("target", target=D(0)).reason_code == "ERR_INPUT"
    assert solve("target", target=D(51000)).reason_code == "ERR_TIER_UNSUPPORTED"


@pytest.mark.parametrize(
    "bad", ["NaN", "Infinity", "-1", "1e2", "0", "", "0.0000000000000000001", "1" * 40]
)
def test_amount(bad):
    with pytest.raises(ValueError):
        amount(bad)


def test_tiers():
    assert risk(t=replace(T, mark=D(50000))).tier_id == 1
    assert risk(t=replace(T, mark=D("50000.01"))).reason_code == "ERR_TIER_UNSUPPORTED"
    p = replace(P, entry=D(70000))
    t = replace(T, mark=D(68500))
    x = risk(p, t)
    assert x.tier_id == 2 and abs(F(x.lp) - oracle(p, FEE, B)) < F(1, 10**60)
    assert (
        risk(p, t, replace(R, tiers=(A, replace(B, deduction=D(0))))).reason_code
        == "ERR_TIER_UNSUPPORTED"
    )
    assert not risk(replace(P, tier_hint=2)).ok
    assert not risk(t=replace(T, mark=D(110000))).ok
    assert not risk(replace(P, side="Short", entry=D(49000))).ok


@pytest.mark.parametrize(
    "kwargs,code",
    [
        ({"p": replace(P, extra=D("40000"))}, "ERR_NO_SOLUTION"),
        ({"p": replace(P, confirmed=False)}, "ERR_MARGIN_MODE"),
        ({"p": replace(P, quantity=D(".0001"))}, "ERR_INPUT"),
        ({"p": replace(P, leverage=D("2.001"))}, "ERR_INPUT"),
        ({"p": replace(P, entry=D("NaN"))}, "ERR_INPUT"),
        ({"p": replace(P, extra=D("-1"))}, "ERR_INPUT"),
        ({"f": None}, "ERR_FEE_UNKNOWN"),
        ({"f": replace(FEE, rate=D(1))}, "ERR_FEE_UNKNOWN"),
        ({"t": replace(T, quality="STALE")}, "ERR_MARKET_STALE"),
        ({"t": replace(T, exchange_time=NOW - 31)}, "ERR_MARKET_STALE"),
        ({"r": replace(R, expires_at=NOW - 1)}, "ERR_RULE_STALE"),
        ({"t": replace(T, symbol="ETHUSDT")}, "ERR_UNSUPPORTED_CONTRACT"),
    ],
)
def test_refusal(kwargs, code):
    x = risk(**kwargs)
    assert not x.ok and x.lp is None and x.status == "未知" and x.reason_code == code


def test_exact_precision_and_stale_fee():
    p = replace(P, extra=D("0.000000000000000001"))
    plan = required_margin(
        p, T, R, replace(FEE, rate=D(0)), D(38000), "stress", now=NOW
    )
    assert plan.resultant_lp < D(38000) and plan.one_step_less_met is False
    assert plan.added == D("1390.00")
    assert not risk(f=replace(FEE, observed_at=NOW + 60)).ok
    assert (
        required_margin(P, T, R, FEE, D("0.1"), "target", now=NOW).reason_code
        == "ERR_NO_SOLUTION"
    )


@pytest.mark.parametrize(
    "broken",
    [
        replace(R, spec=replace(SPEC, max_price=D("NaN"))),
        replace(R, tiers=(replace(A, mmr=D("Infinity")),)),
        replace(R, tiers=(replace(A, imr=D("NaN")),)),
        replace(R, tiers=(replace(A, deduction=D("NaN")),)),
        replace(R, retrieved_at=NOW - 901, expires_at=NOW + 999),
    ],
)
def test_unreliable_rules(broken):
    assert not risk(r=broken).ok
    assert not required_margin(P, T, broken, FEE, D(38000), "target", now=NOW).ok
