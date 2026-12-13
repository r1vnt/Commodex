"""Validation of physical delivery obligation state and dimensional consistency."""

from __future__ import annotations

from dataclasses import dataclass

from .types import (
    DeliveryLifecycleStatus,
    DeliveryObligationState,
    convert_delivery_quantity,
)

__all__ = (
    "DeliveryValidationIssue",
    "DeliveryValidationResult",
    "validate_delivery_state",
)


@dataclass(frozen=True, slots=True)
class DeliveryValidationIssue:
    code: str
    message: str


@dataclass(frozen=True, slots=True)
class DeliveryValidationResult:
    obligation_id: str
    issues: tuple[DeliveryValidationIssue, ...] = ()

    @property
    def is_valid(self) -> bool:
        return not self.issues

    def raise_if_invalid(self) -> None:
        if self.issues:
            summary = "; ".join(f"[{i.code}] {i.message}" for i in self.issues)
            raise ValueError(f"Delivery validation failed: {summary}")


def validate_delivery_state(state: DeliveryObligationState) -> DeliveryValidationResult:
    """Validate dimensional unit compatibility, chronological bounds, and completion state."""
    if not isinstance(state, DeliveryObligationState):
        raise TypeError("state must be a DeliveryObligationState")
    issues: list[DeliveryValidationIssue] = []

    if (
        state.first_delivery_date is not None
        and state.last_delivery_date is not None
        and state.last_delivery_date < state.first_delivery_date
    ):
        issues.append(
            DeliveryValidationIssue(
                code="LC_DEL_INVALID_DATE_BOUNDS",
                message="last_delivery_date cannot precede first_delivery_date",
            )
        )

    for rec in state.active_records():
        try:
            convert_delivery_quantity(rec.quantity, rec.quantity_unit, state.quantity_unit)
        except Exception as exc:
            issues.append(
                DeliveryValidationIssue(
                    code="LC_DEL_INCOMPATIBLE_UNIT",
                    message=f"Record {rec.delivery_id!r} unit {rec.quantity_unit!r} incompatible with {state.quantity_unit!r}: {exc}",
                )
            )

    if state.status is DeliveryLifecycleStatus.COMPLETED and state.completed_at is None:
        issues.append(
            DeliveryValidationIssue(
                code="LC_DEL_MISSING_COMPLETED_AT",
                message="COMPLETED delivery obligation requires completed_at",
            )
        )

    return DeliveryValidationResult(obligation_id=state.obligation_id, issues=tuple(issues))
