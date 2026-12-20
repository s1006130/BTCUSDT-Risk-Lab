from dataclasses import replace
from decimal import Decimal as D

from src.domain import RiskResult
from src.tracking import totals


def test_totals_require_complete_snapshot():
    a = RiskResult(True, "OK", "接近", pnl=D("1.75"), snapshot_at=1234)
    b = replace(a, status="已觸及", pnl=D("-2.25"))
    assert totals({1: a, 2: b}) == (1, 1, 0, D("-0.50"))
    assert totals({1: a, 2: RiskResult(False, "ERR_RULE_STALE")}) == (1, 0, 1, None)
    assert totals({1: a, 2: replace(b, snapshot_at=1235)})[-1] is None
    assert totals({})[-1] is None
