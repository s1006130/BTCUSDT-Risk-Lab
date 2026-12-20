"""Pure decimal calculations. The caller supplies a UTC clock and checked snapshots."""

import re
from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, localcontext
from decimal import Decimal as D

from .market import RiskTier, RuleSnapshot, TickerSnapshot, symbol_ok

STEP = D(".01")
MAX = D("1e15")
MESSAGES = {
    "ERR_INPUT": "請檢查十進位格式、價格區間、數量、最低名義價值與槓桿步長。",
    "ERR_MARGIN_MODE": "限逐倉、單向、無活動掛單且已關閉自動追加，請先確認。",
    "ERR_UNSUPPORTED_CONTRACT": "請重新選取交易中的 USDT 線性永續合約。",
    "ERR_FEE_UNKNOWN": "請由交易所核對本人 taker 費率及抄錄時間。",
    "ERR_TIER_UNSUPPORTED": "級距、扣減額或槓桿無法核對，或會跨級距。請查交易所風險限額。",
    "ERR_MARKET_STALE": "無有效標記價，請等候主網恢復再更新。",
    "ERR_RULE_STALE": "規則過期或缺失，請重新取得合約與風險表。",
    "ERR_ALREADY_TOUCHED": "已觸及模型門檻，停止反推。請核對實際部位，追加無法復原已清算部位。",
    "ERR_NO_SOLUTION": "門檻超出可表示範圍或無可驗證的追加額，請核對目標及保證金。",
    "ERR_AUTH": "請重新登入，或請管理員檢查登入設定。",
    "ERR_DB": "資料庫無法使用，請重新載入確認紀錄，勿重複提交。",
}


@dataclass(frozen=True)
class Position:
    symbol: str
    side: str
    entry: D
    quantity: D
    leverage: D
    extra: D
    confirmed: bool
    tier_hint: int | None = None


@dataclass(frozen=True)
class FeeInput:
    rate: D
    observed_at: float
    source: str = "本人抄錄"


@dataclass(frozen=True)
class RiskResult:
    ok: bool
    reason_code: str
    status: str = "未知"
    lp: D | None = None
    mark: D | None = None
    distance: D | None = None
    pnl: D | None = None
    tier_id: int | None = None
    rule_version: str = ""
    fee_source: str = ""
    snapshot_at: float = 0
    warnings: tuple[str, ...] = ()

    @property
    def display(self):
        if self.lp is None:
            return None
        with localcontext() as ctx:
            ctx.prec = 70
            return self.lp.quantize(
                D(1).scaleb(min(-2, self.lp.adjusted() - 5)), rounding=ROUND_HALF_UP
            )


@dataclass(frozen=True)
class MarginPlan:
    ok: bool
    reason_code: str
    mode: str
    target: D | None = None
    original_lp: D | None = None
    added: D | None = None
    total: D | None = None
    resultant_lp: D | None = None
    step: D = STEP
    target_met: bool = False
    one_step_less_met: bool | None = None
    rule_version: str = ""
    ticker_at: float = 0
    warnings: tuple[str, ...] = ()


def bounded(n, zero=False):
    return (
        isinstance(n, D)
        and n.is_finite()
        and (n >= 0 if zero else n > 0)
        and n <= MAX
        and int(n.as_tuple().exponent) >= -18
    )


def amount(raw: str, zero=False) -> D:
    if not re.fullmatch(r"[0-9]{1,16}(?:\.[0-9]{1,18})?", raw.strip()):
        raise ValueError("ERR_INPUT")
    n = D(raw)
    if not bounded(n, zero):
        raise ValueError("ERR_INPUT")
    return n


def validate_position(p):
    if not p.confirmed:
        raise ValueError("ERR_MARGIN_MODE")
    if not symbol_ok(p.symbol):
        raise ValueError("ERR_UNSUPPORTED_CONTRACT")
    if (
        p.side not in ("Long", "Short")
        or not all(bounded(n) for n in (p.entry, p.quantity, p.leverage))
        or not bounded(p.extra, True)
        or (p.tier_hint is not None and not 0 < p.tier_hint < 2**31)
    ):
        raise ValueError("ERR_INPUT")


def validate_fee(fee, now):
    if (
        not fee
        or not bounded(fee.rate, True)
        or fee.rate >= 1
        or not fee.source
        or not 0 < fee.observed_at <= now + 5
    ):
        raise ValueError("ERR_FEE_UNKNOWN")


def tier_at(value, tiers, scale=D(1)) -> RiskTier:
    # Each tier includes its upper endpoint. Verify the entire path up to it.
    cap = mmr = deduction = D(0)
    for t in tiers:
        if not (
            all(bounded(n) for n in (t.cap, t.mmr, t.imr, t.max_leverage))
            and bounded(t.deduction, True)
            and t.cap > cap
            and 0 < t.mmr < 1
            and mmr <= t.mmr <= t.imr <= 1
            and t.max_leverage > 0
            and t.deduction == deduction + cap * (t.mmr - mmr)
        ):
            break
        if cap * scale < value <= t.cap * scale:
            return t
        cap, mmr, deduction = t.cap, t.mmr, t.deduction
    raise ValueError("ERR_TIER_UNSUPPORTED")


def _validate(p, t, r, f, now):
    validate_position(p)
    validate_fee(f, now)
    if (
        not t
        or t.quality != "FRESH"
        or not (-5 <= now - t.exchange_time <= 30 and -5 <= now - t.retrieved_at <= 30)
        or not bounded(t.mark)
    ):
        raise ValueError("ERR_MARKET_STALE")
    if (
        not r
        or not r.version
        or not (r.retrieved_at - 5 <= now <= min(r.expires_at, r.retrieved_at + 900))
    ):
        raise ValueError("ERR_RULE_STALE")
    i = r.spec
    if i.symbol != p.symbol or t.symbol != p.symbol:
        raise ValueError("ERR_UNSUPPORTED_CONTRACT")
    if not all(
        bounded(n)
        for n in (
            i.tick,
            i.qty_step,
            i.leverage_step,
            i.min_price,
            i.max_price,
            i.min_notional,
            i.max_leverage,
            i.min_qty,
            i.min_leverage,
        )
    ):
        raise ValueError("ERR_RULE_STALE")
    if not (
        i.min_price <= p.entry <= i.max_price
        and i.min_price <= t.mark <= i.max_price
        and p.quantity >= i.min_qty
        and p.quantity % i.qty_step == 0
        and p.quantity * p.entry >= i.min_notional
        and i.min_leverage <= p.leverage <= i.max_leverage
        and (p.leverage - i.min_leverage) % i.leverage_step == 0
    ):
        raise ValueError("ERR_INPUT")
    tier = tier_at(t.mark * p.quantity, r.tiers)
    if (
        (p.tier_hint is not None and p.tier_hint != tier.id)
        or p.leverage > tier.max_leverage
        or tier.imr * p.leverage > 1
    ):
        raise ValueError("ERR_TIER_UNSUPPORTED")
    return tier


def _fraction(p, tier, fee):
    """Scaled by leverage and fee factor for exact comparisons, including equality."""
    s = -1 if p.side == "Long" else 1
    c = p.quantity * p.entry
    a = 1 + s * fee.rate
    scale = p.leverage * a
    n = (c + s * tier.deduction) * scale + s * (c * a + p.extra * p.leverage)
    h = p.quantity * (1 + s * tier.mmr) * scale
    return s, n, h


def calculate(
    p: Position,
    t: TickerSnapshot | None,
    r: RuleSnapshot | None,
    f: FeeInput | None,
    *,
    now: float,
    alert=D(".05"),
) -> RiskResult:
    with localcontext() as ctx:
        ctx.prec = 192
        try:
            tier = _validate(p, t, r, f, now)
            assert t and r and f
            s, n, h = _fraction(p, tier, f)
            if not r.spec.min_price * h <= n <= r.spec.max_price * h:
                raise ValueError("ERR_NO_SOLUTION")
            if tier_at(n * p.quantity, r.tiers, h) != tier:
                raise ValueError("ERR_TIER_UNSUPPORTED")
            gap = s * (n - t.mark * h)
            status = (
                "已觸及"
                if gap <= 0
                else "接近"
                if gap <= alert * t.mark * h
                else "未觸及"
            )
            return RiskResult(
                True,
                "OK",
                status,
                n / h,
                t.mark,
                gap / (h * t.mark),
                -s * p.quantity * (t.mark - p.entry),
                tier.id,
                r.version,
                f.source,
                t.exchange_time,
                ("未計資金費與其他未納入費用",),
            )
        except ValueError as e:
            return RiskResult(False, str(e))


def required_margin(
    p: Position,
    t: TickerSnapshot | None,
    r: RuleSnapshot | None,
    f: FeeInput | None,
    target: D,
    mode: str,
    *,
    now: float,
) -> MarginPlan:
    base = calculate(p, t, r, f, now=now)

    def fail(code):
        return MarginPlan(False, code, mode)

    if not base.ok:
        return fail(base.reason_code)
    assert t and r and f
    if base.status == "已觸及":
        return fail("ERR_ALREADY_TOUCHED")
    if (
        mode not in ("target", "stress")
        or not bounded(target)
        or not r.spec.min_price <= target <= r.spec.max_price
    ):
        return fail("ERR_INPUT")
    with localcontext() as ctx:
        ctx.prec = 192
        try:
            tier = tier_at(target * p.quantity, r.tiers)
        except ValueError:
            return fail("ERR_TIER_UNSUPPORTED")
        if tier.id != base.tier_id:
            return fail("ERR_TIER_UNSUPPORTED")
        s, n, h = _fraction(p, tier, f)
        # n(M+delta)=n(M)+s*L*delta. Compute integer steps before division.
        need = s * (target * h - n)
        unit = p.leverage * STEP
        strict = mode == "stress"
        steps = D(0)
        if need >= 0:
            steps = need // unit + int(strict or need % unit != 0)
        added = steps * STEP
        if added + p.extra > MAX:
            return fail("ERR_NO_SOLUTION")

        def verify(delta):
            candidate = replace(p, extra=p.extra + delta)
            result = calculate(candidate, t, r, f, now=now)
            _, numerator, denominator = _fraction(candidate, tier, f)
            diff = s * (numerator - target * denominator)
            return result, (diff > 0 if strict else diff >= 0)

        post, met = verify(added)
        if not post.ok or not met:
            return fail(post.reason_code if not post.ok else "ERR_NO_SOLUTION")
        less = None
        if added:
            prev, less = verify(added - STEP)
            if not prev.ok or less:
                return fail("ERR_NO_SOLUTION")
        return MarginPlan(
            True,
            "OK" if added else "TARGET_ALREADY_MET",
            mode,
            target,
            base.lp,
            added,
            p.extra + added,
            post.lp,
            STEP,
            met,
            less,
            r.version,
            t.exchange_time,
            ("估算並非實際補款",),
        )
