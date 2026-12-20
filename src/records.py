"""A user's recorded terms, independent of volatile market data."""

import time
from dataclasses import dataclass
from decimal import Decimal as D

from .domain import FeeInput, Position, bounded, validate_fee, validate_position


@dataclass(frozen=True)
class Record:
    position: Position
    fee: FeeInput
    opened: float
    manual_lp: D | None = None
    manual_at: float | None = None
    notes: str = ""

    def validate(self):
        now = time.time()
        validate_position(self.position)
        validate_fee(self.fee, now)
        if not (
            0 < self.opened <= now + 5
            and len(self.notes) <= 500
            and "\0" not in self.notes
        ):
            raise ValueError("ERR_INPUT")
        if self.manual_lp is not None and (
            not bounded(self.manual_lp)
            or not self.manual_at
            or not self.opened <= self.manual_at <= now + 5
        ):
            raise ValueError("ERR_INPUT")
        if self.manual_lp is None and self.manual_at is not None:
            raise ValueError("ERR_INPUT")
