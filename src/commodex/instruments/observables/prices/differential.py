"""Signed benchmark differential (premium/discount) price observations."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import DifferentialObservation, PriceObservation

__all__ = (
    "DifferentialObservation",
    "create_differential_price",
    "apply_differential",
)


def create_differential_price(
    observable_reference: Any,
    *,
    reference_observable_id: Any,
    amount: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    differential_kind: str = "location",
    **kwargs: Any,
) -> DifferentialObservation:
    """Create a signed premium/discount :class:`DifferentialObservation`."""
    return DifferentialObservation(
        observable_reference=observable_reference,
        reference_observable_id=reference_observable_id,
        amount=amount,  # type: ignore[arg-type]
        currency=currency,
        quotation_unit=quotation_unit,
        differential_kind=differential_kind,
        **kwargs,
    )


def apply_differential(
    benchmark_price: PriceObservation,
    differential: DifferentialObservation,
) -> PriceObservation:
    """Apply a signed :class:`DifferentialObservation` to a compatible benchmark :class:`PriceObservation`."""
    if not isinstance(differential, DifferentialObservation):
        raise TypeError("differential must be a DifferentialObservation")
    return differential.apply_to(benchmark_price)
