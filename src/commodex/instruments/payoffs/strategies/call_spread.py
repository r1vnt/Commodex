"""Call spread strategy (bull call spread: long lower strike + short upper strike) (Section 29)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..enums import ExerciseTreatment, PayoffRight
from ..primitives.types import _exact_decimal
from ..vanilla.base import VanillaSettlementMethod
from .vertical_spread import VerticalSpreadPayoff

__all__ = ("CallSpreadPayoff",)


@dataclass(frozen=True, kw_only=True)
class CallSpreadPayoff(VerticalSpreadPayoff):
    """Call spread composing long lower-strike call + short upper-strike call (use ``SHORT`` for bear call spread)."""

    right: PayoffRight = PayoffRight.CALL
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
            raise ValueError(f"CallSpreadPayoff requires lower_strike ({lo}) < upper_strike ({hi})")
        object.__setattr__(self, "lower_strike", lo)
        object.__setattr__(self, "upper_strike", hi)
        object.__setattr__(self, "right", PayoffRight.CALL)
        object.__setattr__(self, "long_strike", lo)
        object.__setattr__(self, "short_strike", hi)
        super().__post_init__()
