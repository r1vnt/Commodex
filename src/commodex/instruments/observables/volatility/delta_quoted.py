"""Delta-quoted volatility observation constructors (Section 14.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .enums import DeltaType, OptionWing, VolatilityQuoteCoordinate
from .types import VolatilityObservation

__all__ = ("create_delta_quoted_volatility",)


def create_delta_quoted_volatility(
    volatility_id: str,
    *,
    underlying_reference: str,
    reference_date: date,
    value: Decimal | int | str,
    delta: Decimal | int | str,
    expiry: date | str,
    option_wing: OptionWing | str = OptionWing.CALL,
    delta_type: DeltaType | str = DeltaType.FUTURES_DELTA,
    **kwargs: Any,
) -> VolatilityObservation:
    """Create a delta-quoted :class:`VolatilityObservation` with explicit ``delta_type`` and bounds checking."""
    if isinstance(delta, (bool, float)):
        raise TypeError("delta must be Decimal, int, or decimal string")
    d_val = delta if isinstance(delta, Decimal) else Decimal(str(delta))
    if not d_val.is_finite() or d_val <= Decimal("-1") or d_val >= Decimal("1") or d_val == Decimal("0"):
        raise ValueError(f"delta must lie strictly within (-1, 0) or (0, 1) (got {d_val})")
    kwargs.pop("quote_coordinate", None)
    kwargs.pop("coordinate_value", None)
    return VolatilityObservation(
        volatility_id=volatility_id,
        underlying_reference=underlying_reference,
        reference_date=reference_date,
        value=value,  # type: ignore[arg-type]
        quote_coordinate=VolatilityQuoteCoordinate.DELTA,
        coordinate_value=d_val,
        expiry=expiry,
        option_wing=option_wing,
        delta_type=delta_type,
        **kwargs,
    )
