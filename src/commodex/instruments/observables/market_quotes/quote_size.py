"""Quoted size model for bid, ask, and transaction quantities (Section 8.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text

__all__ = ("QuoteSize",)


def _non_negative_decimal(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not float)")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    if dec < 0:
        raise ValueError(f"{name} cannot be negative")
    return dec


@dataclass(frozen=True, slots=True, kw_only=True)
class QuoteSize:
    """Immutable quantity associated with a market bid, ask, or executed trade."""

    amount: Decimal
    unit: str = "lot"
    basis: str = "contracts"

    def __post_init__(self) -> None:
        object.__setattr__(self, "amount", _non_negative_decimal(self.amount, "amount"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "basis", _text(self.basis, "basis").lower())
