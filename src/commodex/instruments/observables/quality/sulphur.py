"""Sulphur concentration observations for crude oil, refined products, and coal (Section 18.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .enums import QualityAttributeCategory, QualityMeasurementBasis
from .types import QualityObservation

__all__ = ("create_sulphur_observation",)


def create_sulphur_observation(
    *,
    measured_value: Decimal | int | str | None,
    measurement_unit: str = "wt%",
    attribute_reference: str = "sulphur",
    measurement_basis: QualityMeasurementBasis | str = QualityMeasurementBasis.AS_RECEIVED,
    **kwargs: Any,
) -> QualityObservation:
    """Create a sulphur-content :class:`QualityObservation` (supports quantified or censored < LOD readings)."""
    kwargs.pop("attribute_category", None)
    obs = QualityObservation(
        attribute_reference=attribute_reference,
        measured_value=measured_value,  # type: ignore[arg-type]
        measurement_unit=measurement_unit,
        measurement_basis=measurement_basis,
        attribute_category=QualityAttributeCategory.SULPHUR,
        **kwargs,
    )
    if obs.measured_value is not None and obs.measured_value < 0:
        raise ValueError("Sulphur concentration cannot be negative")
    return obs
