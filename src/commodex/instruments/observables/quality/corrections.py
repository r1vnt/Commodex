"""Audited laboratory result corrections preserving original observations (Section 18.3)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from .enums import DetectionStatus, QualityObservationStatus
from .types import DetectionLimit, QualityCorrectionRecord, QualityObservation

__all__ = (
    "QualityCorrectionRecord",
    "apply_quality_correction",
)


def apply_quality_correction(
    original: QualityObservation,
    *,
    corrected_value: Decimal | int | str | None,
    detection_status: DetectionStatus | str = DetectionStatus.QUANTIFIED,
    detection_limit: DetectionLimit | None = None,
    revised_at: datetime | None = None,
    reason: str = "",
    laboratory_reference: str | None = None,
) -> QualityCorrectionRecord:
    """Issue a corrected :class:`QualityObservation` preserving original reading, status, and exact delta."""
    if not isinstance(original, QualityObservation):
        raise TypeError("original must be a QualityObservation")

    corrected = QualityObservation(
        attribute_reference=original.attribute_reference,
        measured_value=corrected_value,  # type: ignore[arg-type]
        measurement_unit=original.measurement_unit,
        measurement_basis=original.measurement_basis,
        sample_reference=original.sample_reference,
        sample_location=original.sample_location,
        sampled_at=original.sampled_at,
        tested_at=original.tested_at,
        reported_at=revised_at or original.reported_at,
        laboratory_reference=laboratory_reference or original.laboratory_reference,
        measurement_method_reference=original.measurement_method_reference,
        uncertainty=original.uncertainty,
        detection_limit=detection_limit if detection_limit is not None else original.detection_limit,
        detection_status=detection_status,
        status=QualityObservationStatus.CORRECTED,
        commodity_sector=original.commodity_sector,
        attribute_category=original.attribute_category,
        origin=original.origin,
        metadata={
            **dict(original.metadata),
            "prior_value": str(original.measured_value) if original.measured_value is not None else None,
            "prior_detection_status": original.detection_status.value,
            "correction_reason": reason,
        },
    )
    delta: Decimal | None = None
    if original.measured_value is not None and corrected.measured_value is not None:
        delta = corrected.measured_value - original.measured_value

    return QualityCorrectionRecord(
        original_observation=original,
        corrected_observation=corrected,
        delta=delta,
        revised_at=revised_at,
        reason=reason,
        laboratory_reference=laboratory_reference or original.laboratory_reference,
    )
