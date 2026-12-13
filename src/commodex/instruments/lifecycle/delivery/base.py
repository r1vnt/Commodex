"""Base delivery progress computation (Core Units + Core Conventions tolerance) and result container."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ....core.conventions.delivery import ToleranceEvaluation, evaluate_delivery_tolerance
from ..types import LifecycleEvent
from .types import (
    DeliveryLifecycleStatus,
    DeliveryObligationState,
    convert_delivery_quantity,
)

__all__ = (
    "DeliveryActionResult",
    "DeliveryProgress",
    "compute_delivery_progress",
)


@dataclass(frozen=True, slots=True)
class DeliveryActionResult:
    """Updated immutable :class:`DeliveryObligationState` and emitted :class:`LifecycleEvent`."""

    state: DeliveryObligationState
    event: LifecycleEvent


@dataclass(frozen=True, slots=True)
class DeliveryProgress:
    """Exact Decimal progress summary for a physical delivery obligation (Section 10.4)."""

    contracted_quantity: Decimal
    quantity_unit: str
    cumulative_delivered: Decimal
    cumulative_accepted: Decimal
    cumulative_rejected: Decimal
    outstanding_quantity: Decimal
    delivered_fraction: Decimal
    delivered_percent: Decimal
    tolerance_evaluation: ToleranceEvaluation | None
    derived_status: DeliveryLifecycleStatus


def compute_delivery_progress(state: DeliveryObligationState) -> DeliveryProgress:
    """Compute cumulative delivered, accepted, rejected, and outstanding quantities via Core Units & Conventions."""
    if not isinstance(state, DeliveryObligationState):
        raise TypeError("state must be a DeliveryObligationState")

    unit = state.quantity_unit
    cum_delivered = Decimal("0")
    cum_accepted = Decimal("0")
    cum_rejected = Decimal("0")

    for rec in state.active_records():
        cum_delivered += convert_delivery_quantity(rec.quantity, rec.quantity_unit, unit)
        if rec.accepted_quantity is not None:
            cum_accepted += convert_delivery_quantity(rec.accepted_quantity, rec.quantity_unit, unit)
        if rec.rejected_quantity > 0:
            cum_rejected += convert_delivery_quantity(rec.rejected_quantity, rec.quantity_unit, unit)

    effective_for_outstanding = cum_accepted if cum_accepted > 0 else (cum_delivered - cum_rejected)
    outstanding = max(Decimal("0"), state.contracted_quantity - effective_for_outstanding)
    fraction = effective_for_outstanding / state.contracted_quantity
    percent = fraction * Decimal("100")

    tol_eval: ToleranceEvaluation | None = None
    if state.tolerance is not None:
        tol_eval = evaluate_delivery_tolerance(
            state.tolerance,
            contracted_quantity=state.contracted_quantity,
            delivered_quantity=effective_for_outstanding,
        )

    if state.status in {DeliveryLifecycleStatus.COMPLETED, DeliveryLifecycleStatus.CANCELLED}:
        derived = state.status
    elif cum_delivered == 0:
        derived = state.status
    elif tol_eval is not None and tol_eval.excess_beyond_tolerance > 0:
        derived = DeliveryLifecycleStatus.EXCESS
    elif tol_eval is None and effective_for_outstanding > state.contracted_quantity:
        derived = DeliveryLifecycleStatus.EXCESS
    elif outstanding > 0:
        derived = DeliveryLifecycleStatus.PARTIAL
    elif cum_accepted >= state.contracted_quantity or (tol_eval is not None and tol_eval.within_tolerance and cum_accepted > 0):
        derived = DeliveryLifecycleStatus.ACCEPTED
    else:
        derived = DeliveryLifecycleStatus.PENDING_CONFIRMATION

    return DeliveryProgress(
        contracted_quantity=state.contracted_quantity,
        quantity_unit=unit,
        cumulative_delivered=cum_delivered,
        cumulative_accepted=cum_accepted,
        cumulative_rejected=cum_rejected,
        outstanding_quantity=outstanding,
        delivered_fraction=fraction,
        delivered_percent=percent,
        tolerance_evaluation=tol_eval,
        derived_status=derived,
    )
