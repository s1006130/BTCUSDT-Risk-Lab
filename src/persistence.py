"""One transaction per operation. No UI-supplied owner IDs or cached connections."""

import csv
import io
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal as D
from decimal import localcontext

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .auth import Identity
from .domain import FeeInput, Position, bounded
from .market import symbol_ok
from .records import Record


class StorageError(Exception):
    pass


def utc(ts):
    return datetime.fromtimestamp(ts, UTC) if ts else None


def decode(row):
    p = Position(
        row["symbol"],
        row["side"],
        row["entry_price"],
        row["quantity"],
        row["leverage"],
        row["extra_margin"],
        True,
        row["tier_hint"],
    )
    f = FeeInput(row["fee_rate"], row["fee_observed_at"].timestamp(), row["fee_source"])
    recorded = row["exchange_lp_observed_at"]
    return Record(
        p,
        f,
        row["opened_at"].timestamp(),
        row["exchange_lp"],
        recorded.timestamp() if recorded else None,
        row["notes"],
    )


def values(rec):
    rec.validate()
    p = rec.position
    return (
        p.side,
        p.entry,
        p.quantity,
        p.leverage,
        p.extra,
        p.tier_hint,
        rec.fee.rate,
        rec.fee.source,
        utc(rec.fee.observed_at),
        utc(rec.opened),
        rec.manual_lp,
        utc(rec.manual_at),
        rec.notes,
    )


def safe_csv(rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, quoting=csv.QUOTE_ALL)

    def cell(value):
        if isinstance(value, str) and value.lstrip().startswith(
            ("=", "+", "-", "@", "＝", "＋", "－", "＠")
        ):
            return "'" + value
        if isinstance(value, D):
            return format(value, "f")
        return value

    if rows:
        fields = [key for key in rows[0] if key != "owner_id"]
        writer.writerow(fields)
        writer.writerows([cell(row[k]) for k in fields] for row in rows)
    return stream.getvalue().encode("utf-8-sig")


class Repository:
    def __init__(self, dsn: str, identity: Identity):
        self._dsn = dsn
        self._identity = identity

    @contextmanager
    def _tx(self):
        identity = self._identity
        if time.time() >= identity.expiry:
            raise StorageError("ERR_AUTH")
        try:
            with psycopg.connect(
                self._dsn, connect_timeout=5, row_factory=dict_row
            ) as db:
                db.execute("SET LOCAL statement_timeout='7s'")
                role = db.execute("""SELECT NOT rolsuper AND NOT rolbypassrls AND NOT rolcreaterole AND NOT rolcreatedb
                    AND pg_has_role(current_user,'risk_lab_app','member')
                    AND (SELECT count(*)=5 FROM pg_class WHERE relnamespace='lab'::regnamespace
                    AND relname IN ('users','positions','position_events','margin_plans','watchlists')
                    AND relrowsecurity AND relforcerowsecurity AND relowner<>pg_roles.oid) AS restricted
                    FROM pg_roles WHERE rolname=current_user""").fetchone()
                if not role or not role["restricted"]:
                    raise StorageError("ERR_DB")
                who = (identity.issuer, identity.subject)
                db.execute(
                    "SELECT set_config('lab.issuer',%s,true),set_config('lab.subject',%s,true)",
                    who,
                )
                user = db.execute(
                    "SELECT id FROM lab.users WHERE issuer=%s AND subject=%s", who
                ).fetchone()
                if not user:
                    user = db.execute(
                        """INSERT INTO lab.users(issuer,subject) VALUES (%s,%s)
                        ON CONFLICT(issuer,subject) DO UPDATE SET last_seen_at=now() RETURNING id""",
                        who,
                    ).fetchone()
                if not user:
                    raise StorageError("ERR_AUTH")
                yield db, user["id"]
        except psycopg.errors.UniqueViolation:
            raise StorageError(
                "同一合約僅能有一筆開啟中的單向持倉。請編輯原紀錄。"
            ) from None
        except (psycopg.Error, OSError):
            raise StorageError("ERR_DB") from None

    def positions(self):
        with self._tx() as (db, owner):
            return db.execute(
                "SELECT * FROM lab.positions WHERE owner_id=%s ORDER BY updated_at DESC",
                (owner,),
            ).fetchall()

    def get(self, id):
        with self._tx() as (db, owner):
            r = db.execute(
                "SELECT * FROM lab.positions WHERE owner_id=%s AND id=%s", (owner, id)
            ).fetchone()
            if not r:
                raise StorageError("找不到紀錄")
            return r

    def history(self, id):
        with self._tx() as (db, owner):
            events = db.execute(
                "SELECT event_type, recorded_at, necessary_snapshot FROM lab.position_events WHERE owner_id=%s AND position_id=%s ORDER BY recorded_at DESC",
                (owner, id),
            ).fetchall()
            plans = db.execute(
                "SELECT * FROM lab.margin_plans WHERE owner_id=%s AND position_id=%s ORDER BY created_at DESC",
                (owner, id),
            ).fetchall()
            return events, plans

    @staticmethod
    def _event(db, owner, row, kind):
        if not row:
            raise StorageError("找不到紀錄或已有較新版本，請重新載入。")
        snapshot = {
            k: str(row[k])
            for k in (
                "version",
                "state",
                "side",
                "entry_price",
                "quantity",
                "leverage",
                "extra_margin",
                "fee_rate",
                "target_lp",
            )
        }
        db.execute(
            """INSERT INTO lab.position_events(owner_id,position_id,event_type,necessary_snapshot)
            VALUES (%s,%s,%s,%s)""",
            (owner, row["id"], kind, Jsonb(snapshot)),
        )
        return row

    def create(self, rec):
        args = values(rec)
        with self._tx() as (db, owner):
            row = db.execute(
                """INSERT INTO lab.positions(owner_id,symbol,side,entry_price,quantity,leverage,
              extra_margin,tier_hint,fee_rate,fee_source,fee_observed_at,opened_at,exchange_lp,exchange_lp_observed_at,notes)
              VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
                (owner, rec.position.symbol, *args),
            ).fetchone()
            return self._event(db, owner, row, "CREATE")

    def edit(self, old, rec):
        args = values(rec)
        with self._tx() as (db, owner):
            row = db.execute(
                """UPDATE lab.positions SET (side,entry_price,quantity,leverage,extra_margin,
              tier_hint,fee_rate,fee_source,fee_observed_at,opened_at,exchange_lp,exchange_lp_observed_at,notes)
              =(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s),
              target_lp=CASE WHEN side=%s THEN target_lp END,version=version+1,updated_at=now()
              WHERE owner_id=%s AND id=%s AND version=%s AND symbol=%s AND state='OPEN' RETURNING *""",
                (
                    *args,
                    rec.position.side,
                    owner,
                    old["id"],
                    old["version"],
                    rec.position.symbol,
                ),
            ).fetchone()
            return self._event(db, owner, row, "EDIT")

    def add_margin(self, old, amount):
        if not bounded(amount):
            raise ValueError("ERR_INPUT")
        with localcontext() as ctx:
            ctx.prec = 60
            if not bounded(old["extra_margin"] + amount):
                raise ValueError("ERR_INPUT")
        with self._tx() as (db, owner):
            row = db.execute(
                """UPDATE lab.positions SET extra_margin=extra_margin+%s,version=version+1,updated_at=now()
              WHERE owner_id=%s AND id=%s AND version=%s AND state='OPEN' RETURNING *""",
                (amount, owner, old["id"], old["version"]),
            ).fetchone()
            return self._event(db, owner, row, "ADD_MARGIN")

    def plan(self, old, plan):
        if (
            not plan.ok
            or not plan.target_met
            or not -5 <= time.time() - plan.ticker_at <= 30
        ):
            raise StorageError("方案無效或行情已過期，請重新試算。")
        with self._tx() as (db, owner):
            row = db.execute(
                """UPDATE lab.positions SET target_lp=CASE WHEN %s='target' THEN %s ELSE target_lp END,
              version=version+1,updated_at=now() WHERE owner_id=%s AND id=%s AND version=%s AND state='OPEN' RETURNING *""",
                (plan.mode, plan.target, owner, old["id"], old["version"]),
            ).fetchone()
            self._event(
                db, owner, row, "SET_TARGET" if plan.mode == "target" else "PLAN"
            )
            db.execute(
                """INSERT INTO lab.margin_plans(owner_id,position_id,position_version,mode,
              target_price,added_margin,total_extra_margin,resultant_lp,step,rule_snapshot_hash,market_snapshot_at)
              VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (
                    owner,
                    old["id"],
                    old["version"],
                    plan.mode,
                    plan.target,
                    plan.added,
                    plan.total,
                    plan.resultant_lp,
                    plan.step,
                    plan.rule_version,
                    utc(plan.ticker_at),
                ),
            )
            return row

    def close(self, old):
        with self._tx() as (db, owner):
            row = db.execute(
                """UPDATE lab.positions SET state='CLOSED',closed_at=now(),version=version+1,updated_at=now()
              WHERE owner_id=%s AND id=%s AND version=%s AND state='OPEN' RETURNING *""",
                (owner, old["id"], old["version"]),
            ).fetchone()
            return self._event(db, owner, row, "CLOSE")

    def delete(self, old):
        with self._tx() as (db, owner):
            if not db.execute(
                "DELETE FROM lab.positions WHERE owner_id=%s AND id=%s AND version=%s",
                (owner, old["id"], old["version"]),
            ).rowcount:
                raise StorageError("找不到紀錄或已有較新版本，請重新載入。")

    def erase(self):
        with self._tx() as (db, owner):
            db.execute("DELETE FROM lab.users WHERE id=%s", (owner,))

    def watch(self):
        with self._tx() as (db, owner):
            return [
                r["symbol"]
                for r in db.execute(
                    "SELECT symbol FROM lab.watchlists WHERE owner_id=%s ORDER BY symbol",
                    (owner,),
                )
            ]

    def save_watch(self, symbols):
        if len(symbols) > 40 or any(not symbol_ok(s) for s in symbols):
            raise ValueError("ERR_INPUT")
        with self._tx() as (db, owner):
            db.execute("DELETE FROM lab.watchlists WHERE owner_id=%s", (owner,))
            for symbol in set(symbols):
                db.execute(
                    "INSERT INTO lab.watchlists(owner_id,symbol) VALUES (%s,%s)",
                    (owner, symbol),
                )

    def export(self):
        return safe_csv(self.positions())
