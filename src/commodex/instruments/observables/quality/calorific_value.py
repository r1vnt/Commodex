"""Calorific value (GCV/NCV) and Wobbe index observations for gas, LNG, and coal (Section 18.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .enums import CommodityQualitySector, QualityAttributeCategory, QualityMeasurementBasis
from .types import QualityObservation

__all__ = (
    "create_calorific_value_observation",
    "create_wobbe_index_observation",
)


def create_calorific_value_observation(
    *,
    measured_value: Decimal | int | str,
    measurement_unit: str = "kcal/kg",
    measurement_basis: QualityMeasurementBasis | str = QualityMeasurementBasis.NET_CALORIFIC,
    attribute_reference: str = "calorific_value",
    **kwargs: Any,
) -> QualityObservation:
    """Create a calorific-value (HHV/GCV or LHV/NCV) :class:`QualityObservation`."""
    kwargs.pop("attribute_category", None)
    obs = QualityObservation(
        attribute_reference=attribute_reference,
        measured_value=measured_value,  # type: ignore[arg-type]
        measurement_unit=measurement_unit,
        measurement_basis=measurement_basis,
        attribute_category=QualityAttributeCategory.CALORIFIC_VALUE,
        **kwargs,
    )
    if obs.measured_value is not None and obs.measured_value <= 0:
        raise ValueError("Calorific value must be strictly positive")
    return obs


def create_wobbe_index_observation(
    *,
    measured_value: Decimal | int | str,
    measurement_unit: str = "MJ/m^3",
    measurement_basis: QualityMeasurementBasis | str = QualityMeasurementBasis.GROSS_CALORIFIC,
    attribute_reference: str = "wobbe_index",
    **kwargs: Any,
) -> QualityObservation:
    """Create a natural-gas / LNG Wobbe index :class:`QualityObservation`."""
    kwargs.pop("attribute_category", None)
    kwargs.setdefault("commodity_sector", CommodityQualitySector.NATURAL_GAS)
    obs = QualityObservation(
        attribute_reference=attribute_reference,
        measured_value=measured_value,  # type: ignore[arg-type]
        measurement_unit=measurement_unit,
        measurement_basis=measurement_basis,
        attribute_category=QualityAttributeCategory.WOBBE_INDEX,
        **kwargs,
    )
    if obs.measured_value is not None and obs.measured_value <= 0:
        raise ValueError("Wobbe index must be strictly positive")
    return obs
