"""Contaminant and impurity concentration observations (including < LOD trace readings, Section 18.1 & 18.3)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .enums import QualityAttributeCategory, QualityMeasurementBasis
from .types import QualityObservation

__all__ = ("create_contaminant_observation",)


def create_contaminant_observation(
    contaminant_name: str,
    *,
    measured_value: Decimal | int | str | None,
    measurement_unit: str = "ppm",
    measurement_basis: QualityMeasurementBasis | str = QualityMeasurementBasis.DRY,
    **kwargs: Any,
) -> QualityObservation:
    """Create a contaminant/impurity :class:`QualityObservation` (e.g. arsenic, mercury, ash, TAN, water)."""
    kwargs.pop("attribute_category", None)
    obs = QualityObservation(
        attribute_reference=contaminant_name,
        measured_value=measured_value,  # type: ignore[arg-type]
        measurement_unit=measurement_unit,
        measurement_basis=measurement_basis,
        attribute_category=QualityAttributeCategory.CONTAMINANT,
        **kwargs,
    )
    if obs.measured_value is not None and obs.measured_value < 0:
        raise ValueError(f"Contaminant {contaminant_name!r} concentration cannot be negative")
    return obs
