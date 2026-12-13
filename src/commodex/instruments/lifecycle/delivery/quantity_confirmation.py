"""Contractual delivered quantity confirmation (with Core Units & tolerance evaluation)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ....core.conventions.delivery import ToleranceEvaluation, evaluate_delivery_tolerance
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import LifecycleEvent, TemporalPoint
from .types import (
    DeliveryMilestoneType,
    DeliveryObligationState,
    convert_delivery_quantity,
)

__all__ = (
    "QuantityConfirmationResult",
    "confirm_delivered_quantity",
)


@dataclass(frozen=True, slots=True)
class QuantityConfirmationResult:
    """Result of recognising final/confirmed physical delivered quantity."""

    state: DeliveryObligationState
    event: LifecycleEvent
    confirmed_quantity: Decimal
    quantity_unit: str
    tolerance_evaluation: ToleranceEvaluation | None = None


def confirm_delivered_quantity(
    state: DeliveryObligationState,
    *,
    confirmed_quantity: Decimal | int,
    quantity_unit: str,
    confirmed_at: TemporalPoint | datetime,
    source_id: str,
    measurement_basis: str | None = None,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> QuantityConfirmationResult:
    """Confirm recognised physical quantity via Core Units conversion and Core tolerance evaluation."""
    converted = convert_delivery_quantity(confirmed_quantity, quantity_unit, state.quantity_unit)
    tol_eval = (
        evaluate_delivery_tolerance(
            state.tolerance,
            contracted_quantity=state.contracted_quantity,
            delivered_quantity=converted,
        )
        if state.tolerance is not None
        else None
    )
    updated = replace(state, quantity_confirmed=True)
    ev = create_observed_event(
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.QUANTITY_RECONCILIATION,
        occurred_at=confirmed_at,
        source_id=_text(source_id, "source_id"),
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=state.specification_version,
        payload={
            "obligation_id": state.obligation_id,
            "milestone": DeliveryMilestoneType.QUANTITY_CONFIRMATION.value,
            "confirmed_quantity": converted,
            "quantity_unit": state.quantity_unit,
            "measurement_basis": measurement_basis,
            "within_tolerance": tol_eval.within_tolerance if tol_eval is not None else None,
        },
    ).to_lifecycle_event()
    return QuantityConfirmationResult(
        state=updated,
        event=ev,
        confirmed_quantity=converted,
        quantity_unit=state.quantity_unit,
        tolerance_evaluation=tol_eval,
    )
