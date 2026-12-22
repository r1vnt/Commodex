"""Cashflows triggered by lifecycle events, and obligations those events cancel.

An event that has not happened yet gives a conditional cashflow (the amount
it would pay, or zero), plus a required lifecycle event. An event that has
happened gives a confirmed cashflow when it carries an amount, or an unresolved
one when it does not. An occurred event with ``cancels_obligation_id`` adds the
obligation to the cancelled set, which reconciliation then applies to prior
cashflows. It produces a cashflow only if it also carries an amount (e.g. a
termination fee).
"""

from __future__ import annotations

from collections.abc import Iterable

from ..amounts import AnyCashFlowAmount, ConditionalAmount, KnownAmount, UnresolvedAmount, ZeroAmount
from ..base import CashFlow
from ..direction import direction_for_party, resolve_signed_obligation
from ..enums import CalculationStatus, CashFlowStatus, ObligationStatus
from ..identifiers import CurrencyCode
from ..status import CashFlowState
from .enums import CashFlowGenerationSource, DiagnosticSeverity
from .incremental import stable_cashflow_id
from .inputs import LifecycleEventInput
from .result import GenerationDiagnostic, RequiredLifecycleEvent
from .sources import ZERO, GenerationScope, SourceOutput, leg_id, obligation_id

__all__ = ["generate_from_lifecycle_events"]

_SOURCE = CashFlowGenerationSource.LIFECYCLE_EVENT


def generate_from_lifecycle_events(events: Iterable[LifecycleEventInput], scope: GenerationScope) -> SourceOutput:
    """Event-driven cashflows and cancellations, in input order."""
    out = SourceOutput()
    for le in events:
        if le.event_occurred and le.cancels_obligation_id is not None:
            cancel_oid = obligation_id(le.cancels_obligation_id)
            out.cancelled_obligation_ids.add(cancel_oid)
            out.diagnostics.append(GenerationDiagnostic(
                code="OBLIGATION_CANCELLED_BY_EVENT",
                severity=DiagnosticSeverity.INFO,
                message=f"Lifecycle event {le.event_id} ({le.event_type}) cancelled obligation {cancel_oid}",
                source=_SOURCE,
            ))
            if le.amount is None:
                continue

        cf_id = stable_cashflow_id(scope.instrument_id, _SOURCE, le.obligation_key, leg_id=le.leg_id)
        curr = CurrencyCode(str(le.currency))
        obl_id = obligation_id(le.obligation_id)
        persp = scope.perspective(le.payer)
        common = dict(
            cashflow_id=cf_id,
            instrument_id=scope.instrument_id,
            cashflow_type=le.cashflow_type,
            economic_purpose=le.economic_purpose,
            currency=curr,
            payment_date=le.payment_date,
            leg_id=leg_id(le.leg_id),
            obligation_id=obl_id,
            lifecycle_event_id=le.event_id,
            metadata=scope.metadata(_SOURCE, {"event_type": le.event_type}),
        )

        if not le.event_occurred:
            out.required_lifecycle_events.append(RequiredLifecycleEvent(
                event_type=le.event_type,
                source=_SOURCE,
                related_cashflow_id=cf_id,
                related_obligation_id=obl_id,
                description=le.description,
            ))
            if_true: AnyCashFlowAmount | None = None
            if le.amount is not None:
                mag = abs(scope.round_amount(le.amount, curr))
                if_true = ZeroAmount(currency=curr) if mag == ZERO else KnownAmount(value=mag, currency=curr)
            out.cashflows.append(CashFlow(
                **common,
                amount=ConditionalAmount(
                    currency=curr,
                    condition_expression=f"lifecycle_event_occurred:{le.event_type}",
                    if_true_amount=if_true,
                    if_false_amount=ZeroAmount(currency=curr),
                    outstanding_inputs=(f"lifecycle_event:{le.event_type}",),
                ),
                direction=direction_for_party(persp, payer=le.payer, receiver=le.receiver),
                payer=le.payer,
                receiver=le.receiver,
                status=CashFlowStatus.UNRESOLVED,
                state=CashFlowState(
                    calculation_status=CalculationStatus.UNRESOLVED,
                    obligation_status=ObligationStatus.CONDITIONAL,
                ),
            ))
        elif le.amount is None:
            out.cashflows.append(CashFlow(
                **common,
                amount=UnresolvedAmount(
                    currency=curr,
                    outstanding_inputs=(f"event_amount:{le.event_type}",),
                    unresolved_reason=f"Lifecycle event {le.event_type} occurred without determined monetary amount",
                ),
                direction=direction_for_party(persp, payer=le.payer, receiver=le.receiver),
                payer=le.payer,
                receiver=le.receiver,
                status=CashFlowStatus.UNRESOLVED,
            ))
        else:
            rounded = scope.round_amount(le.amount, curr)
            obl = resolve_signed_obligation(rounded, str(curr), nominal_payer=le.payer, nominal_receiver=le.receiver)
            amount: AnyCashFlowAmount = (
                ZeroAmount(currency=curr) if obl.magnitude == ZERO else KnownAmount(value=obl.magnitude, currency=curr)
            )
            out.cashflows.append(CashFlow(
                **common,
                amount=amount,
                direction=obl.direction_for(persp),
                determination_date=le.event_date,
                payer=obl.payer,
                receiver=obl.receiver,
                status=CashFlowStatus.CONFIRMED,
            ))
    return out
