"""Validation for inventory observations, storage fill levels, and reconciliation reports (Section 20)."""

from __future__ import annotations

from dataclasses import dataclass

from ....core.units.registry import parse_unit
from .types import (
    InventoryCategory,
    InventoryObservation,
    InventoryReconciliationResult,
    StorageLevelObservation,
)

__all__ = (
    "InventoryValidationIssue",
    "InventoryValidationResult",
    "validate_inventory_observation",
    "validate_storage_level",
    "validate_inventory_reconciliation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class InventoryValidationIssue:
    """Structured diagnostic emitted during inventory observation validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class InventoryValidationResult:
    """Immutable validation report for inventory observables."""

    is_valid: bool
    issues: tuple[InventoryValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def validate_inventory_observation(
    obs: InventoryObservation,
    *,
    require_registered_unit: bool = False,
) -> InventoryValidationResult:
    """Validate unit registration and category-specific metadata on an :class:`InventoryObservation`."""
    if not isinstance(obs, InventoryObservation):
        raise TypeError("obs must be an InventoryObservation")
    issues: list[InventoryValidationIssue] = []

    try:
        parse_unit(obs.unit)
    except Exception:
        issues.append(
            InventoryValidationIssue(
                code="UNREGISTERED_INVENTORY_UNIT",
                message=f"Inventory unit {obs.unit!r} is not registered in Core Units",
                severity="error" if require_registered_unit else "warning",
                field_path="unit",
            )
        )

    if obs.category in {InventoryCategory.ON_WARRANT, InventoryCategory.OFF_WARRANT} and obs.warehouse_id is None:
        issues.append(
            InventoryValidationIssue(
                code="WARRANT_INVENTORY_MISSING_WAREHOUSE",
                message=f"{obs.category.value} inventory should specify warehouse_id",
                severity="warning",
                field_path="warehouse_id",
            )
        )

    if obs.category is InventoryCategory.IN_TRANSIT and obs.shipment_reference is None:
        issues.append(
            InventoryValidationIssue(
                code="IN_TRANSIT_MISSING_SHIPMENT_REFERENCE",
                message="In-transit inventory should specify shipment_reference",
                severity="warning",
                field_path="shipment_reference",
            )
        )

    return InventoryValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_storage_level(obs: StorageLevelObservation) -> InventoryValidationResult:
    """Validate that working inventory does not exceed working capacity."""
    if not isinstance(obs, StorageLevelObservation):
        raise TypeError("obs must be a StorageLevelObservation")
    issues: list[InventoryValidationIssue] = []
    if obs.working_inventory > obs.working_capacity:
        issues.append(
            InventoryValidationIssue(
                code="WORKING_INVENTORY_EXCEEDS_CAPACITY",
                message=(
                    f"Working inventory ({obs.working_inventory} {obs.unit}) exceeds "
                    f"working capacity ({obs.working_capacity} {obs.unit})"
                ),
                field_path="working_inventory",
            )
        )
    return InventoryValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_inventory_reconciliation(result: InventoryReconciliationResult) -> InventoryValidationResult:
    """Emit an explicit diagnostic when observed closing inventory diverges from calculated closing inventory."""
    if not isinstance(result, InventoryReconciliationResult):
        raise TypeError("result must be an InventoryReconciliationResult")
    issues: list[InventoryValidationIssue] = []
    if not result.is_reconciled:
        issues.append(
            InventoryValidationIssue(
                code="INVENTORY_RECONCILIATION_VARIANCE",
                message=(
                    f"Observed closing ({result.observed_closing} {result.unit}) differs from calculated "
                    f"closing ({result.calculated_closing} {result.unit}) by {result.unexplained_variance} "
                    f"(tolerance={result.tolerance})"
                ),
                field_path="unexplained_variance",
            )
        )
    return InventoryValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
