"""Resolved pricing of one forward (or one leg)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...spot.pricing import SpotPricingResult
from .diagnostics import ComponentStatus, Requirement


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardPricingResult:
    """What is known about the contractual price at the cutoff.

    ``fixed_price`` and ``differential`` come straight from the terms and are
    known even while the floating part is open. ``observed_fixings`` and
    ``pending_fixings`` name the fixings by their contractual names.
    ``unit_price`` is set only when the whole quotation is determined.
    ``reference`` is the financial settlement reference of a cash-settled
    forward, kept separate from the commercial purchase price.
    """

    status: ComponentStatus
    currency: str | None
    quotation_unit: str | None
    fixed_price: Decimal | None = None
    differential: Decimal | None = None
    observed_fixings: tuple[str, ...] = ()
    pending_fixings: tuple[str, ...] = ()
    unit_price: Decimal | None = None
    settlement_price: Decimal | None = None
    provisional: bool = False
    price: SpotPricingResult | None = None
    reference: SpotPricingResult | None = None
    requirements: tuple[Requirement, ...] = ()

    @property
    def fixings_complete(self) -> bool:
        return not self.pending_fixings


__all__ = ["ForwardPricingResult"]
