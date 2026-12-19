"""Position creation settlement outcome (e.g. option exercising into a futures position) (Section 32.2).

Does NOT directly open a brokerage position nor duplicate clearing-house variation settlement
that the exercise generates under the applicable clearing convention.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..linear.base import _normalize_ccy
from ..primitives.types import _exact_decimal
from .types import BaseSettlementOutcome, PositionDirection, SettlementOutcomeKind

__all__ = ("PositionCreationOutcome",)


@dataclass(frozen=True, kw_only=True)
class PositionCreationOutcome(BaseSettlementOutcome):
    """Contractual creation of an underlying futures or listed position upon option exercise (Section 32.2)."""

    outcome_kind: SettlementOutcomeKind = SettlementOutcomeKind.POSITION_CREATION
    underlying_reference: str
    direction: PositionDirection
    quantity: Decimal
    contractual_entry_price: Decimal
    price_currency: str | None = None
    quantity_unit: str | None = None
    clearing_convention_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "outcome_kind", SettlementOutcomeKind.POSITION_CREATION)
        object.__setattr__(self, "underlying_reference", _text(self.underlying_reference, "underlying_reference"))
        d = (
            self.direction
            if isinstance(self.direction, PositionDirection)
            else PositionDirection(str(self.direction))
        )
        object.__setattr__(self, "direction", d)
        q = _exact_decimal(self.quantity, "quantity")
        if q <= Decimal("0"):
            raise ValueError(f"PositionCreationOutcome.quantity must be > 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        object.__setattr__(
            self, "contractual_entry_price", _exact_decimal(self.contractual_entry_price, "contractual_entry_price")
        )
        if self.price_currency is not None:
            object.__setattr__(self, "price_currency", _normalize_ccy(self.price_currency, "price_currency"))
        if self.quantity_unit is not None:
            object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        if self.clearing_convention_reference is not None:
            object.__setattr__(
                self,
                "clearing_convention_reference",
                _text(self.clearing_convention_reference, "clearing_convention_reference"),
            )
        super().__post_init__()
