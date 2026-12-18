"""SIM-20261209 單一逐倉部位。所有價格、金額及比例皆保留計算精度。"""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import (
    ROUND_FLOOR, ROUND_HALF_UP, Context, Decimal, DecimalException, localcontext,
)
from typing import cast

from . import rules

__all__ = ["calculate", "compare", "apply_margin"]

Number = str | int | Decimal
Result = dict[str, Decimal | str | None]
_CONTEXT = Context(prec=60, rounding=ROUND_HALF_UP)
# 通分最多乘兩個槓桿，LP 還可能除以 0.001 BTC 附近的分母。
_EXPONENT_HEADROOM = 8
_FIELDS = ("direction", "entry_price", "quantity", "leverage", "extra_margin", "mark_price")
_OUTPUTS = (
    "entry_notional", "mark_notional", "initial_principal", "estimated_close_fee",
    "allocated_margin", "numerator", "denominator", "liquidation_price",
    "adverse_distance", "residual", "stress_status", "min_extra_margin",
    "post_liquidation_price", "post_status", "one_step_less_status",
)


class _TierError(ValueError):
    """原始部位不在模擬級距。"""


def _number(value: Number, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
        raise ValueError(f"{name}須為十進位數字")
    if isinstance(value, str) and "_" in value:
        raise ValueError(f"{name}格式錯誤")
    try:
        number = Decimal(value)
    except (DecimalException, ValueError) as exc:
        raise ValueError(f"{name}格式錯誤") from exc
    if not number.is_finite():
        raise ValueError(f"{name}須為有限數字")
    return number if number else Decimal(0)


def _on_step(value: Decimal, unit: Decimal) -> bool:
    # 本版步長均為 10 的整數次方。直接檢查尾數，避免除法先取位而放行。
    _, digits, exponent = value.as_tuple()
    excess = unit.as_tuple().exponent - exponent
    return excess <= 0 or not any(digits[-excess:])


@dataclass(frozen=True)
class _Position:
    sign: int
    entry: Decimal
    quantity: Decimal
    leverage: Decimal
    margin: Decimal
    mark: Decimal


def _validate(
    direction: str, entry_price: Number, quantity: Number, leverage: Number,
    extra_margin: Number, mark_price: Number,
) -> _Position:
    if not isinstance(direction, str) or direction not in ("多", "空"):
        raise ValueError("方向須為多或空")
    entry = _number(entry_price, "開倉價")
    qty = _number(quantity, "數量")
    lev = _number(leverage, "槓桿")
    margin = _number(extra_margin, "既有保證金")
    mark = _number(mark_price, "標記價")
    for price, label in ((entry, "開倉價"), (mark, "標記價")):
        if price <= 0 or not _on_step(price, rules.PRICE_STEP):
            raise ValueError(f"{label}須為 {rules.PRICE_STEP} 的正整數倍")
    if qty < rules.MIN_QUANTITY or not _on_step(qty, rules.QUANTITY_STEP):
        raise ValueError(f"數量至少 {rules.MIN_QUANTITY} BTC，步長 {rules.QUANTITY_STEP}")
    if not (rules.MIN_LEVERAGE <= lev <= rules.MAX_LEVERAGE and lev == lev.to_integral_value()):
        raise ValueError("槓桿須為 1 至 100 的整數")
    if margin < 0 or not _on_step(margin, rules.MARGIN_STEP):
        raise ValueError(f"既有保證金須非負，步長 {rules.MARGIN_STEP} USDT")
    # 先依最小步長排除必定超限的極大指數，避免名義價值乘法溢位。
    if entry > rules.TIER_MAX / rules.MIN_QUANTITY or qty > rules.TIER_MAX / rules.PRICE_STEP:
        raise _TierError("開倉名義價值超出第一級距")
    if entry * qty < rules.MIN_NOTIONAL:
        raise ValueError(f"開倉名義價值至少 {rules.MIN_NOTIONAL} USDT")
    if (entry * qty > rules.TIER_MAX or mark > rules.TIER_MAX / rules.MIN_QUANTITY
            or mark * qty > rules.TIER_MAX):
        raise _TierError("開倉或標記名義價值超出第一級距")
    return _Position(-1 if direction == "多" else 1, entry, qty, lev, margin, mark)


@dataclass(frozen=True)
class _Threshold:
    numerator: Decimal
    denominator: Decimal
    price: Decimal
    residual: Decimal
    over_tier: bool

    @property
    def status(self) -> str:
        return "觸及" if self.residual >= 0 else "未觸及"


def _round10(value: Decimal) -> Decimal:
    return value.quantize(rules.RESIDUAL_UNIT, rounding=ROUND_HALF_UP)


def _threshold(p: _Position, margin: Decimal) -> _Threshold:
    s, lev = p.sign, p.leverage
    value = p.entry * p.quantity
    fee_factor = 1 + s * rules.TAKER_FEE
    rate_factor = 1 + s * rules.MAINTENANCE_RATE
    h = p.quantity * rate_factor
    # N = V + s*(V/L + M/(1+s*f) + D)。先通分，避免循環小數干擾等號及半分界。
    scale = lev * fee_factor
    scaled_n = (value + s * rules.DEDUCTION) * scale + s * (value * fee_factor + margin * lev)
    # z = round(s*(P*H-N)*(1+s*f), 10)，約去公因子後只需除以 L。
    residual = _round10(s * (p.mark * h * scale - scaled_n) / lev)
    # LP*Q = N/(1+s*r)，正因子交叉相乘可精確保留級距等號。
    return _Threshold(
        scaled_n / scale, h, scaled_n / (scale * h), residual,
        scaled_n > rules.TIER_MAX * rate_factor * scale,
    )


def _solve(p: _Position, original: _Threshold, result: Result) -> None:
    step = rules.MARGIN_STEP
    z = original.residual
    amount = Decimal("0")
    if z >= 0:
        units = _round10(z / step).to_integral_value(rounding=ROUND_FLOOR)
        amount = (units + 1) * step

    after = _threshold(p, p.margin + amount)
    if after.over_tier:
        result.update(post_status="ERR_TIER", error_message="追加後超出第一級距，無法套用")
        return

    result.update(post_status=after.status, post_liquidation_price=after.price)
    passed = _on_step(amount, step) and after.residual < 0 and _round10(z - amount) < 0
    if amount > 0:
        less = amount - step
        previous = _threshold(p, p.margin + less)
        result["one_step_less_status"] = previous.status
        passed = passed and previous.residual >= 0 and _round10(z - less) >= 0
    else:
        result["one_step_less_status"] = "不適用"
    if not passed:
        result["error_message"] = "重算結果與殘差最小性驗證不一致，無法套用"
        return
    result["min_extra_margin"] = amount


def calculate(
    direction: str, entry_price: Number, quantity: Number, leverage: Number,
    extra_margin: Number, mark_price: Number,
) -> Result:
    """計算單一情境。數值用十進位字串、Decimal 或整數，幅度回傳比例。

    原案錯誤時數值均為 None。原案有效仍須檢查 min_extra_margin 是否可用。
    """
    result: Result = dict.fromkeys(_OUTPUTS)
    result.update(rule_version=rules.RULE_VERSION, input_status="OK", error_message=None)
    with localcontext(_CONTEXT) as ctx:
        try:
            p = _validate(direction, entry_price, quantity, leverage, extra_margin, mark_price)
            # 空單僅 M 這一項就足以超限時，先拒絕，避免通分時溢位。
            if p.sign == 1 and p.margin > (
                rules.TIER_MAX * (1 + rules.MAINTENANCE_RATE) * (1 + rules.TAKER_FEE)
            ):
                raise _TierError("強平門檻名義價值超出第一級距")
            # M 沒有模擬金額上限，為大額多單保留小數位與中間運算的指數空間。
            if p.margin.adjusted() > ctx.Emax:
                raise ValueError("既有保證金超出 Decimal 可運算範圍")
            ctx.Emax += _EXPONENT_HEADROOM
            ctx.prec = max(ctx.prec, p.margin.adjusted() + 40)
            original = _threshold(p, p.margin)
            if original.over_tier:
                raise _TierError("強平門檻名義價值超出第一級距")
            value = p.entry * p.quantity
            # 先算 C × L，再除以 L。提早計算 1/L 可能讓精確半分向下偏移。
            scaled_fee = value * (p.leverage + p.sign) * rules.TAKER_FEE
            scaled_total = value + scaled_fee + p.margin * p.leverage
            result.update(
                entry_notional=value, mark_notional=p.mark * p.quantity,
                initial_principal=value / p.leverage, estimated_close_fee=scaled_fee / p.leverage,
                allocated_margin=scaled_total / p.leverage,
                numerator=original.numerator, denominator=original.denominator,
                liquidation_price=original.price,
                adverse_distance=p.sign * (original.price - p.entry) / p.entry,
                residual=original.residual, stress_status=original.status,
            )
            if p.sign == -1 and original.price <= 0:
                result["error_message"] = "多單強平門檻非正，正價格範圍內不觸及"
            _solve(p, original, result)
        except _TierError as exc:
            result.update(input_status="ERR_TIER", error_message=str(exc))
        except ValueError as exc:
            result.update(input_status="ERR_INPUT", error_message=str(exc))
        except DecimalException:
            result = dict.fromkeys(_OUTPUTS)
            result.update(input_status="ERR_INPUT", rule_version=rules.RULE_VERSION,
                          error_message="數值超出 Decimal 可運算範圍")
    return result


def _scenario(data: Mapping[str, Number], label: str) -> tuple[dict[str, Number], Result]:
    if not isinstance(data, Mapping) or not all(key in data for key in _FIELDS):
        raise ValueError(f"ERR_INPUT {label} 須提供六欄情境輸入")
    inputs = {key: data[key] for key in _FIELDS}
    result = calculate(**inputs)
    if result["input_status"] != "OK":
        raise ValueError(f"{result['input_status']} {label} {result['error_message']}")
    return inputs, result


def compare(a: Mapping[str, Number], b: Mapping[str, Number]) -> dict[str, Decimal]:
    """以兩份六欄輸入計算 B−A。原案無效或方向、E、Q、P 不相同時拋出 ValueError。"""
    left, ra = _scenario(a, "A")
    right, _ = _scenario(b, "B")
    with localcontext(_CONTEXT) as ctx:
        if left["direction"] != right["direction"] or any(
            Decimal(left[key]) != Decimal(right[key])
            for key in ("entry_price", "quantity", "mark_price")
        ):
            raise ValueError("ERR_INPUT 比較時方向、開倉價、數量及標記價須一致")
        # 兩案的 V、H、s 相同。先通分再做 B−A，避免兩個循環小數
        # 各自取位後相減，使原本恰為半分的差額在顯示時少一分。
        ma = _number(left["extra_margin"], "既有保證金")
        mb = _number(right["extra_margin"], "既有保證金")
        la, lb = Decimal(left["leverage"]), Decimal(right["leverage"])
        ctx.prec = max(ctx.prec, ma.adjusted() + 40, mb.adjusted() + 40)
        ctx.Emax += _EXPONENT_HEADROOM
        s = -1 if left["direction"] == "多" else 1
        value = cast(Decimal, ra["entry_notional"])
        h = cast(Decimal, ra["denominator"])
        factor = 1 + s * rules.TAKER_FEE
        scale = la * lb
        # Δ配置 = (1+sf)×ΔI + ΔM，ΔLP = s×Δ配置 / ((1+sf)×H)。
        scaled_delta = value * (la - lb) * factor + (mb - ma) * scale
        price_scale = scale * factor * h
        return {
            "allocated_margin": scaled_delta / scale,
            "liquidation_price": s * scaled_delta / price_scale,
            "adverse_distance": scaled_delta / (price_scale * Decimal(left["entry_price"])),
        }


def apply_margin(a: Mapping[str, Number]) -> dict[str, Number]:
    """重算六欄 A，回傳獨立 B 輸入。無有效新增金額時拋出 ValueError。"""
    inputs, result = _scenario(a, "A")
    amount = result["min_extra_margin"]
    if not isinstance(amount, Decimal):
        prefix = "ERR_TIER " if result["post_status"] == "ERR_TIER" else ""
        raise ValueError(f"{prefix}{result['error_message']}")
    with localcontext(_CONTEXT):
        margin = Decimal(inputs["extra_margin"])
        inputs["extra_margin"] = margin + amount if amount else margin
    return inputs
