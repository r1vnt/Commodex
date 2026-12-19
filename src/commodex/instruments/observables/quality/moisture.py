"""Moisture content observations for coal, grains, concentrates, cocoa, and dairy (Section 18.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .enums import QualityAttributeCategory, QualityMeasurementBasis
from .types import QualityObservation

__all__ = ("create_moisture_observation",)


def create_moisture_observation(
    *,
    measured_value: Decimal | int | str,
    measurement_unit: str = "%",
    attribute_reference: str = "moisture",
    measurement_basis: QualityMeasurementBasis | str = QualityMeasurementBasis.AS_RECEIVED,
    **kwargs: Any,
) -> QualityObservation:
    """Create a moisture-content :class:`QualityObservation` checking physical percentage/fraction bounds."""
    kwargs.pop("attribute_category", None)
    obs = QualityObservation(
        attribute_reference=attribute_reference,
        measured_value=measured_value,  # type: ignore[arg-type]
        measurement_unit=measurement_unit,
        measurement_basis=measurement_basis,
        attribute_category=QualityAttributeCategory.MOISTURE,
        **kwargs,
    )
    if obs.measured_value is not None:
        u = measurement_unit.strip().lower()
        if u in {"%", "wt%", "percent"} and (obs.measured_value < 0 or obs.measured_value > Decimal("100")):
            raise ValueError(f"Moisture percentage must lie in [0, 100] (got {obs.measured_value})")
        if u == "fraction" and (obs.measured_value < 0 or obs.measured_value > Decimal("1")):
            raise ValueError(f"Moisture fraction must lie in [0, 1] (got {obs.measured_value})")
    return obs
