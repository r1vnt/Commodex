"""At-the-money (ATM) volatility observation constructors (Section 14.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .enums import ATMConvention, OptionWing, VolatilityQuoteCoordinate
from .types import VolatilityObservation

__all__ = ("create_atm_volatility",)


def create_atm_volatility(
    volatility_id: str,
    *,
    underlying_reference: str,
    reference_date: date,
    value: Decimal | int | str,
    expiry: date | str,
    atm_convention: ATMConvention | str = ATMConvention.ATMF,
    **kwargs: Any,
) -> VolatilityObservation:
    """Create an ATM :class:`VolatilityObservation` carrying explicit ATM convention metadata."""
    kwargs.pop("quote_coordinate", None)
    kwargs.setdefault("option_wing", OptionWing.STRADDLE)
    return VolatilityObservation(
        volatility_id=volatility_id,
        underlying_reference=underlying_reference,
        reference_date=reference_date,
        value=value,  # type: ignore[arg-type]
        quote_coordinate=VolatilityQuoteCoordinate.ATM,
        expiry=expiry,
        atm_convention=atm_convention,
        **kwargs,
    )
