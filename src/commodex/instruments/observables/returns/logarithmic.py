"""Logarithmic returns ``ln(P_t / P_{t-1})`` strictly requiring positive prices (Section 15.1)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from .types import PricePoint, ReturnObservation, ReturnType

__all__ = (
    "compute_log_return",
    "compute_log_return_series",
)

_ZERO = Decimal("0")


def _dec(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, (bool, float)):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not {type(value).__name__})")
    d = value if isinstance(value, Decimal) else Decimal(str(value))
    if not d.is_finite():
        raise ValueError(f"{name} must be finite")
    return d


def compute_log_return(
    observable_id: str,
    *,
    start_date: date,
    end_date: date,
    start_price: Decimal | int | str,
    end_price: Decimal | int | str,
    explicit_shift: Decimal | int | str | None = None,
    currency: str | None = None,
    unit: str | None = None,
) -> ReturnObservation:
    """Compute exact logarithmic return ``ln(P_t / P_{t-1})`` for positive prices.

    Never silently adds a constant to non-positive commodity prices. If an explicit
    displacement is contractually specified, supply ``explicit_shift``; it is validated
    and recorded on the returned :class:`ReturnObservation`.
    """
    p0 = _dec(start_price, "start_price")
    p1 = _dec(end_price, "end_price")
    shift = _dec(explicit_shift, "explicit_shift") if explicit_shift is not None else None

    adj0 = p0 + shift if shift is not None else p0
    adj1 = p1 + shift if shift is not None else p1

    if adj0 <= _ZERO or adj1 <= _ZERO:
        if shift is None:
            raise ValueError(
                f"Logarithmic return is undefined for non-positive prices (P_{{t-1}}={p0}, P_t={p1}); "
                "Commodex will never silently add a constant — supply an explicit_shift or use price differences"
            )
        raise ValueError(
            f"Shifted prices (P_{{t-1}}+shift={adj0}, P_t+shift={adj1}) must both be strictly positive"
        )

    log_ret = (adj1 / adj0).ln()
    return ReturnObservation(
        observable_id=observable_id,
        return_type=ReturnType.LOGARITHMIC,
        start_date=start_date,
        end_date=end_date,
        value=log_ret,
        start_price=p0,
        end_price=p1,
        currency=currency,
        unit=unit,
        explicit_shift=shift,
    )


def compute_log_return_series(
    observable_id: str,
    points: Sequence[PricePoint],
    *,
    explicit_shift: Decimal | int | str | None = None,
) -> tuple[ReturnObservation, ...]:
    """Compute consecutive logarithmic returns across a chronological sequence of :class:`PricePoint`."""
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
            compute_log_return(
                observable_id,
                start_date=p0.reference_date,
                end_date=p1.reference_date,
                start_price=p0.value,
                end_price=p1.value,
                explicit_shift=explicit_shift,
                currency=p1.currency,
                unit=p1.unit,
            )
        )
    return tuple(results)
