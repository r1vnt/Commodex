"""Physical commodity inspection and laboratory assay measurement events."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import InstrumentId, _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import LifecycleEvent, TemporalPoint, _freeze_mapping, _opt_text, _temporal_point
from .types import DeliveryId, DeliveryMilestoneType, DeliveryObligationState

__all__ = (
    "InspectionRecord",
    "AssayRecord",
    "record_inspection",
    "record_assay",
)


@dataclass(frozen=True, slots=True)
class InspectionRecord:
    """Physical verification / independent surveyor inspection record."""

    inspection_id: str
    instrument_id: InstrumentId
    inspector_id: str
    inspected_at: TemporalPoint
    location: str
    passed: bool
    delivery_id: DeliveryId | None = None
    certificate_reference: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "inspection_id", _text(self.inspection_id, "inspection_id"))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "inspector_id", _text(self.inspector_id, "inspector_id"))
        pt = _temporal_point(self.inspected_at, "inspected_at")
        if pt is None:
            raise ValueError("inspected_at is required")
        object.__setattr__(self, "inspected_at", pt)
        object.__setattr__(self, "location", _text(self.location, "location"))
        if type(self.passed) is not bool:
            raise TypeError("passed must be a bool")
        if self.delivery_id is not None:
            object.__setattr__(self, "delivery_id", DeliveryId(self.delivery_id))
        object.__setattr__(self, "certificate_reference", _opt_text(self.certificate_reference, "certificate_reference"))


@dataclass(frozen=True, slots=True)
class AssayRecord:
    """Laboratory quality measurement / assay result (provisional or final)."""

    assay_id: str
    instrument_id: InstrumentId
    laboratory_id: str
    assayed_at: TemporalPoint
    measurements: Mapping[str, Decimal] = field(default_factory=dict)
    is_final: bool = True
    delivery_id: DeliveryId | None = None
    certificate_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "assay_id", _text(self.assay_id, "assay_id"))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "laboratory_id", _text(self.laboratory_id, "laboratory_id"))
        pt = _temporal_point(self.assayed_at, "assayed_at")
        if pt is None:
            raise ValueError("assayed_at is required")
        object.__setattr__(self, "assayed_at", pt)
        cleaned: dict[str, Decimal] = {}
        for k, v in self.measurements.items():
            dec = Decimal(v) if isinstance(v, int) else v
            if not isinstance(dec, Decimal) or not dec.is_finite():
                raise ValueError(f"Assay measurement {k!r} must be a finite Decimal")
            cleaned[_text(str(k), "attribute_id")] = dec
        object.__setattr__(self, "measurements", _freeze_mapping(cleaned, "measurements"))
        if type(self.is_final) is not bool:
            raise TypeError("is_final must be a bool")
        if self.delivery_id is not None:
            object.__setattr__(self, "delivery_id", DeliveryId(self.delivery_id))
        object.__setattr__(self, "certificate_reference", _opt_text(self.certificate_reference, "certificate_reference"))


def record_inspection(
    state: DeliveryObligationState,
    inspection: InspectionRecord,
    *,
    source_id: str,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> LifecycleEvent:
    """Emit an observed physical INSPECTION lifecycle event."""
    return create_observed_event(
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.QUALITY_RECONCILIATION,
        occurred_at=inspection.inspected_at,
        source_id=_text(source_id, "source_id"),
        status=LifecycleEventStatus.COMPLETED if inspection.passed else LifecycleEventStatus.FAILED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=state.specification_version,
        payload={
            "obligation_id": state.obligation_id,
            "milestone": DeliveryMilestoneType.INSPECTION.value,
            "inspection_id": inspection.inspection_id,
            "inspector_id": inspection.inspector_id,
            "passed": inspection.passed,
            "certificate_reference": inspection.certificate_reference,
        },
    ).to_lifecycle_event()


def record_assay(
    state: DeliveryObligationState,
    assay: AssayRecord,
    *,
    source_id: str,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> LifecycleEvent:
    """Emit an observed ASSAY quality measurement event."""
    return create_observed_event(
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.QUALITY_RECONCILIATION,
        occurred_at=assay.assayed_at,
        source_id=_text(source_id, "source_id"),
        status=LifecycleEventStatus.COMPLETED if assay.is_final else LifecycleEventStatus.OCCURRED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=state.specification_version,
        payload={
            "obligation_id": state.obligation_id,
            "milestone": DeliveryMilestoneType.ASSAY.value,
            "assay_id": assay.assay_id,
            "laboratory_id": assay.laboratory_id,
            "is_final": assay.is_final,
            "measurements": dict(assay.measurements),
        },
    ).to_lifecycle_event()
