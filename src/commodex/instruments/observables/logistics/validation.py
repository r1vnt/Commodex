"""Validation for logistics observations, shipment chronology, laytime, and documentary consistency (Section 22)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ....core.calendar.durations import elapsed_hours
from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from .arrival import ArrivalObservation
from .bill_of_lading import BillOfLadingObservation
from .cargo import CargoObservation
from .departure import DepartureObservation
from .discharge import DischargeObservation
from .laytime import LaytimeObservation
from .loading import LoadingObservation

__all__ = (
    "LogisticsValidationIssue",
    "LogisticsValidationResult",
    "validate_shipment_chronology",
    "validate_laytime_consistency",
    "validate_bill_of_lading_vs_cargo",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class LogisticsValidationIssue:
    """Structured diagnostic emitted during logistics validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class LogisticsValidationResult:
    """Immutable validation report for logistics observables."""

    is_valid: bool
    issues: tuple[LogisticsValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def validate_shipment_chronology(
    *,
    loading_arrival: ArrivalObservation | None = None,
    loading: LoadingObservation | None = None,
    departure: DepartureObservation | None = None,
    discharge_arrival: ArrivalObservation | None = None,
    discharge: DischargeObservation | None = None,
    bol: BillOfLadingObservation | None = None,
) -> LogisticsValidationResult:
    """Validate shipment ID consistency and causal milestone ordering across supplied logistics observations.

    Missing milestones are skipped rather than fabricated.
    """
    issues: list[LogisticsValidationIssue] = []

    named_items: list[tuple[str, str]] = []
    for label, obj in (
        ("loading_arrival", loading_arrival),
        ("loading", loading),
        ("departure", departure),
        ("discharge_arrival", discharge_arrival),
        ("discharge", discharge),
        ("bol", bol),
    ):
        if obj is not None:
            named_items.append((label, obj.shipment_id))

    if named_items:
        expected_id = named_items[0][1]
        for label, sid in named_items[1:]:
            if sid != expected_id:
                issues.append(
                    LogisticsValidationIssue(
                        code="SHIPMENT_ID_MISMATCH",
                        message=f"{label}.shipment_id ({sid!r}) does not match {expected_id!r}",
                        field_path=f"{label}.shipment_id",
                    )
                )

    if loading_arrival is not None and loading is not None and loading.commenced_at is not None:
        if loading.commenced_at < loading_arrival.arrived_at:
            issues.append(
                LogisticsValidationIssue(
                    code="LOADING_BEFORE_ARRIVAL",
                    message="loading.commenced_at precedes loading_arrival.arrived_at",
                    field_path="loading.commenced_at",
                )
            )

    if loading is not None and departure is not None and loading.completed_at is not None:
        if departure.departed_at < loading.completed_at:
            issues.append(
                LogisticsValidationIssue(
                    code="DEPARTURE_BEFORE_LOADING_COMPLETION",
                    message="departure.departed_at precedes loading.completed_at",
                    field_path="departure.departed_at",
                )
            )

    if departure is not None and discharge_arrival is not None:
        if discharge_arrival.arrived_at < departure.departed_at:
            issues.append(
                LogisticsValidationIssue(
                    code="DISCHARGE_ARRIVAL_BEFORE_DEPARTURE",
                    message="discharge_arrival.arrived_at precedes departure.departed_at",
                    field_path="discharge_arrival.arrived_at",
                )
            )

    if discharge_arrival is not None and discharge is not None and discharge.commenced_at is not None:
        if discharge.commenced_at < discharge_arrival.arrived_at:
            issues.append(
                LogisticsValidationIssue(
                    code="DISCHARGE_BEFORE_ARRIVAL",
                    message="discharge.commenced_at precedes discharge_arrival.arrived_at",
                    field_path="discharge.commenced_at",
                )
            )

    if loading is not None and discharge is not None:
        if loading.completed_at is not None and discharge.commenced_at is not None:
            if discharge.commenced_at < loading.completed_at:
                issues.append(
                    LogisticsValidationIssue(
                        code="DISCHARGE_BEFORE_LOADING_COMPLETION",
                        message="discharge.commenced_at precedes loading.completed_at",
                        field_path="discharge.commenced_at",
                    )
                )

    if bol is not None and loading is not None and loading.commenced_at is not None:
        if bol.bol_date < loading.commenced_at.date():
            issues.append(
                LogisticsValidationIssue(
                    code="BOL_DATE_BEFORE_LOADING",
                    message="bol.bol_date precedes loading.commenced_at date",
                    field_path="bol.bol_date",
                )
            )

    return LogisticsValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_laytime_consistency(obs: LaytimeObservation) -> LogisticsValidationResult:
    """Validate that reported laytime_used_hours is consistent with its gross window and exception periods."""
    if not isinstance(obs, LaytimeObservation):
        raise TypeError("obs must be a LaytimeObservation")
    issues: list[LogisticsValidationIssue] = []

    if obs.commenced_at is not None and obs.completed_at is not None:
        gross = elapsed_hours(obs.commenced_at, obs.completed_at, as_decimal=True)
        excluded = sum((exc.excluded_hours for exc in obs.exceptions), _ZERO)
        if excluded > gross:
            issues.append(
                LogisticsValidationIssue(
                    code="EXCLUDED_EXCEEDS_GROSS_LAYTIME",
                    message=f"Excluded hours ({excluded}) exceed gross laytime window ({gross})",
                    field_path="exceptions",
                )
            )
        elif obs.laytime_used_hours > gross:
            issues.append(
                LogisticsValidationIssue(
                    code="LAYTIME_USED_EXCEEDS_GROSS_WINDOW",
                    message=f"laytime_used_hours ({obs.laytime_used_hours}) exceeds gross window ({gross})",
                    field_path="laytime_used_hours",
                )
            )

    return LogisticsValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_bill_of_lading_vs_cargo(
    bol: BillOfLadingObservation,
    cargo: CargoObservation,
    *,
    tolerance_abs: Decimal = Decimal("0"),
) -> LogisticsValidationResult:
    """Validate that Bill of Lading quantity matches its corresponding loaded cargo observation."""
    if not isinstance(bol, BillOfLadingObservation) or not isinstance(cargo, CargoObservation):
        raise TypeError("bol must be BillOfLadingObservation and cargo must be CargoObservation")
    issues: list[LogisticsValidationIssue] = []

    if bol.shipment_id != cargo.shipment_id:
        issues.append(
            LogisticsValidationIssue(
                code="SHIPMENT_ID_MISMATCH",
                message=f"bol.shipment_id ({bol.shipment_id!r}) != cargo.shipment_id ({cargo.shipment_id!r})",
                field_path="shipment_id",
            )
        )
        return LogisticsValidationResult(is_valid=False, issues=tuple(issues))

    if cargo.unit.strip().lower() == bol.unit.strip().lower():
        cargo_qty = cargo.quantity
    else:
        q = convert_units(Quantity(cargo.quantity, cargo.unit), bol.unit)
        cargo_qty = q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))

    if abs(bol.quantity - cargo_qty) > tolerance_abs:
        issues.append(
            LogisticsValidationIssue(
                code="BOL_CARGO_QUANTITY_MISMATCH",
                message=f"B/L quantity ({bol.quantity} {bol.unit}) differs from cargo ({cargo_qty} {bol.unit})",
                field_path="quantity",
            )
        )

    return LogisticsValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
