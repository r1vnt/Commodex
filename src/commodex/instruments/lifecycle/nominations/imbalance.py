"""Nomination and physical flow imbalance evaluation (Section 11.1).

Delegates deadband compliance and contractual imbalance treatment to Core
Conventions (:func:`evaluate_delivery_imbalance`), and strictly requires both
compared quantities to be explicitly recorded (never assuming nominated equals
delivered).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from ....core.calendar.types import UTCTimestamp
from ....core.conventions.delivery import (
    ImbalanceConvention,
    ImbalanceEvaluation,
    evaluate_delivery_imbalance,
)
from ...specifications.identifiers import InstrumentId, _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..types import TemporalPoint, _temporal_point
from .types import (
    NominationActionResult,
    NominationEventKind,
    NominationState,
    QuantityStage,
)

__all__ = (
    "ImbalanceBasis",
    "NominationImbalanceResult",
    "evaluate_nomination_imbalance",
    "record_imbalance_event",
)


class ImbalanceBasis(StrEnum):
    """Pair of quantity stages compared when evaluating an operational imbalance."""

    ALLOCATED_VS_SCHEDULED = "allocated_vs_scheduled"
    METERED_VS_SCHEDULED = "metered_vs_scheduled"
    ALLOCATED_VS_CONFIRMED = "allocated_vs_confirmed"
    ALLOCATED_VS_NOMINATED = "allocated_vs_nominated"
    METERED_VS_NOMINATED = "metered_vs_nominated"
    SETTLED_VS_CONTRACTED = "settled_vs_contracted"


_BASIS_STAGES: dict[ImbalanceBasis, tuple[QuantityStage, QuantityStage]] = {
    ImbalanceBasis.ALLOCATED_VS_SCHEDULED: (QuantityStage.SCHEDULED, QuantityStage.ALLOCATED),
    ImbalanceBasis.METERED_VS_SCHEDULED: (QuantityStage.SCHEDULED, QuantityStage.METERED),
    ImbalanceBasis.ALLOCATED_VS_CONFIRMED: (QuantityStage.CONFIRMED, QuantityStage.ALLOCATED),
    ImbalanceBasis.ALLOCATED_VS_NOMINATED: (QuantityStage.NOMINATED, QuantityStage.ALLOCATED),
    ImbalanceBasis.METERED_VS_NOMINATED: (QuantityStage.NOMINATED, QuantityStage.METERED),
    ImbalanceBasis.SETTLED_VS_CONTRACTED: (QuantityStage.CONTRACTED, QuantityStage.SETTLED),
}


@dataclass(frozen=True, slots=True, kw_only=True)
class NominationImbalanceResult:
    """Structured imbalance comparison between two explicit quantity stages."""

    instrument_id: InstrumentId
    basis: ImbalanceBasis
    reference_stage: QuantityStage
    actual_stage: QuantityStage
    reference_quantity: Decimal
    actual_quantity: Decimal
    imbalance_quantity: Decimal
    quantity_unit: str
    direction: str
    core_evaluation: ImbalanceEvaluation | None = None
    evaluated_at: TemporalPoint | None = None


def evaluate_nomination_imbalance(
    state: NominationState,
    *,
    basis: ImbalanceBasis | str = ImbalanceBasis.ALLOCATED_VS_SCHEDULED,
    convention: ImbalanceConvention | None = None,
    evaluated_at: date | datetime | UTCTimestamp | None = None,
) -> NominationImbalanceResult:
    """Evaluate imbalance between two explicitly recorded quantity stages.

    Raises ``ValueError`` if either required quantity stage has not been
    explicitly recorded (never assumes physical flow matched nominations).
    """
    if not isinstance(state, NominationState):
        raise TypeError("state must be a NominationState")

    resolved_basis = ImbalanceBasis(basis)
    ref_stage, actual_stage = _BASIS_STAGES[resolved_basis]
    assert state.quantities is not None
    ref_qty = state.quantities.get_stage(ref_stage)
    actual_qty = state.quantities.get_stage(actual_stage)

    if ref_qty is None:
        raise ValueError(
            f"Cannot evaluate {resolved_basis.value!r}: reference stage {ref_stage.value!r} is not recorded"
        )
    if actual_qty is None:
        raise ValueError(
            f"Cannot evaluate {resolved_basis.value!r}: actual stage {actual_stage.value!r} has not been externally supplied"
        )

    eff_conv = convention if convention is not None else state.imbalance_convention
    core_eval: ImbalanceEvaluation | None = None
    if eff_conv is not None:
        core_eval = evaluate_delivery_imbalance(
            eff_conv,
            scheduled_quantity=ref_qty,
            delivered_quantity=actual_qty,
        )
        diff = core_eval.imbalance_quantity
        direction = core_eval.direction
    else:
        diff = actual_qty - ref_qty
        if diff == 0:
            direction = "balanced"
        elif diff < 0:
            direction = "under_delivery"
        else:
            direction = "over_delivery"

    eval_at = _temporal_point(evaluated_at, "evaluated_at")
    return NominationImbalanceResult(
        instrument_id=state.instrument_id,
        basis=resolved_basis,
        reference_stage=ref_stage,
        actual_stage=actual_stage,
        reference_quantity=ref_qty,
        actual_quantity=actual_qty,
        imbalance_quantity=diff,
        quantity_unit=state.quantity_unit,
        direction=direction,
        core_evaluation=core_eval,
        evaluated_at=eval_at,
    )


def record_imbalance_event(
    state: NominationState,
    *,
    evaluated_at: date | datetime | UTCTimestamp,
    basis: ImbalanceBasis | str = ImbalanceBasis.ALLOCATED_VS_SCHEDULED,
    convention: ImbalanceConvention | None = None,
    source_id: str = "imbalance_evaluator",
    evidence_reference: str | None = None,
) -> tuple[NominationActionResult, NominationImbalanceResult]:
    """Evaluate imbalance and emit the corresponding ``IMBALANCE`` lifecycle event."""
    result = evaluate_nomination_imbalance(
        state,
        basis=basis,
        convention=convention,
        evaluated_at=evaluated_at,
    )
    at = _temporal_point(evaluated_at, "evaluated_at")
    assert at is not None
    src = _text(source_id, "source_id")

    obs = ObservedEvent(
        event_id=f"EVT:IMBALANCE:{state.instrument_id}:{result.basis.value}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.QUANTITY_RECONCILIATION,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=at,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "nomination_event_kind": NominationEventKind.IMBALANCE.value,
            "basis": result.basis.value,
            "reference_stage": result.reference_stage.value,
            "actual_stage": result.actual_stage.value,
            "reference_quantity": str(result.reference_quantity),
            "actual_quantity": str(result.actual_quantity),
            "imbalance_quantity": str(result.imbalance_quantity),
            "quantity_unit": result.quantity_unit,
            "direction": result.direction,
            "within_deadband": result.core_evaluation.within_deadband
            if result.core_evaluation is not None
            else None,
            "applicable_treatment": result.core_evaluation.applicable_treatment.value
            if result.core_evaluation is not None
            and result.core_evaluation.applicable_treatment is not None
            else None,
        },
    )
    return NominationActionResult(state=state, event=obs.to_lifecycle_event()), result
