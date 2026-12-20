"""New regression tests on the original SIM-20261209 code."""

from decimal import Decimal as D

import pytest

from src.risk_engine import apply_margin, calculate, compare

A = dict(
    direction="多",
    entry_price="100000",
    quantity="0.01",
    leverage="10",
    extra_margin="0",
    mark_price="90000",
)


def test_sim():
    a = calculate(**A)
    assert a["rule_version"] == "SIM-20261209"
    assert a["stress_status"] == "觸及"
    assert a["allocated_margin"] == D("100.495")
    assert a["min_extra_margin"] == D("4.50")
    assert a["one_step_less_status"] == "觸及"
    b = apply_margin(A)
    assert A["extra_margin"] == "0" and calculate(**b)["stress_status"] == "未觸及"
    assert compare(A, b)["liquidation_price"] < 0


@pytest.mark.parametrize(
    "put,code",
    [
        ({"direction": "空"}, "OK"),
        ({"quantity": "0.0001"}, "ERR_INPUT"),
        ({"entry_price": "NaN"}, "ERR_INPUT"),
        ({"quantity": "21"}, "ERR_TIER"),
        ({"leverage": "101"}, "ERR_INPUT"),
        ({"mark_price": "1.01"}, "ERR_INPUT"),
    ],
)
def test_inputs(put, code):
    assert calculate(**(A | put))["input_status"] == code
