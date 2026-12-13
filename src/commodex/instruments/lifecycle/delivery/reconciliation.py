"""Delivery quantity reconciliation: variance, shortfall, and excess evaluation via Core Conventions."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ....core.conventions.delivery import (
    DeliveryToleranceConvention,
    ToleranceEvaluation,
    evaluate_delivery_tolerance,
)
from .base import compute_delivery_progress
from .types import DeliveryLifecycleStatus, DeliveryObligationState

__all__ = (
    "DeliveryReconciliationResult",
    "reconcile_delivery",
)


@dataclass(frozen=True, slots=True)
class DeliveryReconciliationResult:
    """Comparison of contracted/scheduled quantity vs. cumulative delivered and accepted quantities."""

    obligation_id: str
    contracted_quantity: Decimal
    cumulative_delivered: Decimal
    cumulative_accepted: Decimal
    cumulative_rejected: Decimal
    variance: Decimal
    shortfall_beyond_tolerance: Decimal
    excess_beyond_tolerance: Decimal
    within_tolerance: bool
    recommended_status: DeliveryLifecycleStatus
    tolerance_evaluation: ToleranceEvaluation | None = None


def reconcile_delivery(
    state: DeliveryObligationState,
    *,
    tolerance: DeliveryToleranceConvention | None = None,
) -> DeliveryReconciliationResult:
    """Reconcile delivered/accepted quantity against contracted quantity and Core tolerance bounds."""
    progress = compute_delivery_progress(state)
    tol = tolerance or state.tolerance or DeliveryToleranceConvention.exact()
    effective_qty = (
        progress.cumulative_accepted
        if progress.cumulative_accepted > 0
        else (progress.cumulative_delivered - progress.cumulative_rejected)
    )
    tol_eval = evaluate_delivery_tolerance(
        tol,
        contracted_quantity=state.contracted_quantity,
        delivered_quantity=effective_qty,
    )
    if tol_eval.shortfall_beyond_tolerance > 0:
        status = DeliveryLifecycleStatus.SHORTFALL
    elif tol_eval.excess_beyond_tolerance > 0:
        status = DeliveryLifecycleStatus.EXCESS
    elif progress.cumulative_accepted >= tol_eval.min_permitted_quantity:
        status = DeliveryLifecycleStatus.ACCEPTED
    else:
        status = DeliveryLifecycleStatus.PENDING_CONFIRMATION

    return DeliveryReconciliationResult(
        obligation_id=state.obligation_id,
        contracted_quantity=state.contracted_quantity,
        cumulative_delivered=progress.cumulative_delivered,
        cumulative_accepted=progress.cumulative_accepted,
        cumulative_rejected=progress.cumulative_rejected,
        variance=tol_eval.variance,
        shortfall_beyond_tolerance=tol_eval.shortfall_beyond_tolerance,
        excess_beyond_tolerance=tol_eval.excess_beyond_tolerance,
        within_tolerance=tol_eval.within_tolerance,
        recommended_status=status,
        tolerance_evaluation=tol_eval,
    )
