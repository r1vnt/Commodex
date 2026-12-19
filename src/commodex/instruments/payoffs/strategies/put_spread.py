"""Put spread strategy (long higher-strike put + short lower-strike put) (Section 29)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..enums import ExerciseTreatment, PayoffRight
from ..primitives.types import _exact_decimal
from ..vanilla.base import VanillaSettlementMethod
from .vertical_spread import VerticalSpreadPayoff

__all__ = ("PutSpreadPayoff",)


@dataclass(frozen=True, kw_only=True)
class PutSpreadPayoff(VerticalSpreadPayoff):
    """Put spread composing long upper-strike put + short lower-strike put (use ``SHORT`` for bull put spread)."""

    right: PayoffRight = PayoffRight.PUT
    lower_strike: Decimal
    upper_strike: Decimal
    long_strike: Decimal = Decimal("0")
    short_strike: Decimal = Decimal("0")
    settlement_method: VanillaSettlementMethod = VanillaSettlementMethod.CASH
    exercise_treatment: ExerciseTreatment = ExerciseTreatment.AUTOMATIC

    def __post_init__(self) -> None:
        lo = _exact_decimal(self.lower_strike, "lower_strike")
        hi = _exact_decimal(self.upper_strike, "upper_strike")
        if lo >= hi:
            raise ValueError(f"PutSpreadPayoff requires lower_strike ({lo}) < upper_strike ({hi})")
        object.__setattr__(self, "lower_strike", lo)
        object.__setattr__(self, "upper_strike", hi)
        object.__setattr__(self, "right", PayoffRight.PUT)
        object.__setattr__(self, "long_strike", hi)
        object.__setattr__(self, "short_strike", lo)
        super().__post_init__()
