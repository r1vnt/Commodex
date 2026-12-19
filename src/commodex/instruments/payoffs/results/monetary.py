"""Monetary payoff result component preserving exact signed amount and currency (Section 33.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..linear.base import _normalize_ccy
from ..primitives.types import _exact_decimal
from .types import PayoffComponentResult, ResultCategory

__all__ = ("MonetaryResultComponent",)


@dataclass(frozen=True, kw_only=True)
class MonetaryResultComponent(PayoffComponentResult):
    """Monetary outcome such as ``USD 50,000`` or ``EUR 50,000`` with mandatory 3-letter ISO currency."""

    category: ResultCategory = ResultCategory.MONETARY
    amount: Decimal
    currency: str  # type: ignore[assignment]
    payment_timing_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "category", ResultCategory.MONETARY)
        object.__setattr__(self, "amount", _exact_decimal(self.amount, "amount"))
        ccy = _normalize_ccy(self.currency, "currency")
        object.__setattr__(self, "currency", ccy)
        if self.unit is None:
            object.__setattr__(self, "unit", ccy)
        if self.payment_timing_reference is not None:
            object.__setattr__(
                self, "payment_timing_reference", _text(self.payment_timing_reference, "payment_timing_reference")
            )
        super().__post_init__()
