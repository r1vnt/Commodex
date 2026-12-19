"""Derived monthly benchmark / weighted average observable (Section 33.1)."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from .types import (
    DerivationProvenance,
    DerivedInputValue,
    DerivedObservableKind,
    DerivedObservation,
    _exact_decimal,
)

__all__ = (
    "derive_weighted_average",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


def derive_weighted_average(
    observations: Sequence[DerivedInputValue],
    *,
    derived_id: str,
    observation_id: str,
    weights: Sequence[Decimal | int | str] | None = None,
) -> DerivedObservation:
    """Derive equal- or explicitly-weighted average across eligible daily observations."""
    seq = tuple(observations)
    if not seq:
        raise ValueError("observations cannot be empty")
    if weights is not None and len(weights) != len(seq):
        raise ValueError("weights length must match observations length")

    unit = seq[0].unit
    currency = seq[0].currency
    for o in seq[1:]:
        if o.unit != unit:
            raise ValueError(f"Unit mismatch: {unit!r} vs {o.unit!r}")
        if o.currency != currency:
            raise ValueError(f"Currency mismatch: {currency!r} vs {o.currency!r}")

    dec_w = tuple(_exact_decimal(w, "weight") for w in weights) if weights is not None else tuple(_ONE for _ in seq)
    if any(w < _ZERO for w in dec_w):
        raise ValueError("Weights cannot be negative")
    w_sum = sum(dec_w, _ZERO)
    if w_sum <= _ZERO:
        raise ValueError("Total weight must be strictly positive")

    val = sum((o.value * w for o, w in zip(seq, dec_w)), _ZERO) / w_sum
    inputs_map = {f"obs_{i+1}": o for i, o in enumerate(seq)}
    prov = DerivationProvenance(
        derived_id=derived_id,
        kind=DerivedObservableKind.WEIGHTED_AVERAGE,
        inputs_used=inputs_map,
        parameters_used={"count": len(seq), "weight_sum": str(w_sum)},
        expression_or_formula="sum(w_i * x_i) / sum(w_i)",
        dependency_order=tuple(o.observable_id for o in seq) + (derived_id,),
    )
    return DerivedObservation(
        observation_id=observation_id,
        derived_id=derived_id,
        value=val,
        unit=unit,
        currency=currency,
        as_of_date=seq[-1].observation_date,
        timestamp=seq[-1].timestamp,
        provenance=prov,
    )
