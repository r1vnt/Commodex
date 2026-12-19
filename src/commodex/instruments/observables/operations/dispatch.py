"""Dispatch instructions and metered actual dispatch observations (Section 23)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from ..types import ObservationWindow
from .types import (
    DispatchDirection,
    FacilityKind,
    _freeze_meta,
    _non_negative_decimal,
    _opt_text,
    _opt_utc,
    _req_utc,
)

__all__ = (
    "DispatchInstructionObservation",
    "ActualDispatchObservation",
    "DispatchComplianceSummary",
    "create_dispatch_instruction",
    "create_actual_dispatch",
    "reconcile_dispatch_compliance",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class DispatchInstructionObservation:
    """Immutable externally supplied dispatch instruction (ISO/TSO/tolling counterparty target)."""

    instruction_id: str
    facility_id: str
    instructed_value: Decimal
    unit: str
    issued_at: datetime
    effective_window: ObservationWindow
    direction: DispatchDirection | str = DispatchDirection.GENERATION
    facility_kind: FacilityKind | str = FacilityKind.POWER_PLANT
    unit_id: str | None = None
    issuer_reference: str | None = None
    market_segment: str | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "instruction_id", _text(self.instruction_id, "instruction_id"))
        object.__setattr__(self, "facility_id", _text(self.facility_id, "facility_id"))
        object.__setattr__(self, "instructed_value", _non_negative_decimal(self.instructed_value, "instructed_value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "issued_at", _req_utc(self.issued_at, "issued_at"))
        if not isinstance(self.effective_window, ObservationWindow):
            raise TypeError("effective_window must be an ObservationWindow")
        object.__setattr__(
            self,
            "direction",
            self.direction if isinstance(self.direction, DispatchDirection) else DispatchDirection(str(self.direction)),
        )
        object.__setattr__(
            self,
            "facility_kind",
            self.facility_kind if isinstance(self.facility_kind, FacilityKind) else FacilityKind(str(self.facility_kind)),
        )
        object.__setattr__(self, "unit_id", _opt_text(self.unit_id, "unit_id"))
        object.__setattr__(self, "issuer_reference", _opt_text(self.issuer_reference, "issuer_reference"))
        object.__setattr__(self, "market_segment", _opt_text(self.market_segment, "market_segment"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(
            self,
            "origin",
            self.origin if isinstance(self.origin, ObservationOrigin) else ObservationOrigin(str(self.origin)),
        )
        object.__setattr__(
            self,
            "status",
            self.status if isinstance(self.status, ObservationStatus) else ObservationStatus(str(self.status)),
        )
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class ActualDispatchObservation:
    """Immutable externally supplied metered actual dispatch observation."""

    dispatch_id: str
    facility_id: str
    actual_value: Decimal
    unit: str
    interval: ObservationWindow
    direction: DispatchDirection | str = DispatchDirection.GENERATION
    facility_kind: FacilityKind | str = FacilityKind.POWER_PLANT
    instruction_reference: str | None = None
    unit_id: str | None = None
    meter_reference: str | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "dispatch_id", _text(self.dispatch_id, "dispatch_id"))
        object.__setattr__(self, "facility_id", _text(self.facility_id, "facility_id"))
        object.__setattr__(self, "actual_value", _non_negative_decimal(self.actual_value, "actual_value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        if not isinstance(self.interval, ObservationWindow):
            raise TypeError("interval must be an ObservationWindow")
        object.__setattr__(
            self,
            "direction",
            self.direction if isinstance(self.direction, DispatchDirection) else DispatchDirection(str(self.direction)),
        )
        object.__setattr__(
            self,
            "facility_kind",
            self.facility_kind if isinstance(self.facility_kind, FacilityKind) else FacilityKind(str(self.facility_kind)),
        )
        object.__setattr__(self, "instruction_reference", _opt_text(self.instruction_reference, "instruction_reference"))
        object.__setattr__(self, "unit_id", _opt_text(self.unit_id, "unit_id"))
        object.__setattr__(self, "meter_reference", _opt_text(self.meter_reference, "meter_reference"))
        object.__setattr__(self, "observed_at", _opt_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(
            self,
            "origin",
            self.origin if isinstance(self.origin, ObservationOrigin) else ObservationOrigin(str(self.origin)),
        )
        object.__setattr__(
            self,
            "status",
            self.status if isinstance(self.status, ObservationStatus) else ObservationStatus(str(self.status)),
        )
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class DispatchComplianceSummary:
    """Explicit comparison of metered actual dispatch against an issued dispatch instruction."""

    facility_id: str
    instruction_id: str
    dispatch_id: str
    instructed_value: Decimal
    actual_value: Decimal
    deviation: Decimal
    unit: str
    tolerance: Decimal | None = None
    within_tolerance: bool | None = None


def create_dispatch_instruction(
    instruction_id: str,
    *,
    facility_id: str,
    instructed_value: Decimal | int | str,
    unit: str,
    issued_at: datetime,
    effective_window: ObservationWindow,
    **kwargs: Any,
) -> DispatchInstructionObservation:
    """Create an immutable :class:`DispatchInstructionObservation`."""
    return DispatchInstructionObservation(
        instruction_id=instruction_id,
        facility_id=facility_id,
        instructed_value=instructed_value,  # type: ignore[arg-type]
        unit=unit,
        issued_at=issued_at,
        effective_window=effective_window,
        **kwargs,
    )


def create_actual_dispatch(
    dispatch_id: str,
    *,
    facility_id: str,
    actual_value: Decimal | int | str,
    unit: str,
    interval: ObservationWindow,
    **kwargs: Any,
) -> ActualDispatchObservation:
    """Create an immutable :class:`ActualDispatchObservation`."""
    return ActualDispatchObservation(
        dispatch_id=dispatch_id,
        facility_id=facility_id,
        actual_value=actual_value,  # type: ignore[arg-type]
        unit=unit,
        interval=interval,
        **kwargs,
    )


def reconcile_dispatch_compliance(
    instruction: DispatchInstructionObservation,
    actual: ActualDispatchObservation,
    *,
    tolerance: Decimal | int | str | None = None,
) -> DispatchComplianceSummary:
    """Compare metered actual dispatch to dispatch instruction in ``instruction.unit``."""
    if not isinstance(instruction, DispatchInstructionObservation) or not isinstance(actual, ActualDispatchObservation):
        raise TypeError("instruction must be DispatchInstructionObservation and actual must be ActualDispatchObservation")
    if instruction.facility_id != actual.facility_id:
        raise ValueError(f"Facility mismatch: {instruction.facility_id!r} vs {actual.facility_id!r}")
    if instruction.direction is not actual.direction:
        raise ValueError(f"Direction mismatch: {instruction.direction.value!r} vs {actual.direction.value!r}")

    if actual.unit.strip().lower() == instruction.unit.strip().lower():
        actual_aligned = actual.actual_value
    else:
        q = convert_units(Quantity(actual.actual_value, actual.unit), instruction.unit)
        actual_aligned = q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))

    deviation = actual_aligned - instruction.instructed_value
    tol = _non_negative_decimal(tolerance, "tolerance") if tolerance is not None else None
    within = abs(deviation) <= tol if tol is not None else None

    return DispatchComplianceSummary(
        facility_id=instruction.facility_id,
        instruction_id=instruction.instruction_id,
        dispatch_id=actual.dispatch_id,
        instructed_value=instruction.instructed_value,
        actual_value=actual_aligned,
        deviation=deviation,
        unit=instruction.unit,
        tolerance=tol,
        within_tolerance=within,
    )
