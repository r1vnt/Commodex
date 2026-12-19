"""Analytical wet/dry/as-received measurement-basis conversions for quality concentrations (Section 18.3)."""

from __future__ import annotations

from decimal import Decimal

from ..enums import ObservationOrigin
from .detection_limits import require_quantified_value
from .enums import QualityMeasurementBasis
from .types import QualityObservation

__all__ = (
    "ensure_compatible_quality_basis",
    "convert_concentration_as_received_to_dry",
    "convert_concentration_dry_to_as_received",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


def ensure_compatible_quality_basis(first: QualityObservation, second: QualityObservation) -> None:
    """Verify two quality observations share the same analytical :class:`QualityMeasurementBasis`."""
    if not isinstance(first, QualityObservation) or not isinstance(second, QualityObservation):
        raise TypeError("Both arguments must be QualityObservation instances")
    if first.measurement_basis is not second.measurement_basis:
        raise ValueError(
            f"Incompatible quality measurement bases ({first.measurement_basis.value!r} vs "
            f"{second.measurement_basis.value!r}); convert to a common basis explicitly"
        )


def convert_concentration_as_received_to_dry(
    obs: QualityObservation,
    *,
    moisture_fraction: Decimal,
) -> QualityObservation:
    """Convert an as-received (wet) concentration to dry basis: ``C_dry = C_ar / (1 - M)``."""
    val = require_quantified_value(obs)
    if obs.measurement_basis is not QualityMeasurementBasis.AS_RECEIVED:
        raise ValueError(f"Expected AS_RECEIVED basis (got {obs.measurement_basis.value!r})")
    if isinstance(moisture_fraction, (bool, float)) or moisture_fraction < _ZERO or moisture_fraction >= _ONE:
        raise ValueError("moisture_fraction must satisfy 0 <= moisture_fraction < 1")

    dry_val = val / (_ONE - moisture_fraction)
    return QualityObservation(
        attribute_reference=obs.attribute_reference,
        measured_value=dry_val,
        measurement_unit=obs.measurement_unit,
        measurement_basis=QualityMeasurementBasis.DRY,
        sample_reference=obs.sample_reference,
        sample_location=obs.sample_location,
        sampled_at=obs.sampled_at,
        tested_at=obs.tested_at,
        reported_at=obs.reported_at,
        laboratory_reference=obs.laboratory_reference,
        measurement_method_reference=obs.measurement_method_reference,
        uncertainty=obs.uncertainty,
        status=obs.status,
        commodity_sector=obs.commodity_sector,
        attribute_category=obs.attribute_category,
        origin=ObservationOrigin.CALCULATED,
        metadata={
            **dict(obs.metadata),
            "converted_from_basis": "as_received",
            "as_received_value": str(val),
            "moisture_fraction": str(moisture_fraction),
        },
    )


def convert_concentration_dry_to_as_received(
    obs: QualityObservation,
    *,
    moisture_fraction: Decimal,
) -> QualityObservation:
    """Convert a dry-basis concentration to as-received (wet) basis: ``C_ar = C_dry * (1 - M)``."""
    val = require_quantified_value(obs)
    if obs.measurement_basis is not QualityMeasurementBasis.DRY:
        raise ValueError(f"Expected DRY basis (got {obs.measurement_basis.value!r})")
    if isinstance(moisture_fraction, (bool, float)) or moisture_fraction < _ZERO or moisture_fraction >= _ONE:
        raise ValueError("moisture_fraction must satisfy 0 <= moisture_fraction < 1")

    ar_val = val * (_ONE - moisture_fraction)
    return QualityObservation(
        attribute_reference=obs.attribute_reference,
        measured_value=ar_val,
        measurement_unit=obs.measurement_unit,
        measurement_basis=QualityMeasurementBasis.AS_RECEIVED,
        sample_reference=obs.sample_reference,
        sample_location=obs.sample_location,
        sampled_at=obs.sampled_at,
        tested_at=obs.tested_at,
        reported_at=obs.reported_at,
        laboratory_reference=obs.laboratory_reference,
        measurement_method_reference=obs.measurement_method_reference,
        uncertainty=obs.uncertainty,
        status=obs.status,
        commodity_sector=obs.commodity_sector,
        attribute_category=obs.attribute_category,
        origin=ObservationOrigin.CALCULATED,
        metadata={
            **dict(obs.metadata),
            "converted_from_basis": "dry",
            "dry_value": str(val),
            "moisture_fraction": str(moisture_fraction),
        },
    )
