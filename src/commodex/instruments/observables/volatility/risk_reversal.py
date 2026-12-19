"""Risk reversal skew quotation constructors and wing-difference helper (Section 14)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin
from .enums import DeltaType, OptionWing
from .quotation_conventions import ensure_compatible_volatility_conventions
from .types import RiskReversalObservation, VolatilityObservation

__all__ = (
    "RiskReversalObservation",
    "create_risk_reversal",
    "derive_risk_reversal_from_wings",
)


def create_risk_reversal(
    volatility_id: str,
    *,
    underlying_reference: str,
    reference_date: date,
    value: Decimal | int | str,
    delta: Decimal | int | str,
    expiry: date | str,
    **kwargs: Any,
) -> RiskReversalObservation:
    """Create an externally supplied :class:`RiskReversalObservation`."""
    return RiskReversalObservation(
        volatility_id=volatility_id,
        underlying_reference=underlying_reference,
        reference_date=reference_date,
        value=value,  # type: ignore[arg-type]
        delta=delta,  # type: ignore[arg-type]
        expiry=expiry,
        **kwargs,
    )


def derive_risk_reversal_from_wings(
    call_wing: VolatilityObservation,
    put_wing: VolatilityObservation,
    *,
    volatility_id: str,
) -> RiskReversalObservation:
    """Compute exact ``sigma_call - sigma_put`` from matching call/put wing points (never mixes conventions)."""
    ensure_compatible_volatility_conventions(call_wing, put_wing)
    if call_wing.underlying_reference != put_wing.underlying_reference:
        raise ValueError("Call and put wings must reference the same underlying")
    if call_wing.expiry != put_wing.expiry or call_wing.expiry is None:
        raise ValueError("Call and put wings must share a non-null expiry")
    if call_wing.reference_date != put_wing.reference_date:
        raise ValueError("Call and put wings must share the same reference_date")
    if call_wing.option_wing is not OptionWing.CALL or put_wing.option_wing is not OptionWing.PUT:
        raise ValueError("Expected CALL option_wing for call_wing and PUT option_wing for put_wing")
    if call_wing.coordinate_value is None or put_wing.coordinate_value is None:
        raise ValueError("Both wing observations require coordinate_value (delta)")
    abs_delta = abs(call_wing.coordinate_value)
    if abs_delta != abs(put_wing.coordinate_value):
        raise ValueError(f"Wing deltas must match in magnitude ({abs_delta} vs {abs(put_wing.coordinate_value)})")

    return RiskReversalObservation(
        volatility_id=volatility_id,
        underlying_reference=call_wing.underlying_reference,
        reference_date=call_wing.reference_date,
        value=call_wing.value - put_wing.value,
        delta=abs_delta,
        expiry=call_wing.expiry,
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
