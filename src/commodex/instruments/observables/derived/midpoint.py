"""Derived bid-ask midpoint observable (Section 33.1)."""

from __future__ import annotations

from decimal import Decimal

from .types import (
    DerivationProvenance,
    DerivedInputValue,
    DerivedObservableKind,
    DerivedObservation,
)

__all__ = (
    "derive_bid_ask_midpoint",
)

_TWO = Decimal("2")


def derive_bid_ask_midpoint(
    bid: DerivedInputValue,
    ask: DerivedInputValue,
    *,
    derived_id: str,
    observation_id: str,
    reject_crossed: bool = True,
) -> DerivedObservation:
    """Derive exact bid-ask midpoint ``(bid + ask) / 2`` with full input provenance."""
    if bid.unit != ask.unit:
        raise ValueError(f"Unit mismatch between bid ({bid.unit!r}) and ask ({ask.unit!r})")
    if bid.currency != ask.currency:
        raise ValueError(f"Currency mismatch between bid ({bid.currency!r}) and ask ({ask.currency!r})")
    if reject_crossed and bid.value > ask.value:
        raise ValueError(f"Crossed quote: bid ({bid.value}) exceeds ask ({ask.value})")

    val = (bid.value + ask.value) / _TWO
    prov = DerivationProvenance(
        derived_id=derived_id,
        kind=DerivedObservableKind.MIDPOINT,
        inputs_used={"bid": bid, "ask": ask},
        parameters_used={"reject_crossed": reject_crossed},
        expression_or_formula="(bid + ask) / 2",
        dependency_order=(bid.observable_id, ask.observable_id, derived_id),
    )
    return DerivedObservation(
        observation_id=observation_id,
        derived_id=derived_id,
        value=val,
        unit=bid.unit,
        currency=bid.currency,
        as_of_date=bid.observation_date or ask.observation_date,
        timestamp=bid.timestamp or ask.timestamp,
        provenance=prov,
    )
