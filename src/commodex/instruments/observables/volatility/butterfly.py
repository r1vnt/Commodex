"""Butterfly convexity quotation constructors and wing-combination helper (Section 14)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin
from .enums import DeltaType, OptionWing
from .quotation_conventions import ensure_compatible_volatility_conventions
from .types import ButterflyObservation, VolatilityObservation

__all__ = (
    "ButterflyObservation",
    "create_butterfly",
    "derive_butterfly_from_wings",
)

_TWO = Decimal("2")


def create_butterfly(
    volatility_id: str,
    *,
    underlying_reference: str,
    reference_date: date,
    value: Decimal | int | str,
    delta: Decimal | int | str,
    expiry: date | str,
    **kwargs: Any,
) -> ButterflyObservation:
    """Create an externally supplied :class:`ButterflyObservation`."""
    return ButterflyObservation(
        volatility_id=volatility_id,
        underlying_reference=underlying_reference,
        reference_date=reference_date,
        value=value,  # type: ignore[arg-type]
        delta=delta,  # type: ignore[arg-type]
        expiry=expiry,
        **kwargs,
    )


def derive_butterfly_from_wings(
    call_wing: VolatilityObservation,
    put_wing: VolatilityObservation,
    atm: VolatilityObservation,
    *,
    volatility_id: str,
    butterfly_style: str = "smile_butterfly",
) -> ButterflyObservation:
    """Compute exact smile butterfly ``(sigma_call + sigma_put) / 2 - sigma_atm`` across matching conventions."""
    ensure_compatible_volatility_conventions(call_wing, put_wing)
    ensure_compatible_volatility_conventions(call_wing, atm)
    if len({call_wing.underlying_reference, put_wing.underlying_reference, atm.underlying_reference}) != 1:
        raise ValueError("Call wing, put wing, and ATM must reference the same underlying")
    if len({call_wing.expiry, put_wing.expiry, atm.expiry}) != 1 or call_wing.expiry is None:
        raise ValueError("Call wing, put wing, and ATM must share a non-null expiry")
    if len({call_wing.reference_date, put_wing.reference_date, atm.reference_date}) != 1:
        raise ValueError("Call wing, put wing, and ATM must share the same reference_date")
    if call_wing.option_wing is not OptionWing.CALL or put_wing.option_wing is not OptionWing.PUT:
        raise ValueError("Expected CALL option_wing for call_wing and PUT option_wing for put_wing")
    if call_wing.coordinate_value is None or put_wing.coordinate_value is None:
        raise ValueError("Both wing observations require coordinate_value (delta)")
    abs_delta = abs(call_wing.coordinate_value)
    if abs_delta != abs(put_wing.coordinate_value):
        raise ValueError("Wing deltas must match in magnitude")

    bf_value = ((call_wing.value + put_wing.value) / _TWO) - atm.value
    return ButterflyObservation(
        volatility_id=volatility_id,
        underlying_reference=call_wing.underlying_reference,
        reference_date=call_wing.reference_date,
        value=bf_value,
        delta=abs_delta,
        expiry=call_wing.expiry,
        butterfly_style=butterfly_style,
        model_convention=call_wing.model_convention,
        quote_scale=call_wing.quote_scale,
        annualisation_basis=call_wing.annualisation_basis,
        delta_type=call_wing.delta_type or DeltaType.FUTURES_DELTA,
        underlying_maturity=call_wing.underlying_maturity,
        currency=call_wing.currency,
        shift=call_wing.shift,
        provider_id=call_wing.provider_id,
        origin=ObservationOrigin.CALCULATED,
    )
