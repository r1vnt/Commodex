"""Net quantity observations and explicit net-to-gross conversions (Section 16)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ....core.units.types import Quantity
from ..enums import ObservationOrigin
from .types import MeasurementBasis, QuantityObservation

__all__ = (
    "create_net_quantity",
    "net_to_gross_quantity",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


def create_net_quantity(
    quantity: Quantity | Decimal | int | str,
    *,
    unit: str | None = None,
    **kwargs: Any,
) -> QuantityObservation:
    """Create a net-basis :class:`QuantityObservation`."""
    q = quantity if isinstance(quantity, Quantity) else Quantity(quantity, unit or "")
    kwargs.pop("measurement_basis", None)
    return QuantityObservation(quantity=q, measurement_basis=MeasurementBasis.NET, **kwargs)


def net_to_gross_quantity(
    net_obs: QuantityObservation,
    *,
    tare_or_deduction: Decimal | None = None,
    bsw_fraction: Decimal | None = None,
) -> QuantityObservation:
    """Convert a net quantity observation into a gross-basis observation via explicit tare or BS&W fraction."""
    if not isinstance(net_obs, QuantityObservation):
        raise TypeError("net_obs must be a QuantityObservation")
    if net_obs.measurement_basis is not MeasurementBasis.NET:
        raise ValueError(f"Expected NET measurement_basis (got {net_obs.measurement_basis.value!r})")
    if (tare_or_deduction is None) == (bsw_fraction is None):
        raise ValueError("Supply exactly one of tare_or_deduction or bsw_fraction")

    if tare_or_deduction is not None:
        if isinstance(tare_or_deduction, (bool, float)) or tare_or_deduction < _ZERO:
            raise ValueError("tare_or_deduction must be a non-negative Decimal")
        gross_val = net_obs.value + tare_or_deduction
        meta_extra = {"tare_or_deduction": str(tare_or_deduction)}
    else:
        assert bsw_fraction is not None
        if isinstance(bsw_fraction, (bool, float)) or bsw_fraction < _ZERO or bsw_fraction >= _ONE:
            raise ValueError("bsw_fraction must satisfy 0 <= bsw_fraction < 1")
        gross_val = net_obs.value / (_ONE - bsw_fraction)
        meta_extra = {"bsw_fraction": str(bsw_fraction)}

    return QuantityObservation(
        quantity=Quantity(gross_val, net_obs.unit),
        quantity_stage=net_obs.quantity_stage,
        provenance_kind=net_obs.provenance_kind,
        measurement_basis=MeasurementBasis.GROSS,
        measurement_method=net_obs.measurement_method,
        measurement_interval=net_obs.measurement_interval,
        reference_conditions=net_obs.reference_conditions,
        measurement_uncertainty=net_obs.measurement_uncertainty,
        source_reference=net_obs.source_reference,
        observable_id=net_obs.observable_id,
        commodity=net_obs.commodity,
        location=net_obs.location,
        reference_date=net_obs.reference_date,
        observed_at=net_obs.observed_at,
        published_at=net_obs.published_at,
        origin=ObservationOrigin.CALCULATED,
        status=net_obs.status,
        metadata={**dict(net_obs.metadata), "net_value": str(net_obs.value), **meta_extra},
    )
