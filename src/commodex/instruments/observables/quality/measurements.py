"""General quality observation constructors and dispute-marking helpers (Section 18.2 & 18.3)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .enums import QualityObservationStatus
from .types import QualityObservation

__all__ = (
    "create_quality_observation",
    "mark_observation_disputed",
)


def create_quality_observation(
    attribute_reference: str,
    *,
    measured_value: Decimal | int | str | None,
    measurement_unit: str,
    **kwargs: Any,
) -> QualityObservation:
    """Create a :class:`QualityObservation` with full sampling and laboratory provenance."""
    return QualityObservation(
        attribute_reference=attribute_reference,
        measured_value=measured_value,  # type: ignore[arg-type]
        measurement_unit=measurement_unit,
        **kwargs,
    )


def mark_observation_disputed(
    obs: QualityObservation,
    *,
    reason: str = "",
    umpire_pending: bool = False,
) -> QualityObservation:
    """Return an immutable copy of ``obs`` marked ``DISPUTED`` (or ``UMPIRE_PENDING``)."""
    if not isinstance(obs, QualityObservation):
        raise TypeError("obs must be a QualityObservation")
    new_status = (
        QualityObservationStatus.UMPIRE_PENDING if umpire_pending else QualityObservationStatus.DISPUTED
    )
    return QualityObservation(
        attribute_reference=obs.attribute_reference,
        measured_value=obs.measured_value,
        measurement_unit=obs.measurement_unit,
        measurement_basis=obs.measurement_basis,
        sample_reference=obs.sample_reference,
        sample_location=obs.sample_location,
        sampled_at=obs.sampled_at,
        tested_at=obs.tested_at,
        reported_at=obs.reported_at,
        laboratory_reference=obs.laboratory_reference,
        measurement_method_reference=obs.measurement_method_reference,
        uncertainty=obs.uncertainty,
        detection_limit=obs.detection_limit,
        detection_status=obs.detection_status,
        status=new_status,
        commodity_sector=obs.commodity_sector,
        attribute_category=obs.attribute_category,
        origin=obs.origin,
        metadata={**dict(obs.metadata), "dispute_reason": reason},
    )
