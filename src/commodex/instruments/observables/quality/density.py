"""Density, specific gravity, and API gravity observations for crude oil and LNG (Section 18.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .enums import CommodityQualitySector, QualityAttributeCategory, QualityMeasurementBasis
from .types import QualityObservation

__all__ = (
    "create_density_observation",
    "create_api_gravity_observation",
    "api_gravity_to_specific_gravity",
    "specific_gravity_to_api_gravity",
)

_API_NUM = Decimal("141.5")
_API_OFF = Decimal("131.5")


def api_gravity_to_specific_gravity(api_gravity: Decimal) -> Decimal:
    """Exact petroleum conversion ``SG(60F/60F) = 141.5 / (API + 131.5)``."""
    if isinstance(api_gravity, (bool, float)) or not isinstance(api_gravity, Decimal):
        raise TypeError("api_gravity must be a Decimal")
    denom = api_gravity + _API_OFF
    if denom <= 0:
        raise ValueError("API gravity + 131.5 must be positive")
    return _API_NUM / denom


def specific_gravity_to_api_gravity(specific_gravity: Decimal) -> Decimal:
    """Exact petroleum conversion ``API = (141.5 / SG(60F/60F)) - 131.5``."""
    if isinstance(specific_gravity, (bool, float)) or not isinstance(specific_gravity, Decimal):
        raise TypeError("specific_gravity must be a Decimal")
    if specific_gravity <= 0:
        raise ValueError("specific_gravity must be strictly positive")
    return (_API_NUM / specific_gravity) - _API_OFF


def create_density_observation(
    *,
    measured_value: Decimal | int | str,
    measurement_unit: str = "kg/m^3",
    attribute_reference: str = "density",
    measurement_basis: QualityMeasurementBasis | str = QualityMeasurementBasis.STANDARD_CONDITIONS,
    **kwargs: Any,
) -> QualityObservation:
    """Create a physical density :class:`QualityObservation` (e.g. crude oil, LNG, refined products)."""
    kwargs.pop("attribute_category", None)
    obs = QualityObservation(
        attribute_reference=attribute_reference,
        measured_value=measured_value,  # type: ignore[arg-type]
        measurement_unit=measurement_unit,
        measurement_basis=measurement_basis,
        attribute_category=QualityAttributeCategory.DENSITY,
        **kwargs,
    )
    if obs.measured_value is not None and obs.measured_value <= 0:
        raise ValueError("Density must be strictly positive")
    return obs


def create_api_gravity_observation(
    *,
    api_gravity: Decimal | int | str,
    attribute_reference: str = "api_gravity",
    **kwargs: Any,
) -> QualityObservation:
    """Create a crude-oil API gravity (degAPI at 60°F) :class:`QualityObservation`."""
    kwargs.pop("attribute_category", None)
    kwargs.setdefault("commodity_sector", CommodityQualitySector.CRUDE_OIL)
    kwargs.setdefault("measurement_basis", QualityMeasurementBasis.STANDARD_CONDITIONS)
    return QualityObservation(
        attribute_reference=attribute_reference,
        measured_value=api_gravity,  # type: ignore[arg-type]
        measurement_unit="degAPI",
        attribute_category=QualityAttributeCategory.API_GRAVITY,
        **kwargs,
    )
