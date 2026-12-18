"""SIM-20261209 課堂模擬快照，依工作 3「規則」表固定參數。"""

from decimal import Decimal

RULE_VERSION = "SIM-20261209"
MAINTENANCE_RATE = Decimal("0.005")
DEDUCTION = Decimal("0")
TAKER_FEE = Decimal("0.00055")
TIER_MAX = Decimal("2000000")
PRICE_STEP = Decimal("0.1")
QUANTITY_STEP = Decimal("0.001")
MIN_QUANTITY = Decimal("0.001")
MIN_NOTIONAL = Decimal("100")
MIN_LEVERAGE = 1
MAX_LEVERAGE = 100
MARGIN_STEP = Decimal("0.01")
RESIDUAL_UNIT = Decimal("0.0000000001")
