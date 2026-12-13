"""Physical commodity quality confirmation delegating evaluation to Core Quality conventions."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ....core.conventions.quality import (
    AttributeEvaluation,
    QualitySpecification,
    evaluate_attribute_specification,
)
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import LifecycleEvent, TemporalPoint
from .types import DeliveryMilestoneType, DeliveryObligationState

__all__ = (
    "QualityConfirmationResult",
    "confirm_delivered_quality",
)


@dataclass(frozen=True, slots=True)
class QualityConfirmationResult:
    """Result of recognising delivered commodity quality against Core quality specifications."""

    state: DeliveryObligationState
    event: LifecycleEvent
    grade_id: str
    evaluations: tuple[AttributeEvaluation, ...] = ()
    all_within_spec: bool = True


def confirm_delivered_quality(
    state: DeliveryObligationState,
    *,
    grade_id: str,
    confirmed_at: TemporalPoint | datetime,
    source_id: str,
    assay_values: Mapping[str, Decimal | int] = (),  # type: ignore[assignment]
    specifications: Iterable[QualitySpecification] = (),
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> QualityConfirmationResult:
    """Evaluate delivered assay measurements against Core QualitySpecifications and confirm quality."""
    vals = dict(assay_values) if isinstance(assay_values, Mapping) else {}
    evals: list[AttributeEvaluation] = []
    for spec in specifications:
        if spec.attribute_id not in vals:
            raise ValueError(f"Missing assay value for required quality attribute {spec.attribute_id!r}")
        raw = vals[spec.attribute_id]
        dec = Decimal(raw) if isinstance(raw, int) else raw
        evals.append(evaluate_attribute_specification(spec, dec))

    all_ok = all(e.within_spec for e in evals)
    updated = replace(state, quality_confirmed=all_ok)
    cleaned_grade = _text(grade_id, "grade_id")
    ev = create_observed_event(
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.QUALITY_RECONCILIATION,
        occurred_at=confirmed_at,
        source_id=_text(source_id, "source_id"),
        status=LifecycleEventStatus.COMPLETED if all_ok else LifecycleEventStatus.FAILED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=state.specification_version,
        payload={
            "obligation_id": state.obligation_id,
            "milestone": DeliveryMilestoneType.QUALITY_CONFIRMATION.value,
            "grade_id": cleaned_grade,
            "all_within_spec": all_ok,
        },
    ).to_lifecycle_event()
    return QualityConfirmationResult(
        state=updated,
        event=ev,
        grade_id=cleaned_grade,
        evaluations=tuple(evals),
        all_within_spec=all_ok,
    )
