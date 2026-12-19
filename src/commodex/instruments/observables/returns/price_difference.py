"""Absolute price differences ``P_t - P_{t-1}`` — valid across positive, zero, and negative commodity prices (Section 15.1)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from .types import PricePoint, ReturnObservation, ReturnType

__all__ = (
    "compute_price_difference",
    "compute_price_difference_series",
)


def _dec(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, (bool, float)):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not {type(value).__name__})")
    d = value if isinstance(value, Decimal) else Decimal(str(value))
    if not d.is_finite():
        raise ValueError(f"{name} must be finite")
    return d


def compute_price_difference(
    observable_id: str,
    *,
    start_date: date,
    end_date: date,
    start_price: Decimal | int | str,
    end_price: Decimal | int | str,
    currency: str | None = None,
    unit: str | None = None,
) -> ReturnObservation:
    """Compute exact absolute price change ``P_t - P_{t-1}`` (safe for negative power/oil prices)."""
    p0 = _dec(start_price, "start_price")
    p1 = _dec(end_price, "end_price")
    return ReturnObservation(
        observable_id=observable_id,
        return_type=ReturnType.PRICE_DIFFERENCE,
        start_date=start_date,
        end_date=end_date,
        value=p1 - p0,
        start_price=p0,
        end_price=p1,
        currency=currency,
        unit=unit,
    )


def compute_price_difference_series(
    observable_id: str,
    points: Sequence[PricePoint],
) -> tuple[ReturnObservation, ...]:
    """Compute consecutive absolute price changes across a chronological sequence of :class:`PricePoint`."""
    ordered = sorted(points, key=lambda p: p.reference_date)
    if len(ordered) < 2:
        return ()
    results: list[ReturnObservation] = []
    for i in range(len(ordered) - 1):
        p0, p1 = ordered[i], ordered[i + 1]
        if p0.currency != p1.currency or p0.unit != p1.unit:
            raise ValueError(
                f"Inconsistent currency/unit between {p0.reference_date} ({p0.currency}/{p0.unit}) "
                f"and {p1.reference_date} ({p1.currency}/{p1.unit})"
            )
        results.append(
            compute_price_difference(
                observable_id,
                start_date=p0.reference_date,
                end_date=p1.reference_date,
                start_price=p0.value,
                end_price=p1.value,
                currency=p1.currency,
                unit=p1.unit,
            )
        )
    return tuple(results)
