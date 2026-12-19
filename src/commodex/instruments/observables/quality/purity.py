"""Purity and precious-metal fineness quality observations (Section 18.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .enums import CommodityQualitySector, QualityAttributeCategory, QualityMeasurementBasis
from .types import QualityObservation

__all__ = (
    "create_purity_observation",
    "create_precious_metal_fineness_observation",
    "fineness_to_purity_percent",
    "purity_percent_to_fineness",
)

_TEN = Decimal("10")


def fineness_to_purity_percent(fineness_parts_per_thousand: Decimal) -> Decimal:
    """Convert millesimal fineness (e.g. ``999.5``) to purity percentage (``99.95``)."""
    if isinstance(fineness_parts_per_thousand, (bool, float)) or not isinstance(fineness_parts_per_thousand, Decimal):
        raise TypeError("fineness_parts_per_thousand must be a Decimal")
    if fineness_parts_per_thousand < 0 or fineness_parts_per_thousand > Decimal("1000"):
        raise ValueError("Fineness must lie within [0, 1000]")
    return fineness_parts_per_thousand / _TEN


def purity_percent_to_fineness(purity_pct: Decimal) -> Decimal:
    """Convert purity percentage (e.g. ``99.95``) to millesimal fineness (``999.5``)."""
    if isinstance(purity_pct, (bool, float)) or not isinstance(purity_pct, Decimal):
        raise TypeError("purity_pct must be a Decimal")
    if purity_pct < 0 or purity_pct > Decimal("100"):
        raise ValueError("Purity percentage must lie within [0, 100]")
    return purity_pct * _TEN


def create_purity_observation(
    *,
    measured_value: Decimal | int | str,
    measurement_unit: str = "%",
    attribute_reference: str = "purity",
    measurement_basis: QualityMeasurementBasis | str = QualityMeasurementBasis.DRY,
    **kwargs: Any,
) -> QualityObservation:
    """Create a purity :class:`QualityObservation` (metals, chemicals, water, concentrates)."""
    kwargs.pop("attribute_category", None)
    return QualityObservation(
        attribute_reference=attribute_reference,
        measured_value=measured_value,  # type: ignore[arg-type]
        measurement_unit=measurement_unit,
        measurement_basis=measurement_basis,
        attribute_category=QualityAttributeCategory.PURITY,
        **kwargs,
    )


def create_precious_metal_fineness_observation(
    *,
    fineness: Decimal | int | str,
    attribute_reference: str = "fineness",
    **kwargs: Any,
) -> QualityObservation:
    """Create a precious-metal millesimal fineness (‰) :class:`QualityObservation`."""
    kwargs.pop("attribute_category", None)
    kwargs.setdefault("commodity_sector", CommodityQualitySector.PRECIOUS_METALS)
    kwargs.setdefault("measurement_basis", QualityMeasurementBasis.CONTAINED_METAL)
    obs = QualityObservation(
        attribute_reference=attribute_reference,
        measured_value=fineness,  # type: ignore[arg-type]
        measurement_unit="permille",
        attribute_category=QualityAttributeCategory.FINENESS,
        **kwargs,
    )
    if obs.measured_value is not None and (obs.measured_value < 0 or obs.measured_value > Decimal("1000")):
        raise ValueError(f"Precious metal fineness must lie in [0, 1000] (got {obs.measured_value})")
    return obs
