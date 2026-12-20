"""Requires an empty, migrated *test* database with restricted role."""

import os
import time
from dataclasses import replace
from decimal import Decimal as D
from uuid import uuid4

import pytest

from src.auth import Identity
from src.domain import FeeInput, MarginPlan, Position
from src.persistence import Repository, StorageError, decode
from src.records import Record

pytestmark = pytest.mark.skipif(
    not os.getenv("LAB_TEST_DSN"), reason="PostgreSQL integration needs LAB_TEST_DSN"
)


def record(symbol="BTCUSDT"):
    p = Position(symbol, "Long", D("100"), D("1"), D("5"), D("2"), True)
    return Record(
        p, FeeInput(D(".0004"), time.time()), time.time() - 100, notes="=private"
    )


@pytest.fixture
def pair():
    a, b = [
        Repository(
            os.environ["LAB_TEST_DSN"],
            Identity("https://auth.invalid", str(uuid4()), time.time() + 1000),
        )
        for _ in range(2)
    ]
    try:
        yield a, b
    finally:
        a.erase()
        b.erase()


def test_isolation(pair):
    a, b = pair
    r = a.create(record())
    assert a.get(r["id"])["symbol"] == "BTCUSDT"
    for op in (
        lambda: b.get(r["id"]),
        lambda: b.delete(r),
        lambda: b.close(r),
        lambda: b.edit(r, record()),
        lambda: b.add_margin(r, D(10)),
        lambda: b.plan(r, plan()),
    ):
        with pytest.raises(StorageError):
            op()
    assert (
        b.history(r["id"]) == ([], [])
        and not b.positions()
        and b"private" not in b.export()
    )
    assert b"'=private" in a.export()
    # Even a query missing the application predicate must see nothing.
    with b._tx() as (db, _):
        assert not db.execute("SELECT * FROM lab.positions").fetchall()
        assert not db.execute("SELECT * FROM lab.position_events").fetchall()
        assert not db.execute(
            "SELECT * FROM lab.users WHERE id=%s", (r["owner_id"],)
        ).fetchall()
    a.save_watch(["ETHUSDT", "SOLUSDT"])
    assert not b.watch() and len(a.watch()) == 2
    b.create(record())
    a.erase()
    assert len(b.positions()) == 1 and not a.watch() and not a.positions()


def plan():
    return MarginPlan(
        True,
        "OK",
        "target",
        D(71),
        D(80),
        D(9),
        D(11),
        D(71),
        D(".01"),
        True,
        False,
        "rule",
        time.time(),
    )


def test_transactions(pair):
    a, _ = pair
    r = a.create(record())
    with pytest.raises(StorageError):
        a.create(record())
    edited = a.edit(r, replace(record(), notes="reviewed"))
    with pytest.raises(StorageError):
        a.edit(r, record())
    saved = a.plan(edited, plan())
    assert (
        saved["extra_margin"] == 2
        and saved["entry_price"] == 100
        and saved["target_lp"] == 71
    )
    plus = a.add_margin(saved, D("1.50"))
    assert decode(plus).position.extra == D("3.50")
    closed = a.close(plus)
    assert closed["state"] == "CLOSED" and closed["closed_at"]
    events, plans = a.history(r["id"])
    assert len(plans) == 1
    assert [e["event_type"] for e in events] == [
        "CLOSE",
        "ADD_MARGIN",
        "SET_TARGET",
        "EDIT",
        "CREATE",
    ]
    with pytest.raises(StorageError):
        a.add_margin(closed, D(1))
    a.delete(closed)
    assert a.history(r["id"]) == ([], []) and not a.positions()
