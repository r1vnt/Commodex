"""Gross quantity observations and explicit gross-to-net conversions (Section 16)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ....core.units.types import Quantity
from ..enums import ObservationOrigin
from .types import MeasurementBasis, QuantityObservation

__all__ = (
    "create_gross_quantity",
    "gross_to_net_quantity",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


def create_gross_quantity(
    quantity: Quantity | Decimal | int | str,
    *,
    unit: str | None = None,
    **kwargs: Any,
) -> QuantityObservation:
    """Create a gross-basis :class:`QuantityObservation`."""
    q = quantity if isinstance(quantity, Quantity) else Quantity(quantity, unit or "")
    kwargs.pop("measurement_basis", None)
    return QuantityObservation(quantity=q, measurement_basis=MeasurementBasis.GROSS, **kwargs)


def gross_to_net_quantity(
    gross_obs: QuantityObservation,
    *,
    tare_or_deduction: Decimal | None = None,
    bsw_fraction: Decimal | None = None,
) -> QuantityObservation:
    """Convert a gross quantity observation into a net-basis observation via explicit tare or BS&W fraction."""
    if not isinstance(gross_obs, QuantityObservation):
        raise TypeError("gross_obs must be a QuantityObservation")
    if gross_obs.measurement_basis is not MeasurementBasis.GROSS:
        raise ValueError(f"Expected GROSS measurement_basis (got {gross_obs.measurement_basis.value!r})")
    if (tare_or_deduction is None) == (bsw_fraction is None):
        raise ValueError("Supply exactly one of tare_or_deduction or bsw_fraction")

    if tare_or_deduction is not None:
        if isinstance(tare_or_deduction, (bool, float)) or tare_or_deduction < _ZERO:
            raise ValueError("tare_or_deduction must be a non-negative Decimal")
        net_val = gross_obs.value - tare_or_deduction
        meta_extra = {"tare_or_deduction": str(tare_or_deduction)}
    else:
        assert bsw_fraction is not None
        if isinstance(bsw_fraction, (bool, float)) or bsw_fraction < _ZERO or bsw_fraction >= _ONE:
            raise ValueError("bsw_fraction must satisfy 0 <= bsw_fraction < 1")
        net_val = gross_obs.value * (_ONE - bsw_fraction)
        meta_extra = {"bsw_fraction": str(bsw_fraction)}

    if net_val < _ZERO:
        raise ValueError(f"Derived net quantity cannot be negative (got {net_val})")

    return QuantityObservation(
        quantity=Quantity(net_val, gross_obs.unit),
        quantity_stage=gross_obs.quantity_stage,
        provenance_kind=gross_obs.provenance_kind,
        measurement_basis=MeasurementBasis.NET,
        measurement_method=gross_obs.measurement_method,
        measurement_interval=gross_obs.measurement_interval,
        reference_conditions=gross_obs.reference_conditions,
        measurement_uncertainty=gross_obs.measurement_uncertainty,
        source_reference=gross_obs.source_reference,
        observable_id=gross_obs.observable_id,
        commodity=gross_obs.commodity,
        location=gross_obs.location,
        reference_date=gross_obs.reference_date,
        observed_at=gross_obs.observed_at,
        published_at=gross_obs.published_at,
        origin=ObservationOrigin.CALCULATED,
        status=gross_obs.status,
        metadata={**dict(gross_obs.metadata), "gross_value": str(gross_obs.value), **meta_extra},
    )
