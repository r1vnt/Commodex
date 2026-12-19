"""Normalised returns scaled by an explicit user-defined reference or scale (Section 15.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from .types import ReturnObservation, ReturnType

__all__ = ("compute_normalised_return",)


def _dec(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, (bool, float)):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not {type(value).__name__})")
    d = value if isinstance(value, Decimal) else Decimal(str(value))
    if not d.is_finite():
        raise ValueError(f"{name} must be finite")
    return d


def compute_normalised_return(
    observable_id: str,
    *,
    start_date: date,
    end_date: date,
    start_price: Decimal | int | str,
    end_price: Decimal | int | str,
    scale_reference: Decimal | int | str,
    scale_label: str = "custom_scale",
    currency: str | None = None,
    unit: str | None = None,
) -> ReturnObservation:
    """Compute explicitly normalised return ``(P_t - P_{t-1}) / scale_reference``.

    Suitable for negative-price regimes (e.g. normalising power or spread price changes by
    an explicit reference price, contract notional, tick size, or volatility scale).
    """
    p0 = _dec(start_price, "start_price")
    p1 = _dec(end_price, "end_price")
    scale = _dec(scale_reference, "scale_reference")
    if scale <= Decimal("0"):
        raise ValueError(f"scale_reference must be strictly positive (got {scale})")
    return ReturnObservation(
        observable_id=observable_id,
        return_type=ReturnType.NORMALISED,
        start_date=start_date,
        end_date=end_date,
        value=(p1 - p0) / scale,
        start_price=p0,
        end_price=p1,
        currency=currency,
        unit=unit,
        scale_reference=scale,
        scale_label=scale_label,
    )
