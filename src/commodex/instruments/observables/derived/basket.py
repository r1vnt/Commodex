"""Derived weighted commodity basket observable (Section 33.1)."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal

from .types import (
    DerivationProvenance,
    DerivedInputValue,
    DerivedObservableKind,
    DerivedObservation,
    _exact_decimal,
)

__all__ = (
    "derive_basket_value",
)

_ZERO = Decimal("0")


def derive_basket_value(
    components: Mapping[str, DerivedInputValue],
    weights: Mapping[str, Decimal | int | str],
    *,
    derived_id: str,
    observation_id: str,
    normalise_weights: bool = False,
) -> DerivedObservation:
    """Compute linear basket ``sum(w_i * x_i)`` (or normalised by ``sum(w_i)``) with full provenance."""
    if not components:
        raise ValueError("components cannot be empty")
    if set(components.keys()) != set(weights.keys()):
        raise ValueError("components and weights must have identical keys")

    first = next(iter(components.values()))
    unit = first.unit
    currency = first.currency
    for key, comp in components.items():
        if comp.unit != unit:
            raise ValueError(f"Unit mismatch on component {key!r}: {comp.unit!r} vs {unit!r}")
        if comp.currency != currency:
            raise ValueError(f"Currency mismatch on component {key!r}: {comp.currency!r} vs {currency!r}")

    dec_weights = {k: _exact_decimal(w, f"weight[{k}]") for k, w in weights.items()}
    w_sum = sum(dec_weights.values(), _ZERO)
    if normalise_weights and w_sum == _ZERO:
        raise ValueError("Cannot normalise basket weights with zero sum")

    raw = sum((components[k].value * dec_weights[k] for k in components), _ZERO)
    val = raw / w_sum if normalise_weights else raw
    prov = DerivationProvenance(
        derived_id=derived_id,
        kind=DerivedObservableKind.BASKET,
        inputs_used=components,
        parameters_used={
            "weights": {k: str(v) for k, v in sorted(dec_weights.items())},
            "weight_sum": str(w_sum),
            "normalise_weights": normalise_weights,
        },
        expression_or_formula="sum(w_i * x_i) / sum(w_i)" if normalise_weights else "sum(w_i * x_i)",
        dependency_order=tuple(sorted(components.keys())) + (derived_id,),
    )
    return DerivedObservation(
        observation_id=observation_id,
        derived_id=derived_id,
        value=val,
        unit=unit,
        currency=currency,
        as_of_date=first.observation_date,
        timestamp=first.timestamp,
        provenance=prov,
    )
