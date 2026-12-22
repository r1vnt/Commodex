"""Cashflows from contractual payment schedules (fixed legs, premiums, periodic fees).

A schedule entry with a date and an amount gives a scheduled cashflow whose
amount type follows the entry's certainty: known (status SCHEDULED, or
CONFIRMED when zero), projected (PROJECTED) or estimated (INDICATIVE).
The entry's assumptions are carried onto projected and estimated amounts;
an estimated entry must declare at least one. An entry
missing its date or amount gives an unresolved cashflow, an
:class:`~.result.UnresolvedScheduleEntry` and a required observation per
outstanding input.
"""

from __future__ import annotations

from collections.abc import Iterable

from ..amounts import AnyCashFlowAmount, EstimatedAmount, KnownAmount, ProjectedAmount, UnresolvedAmount, ZeroAmount
from ..base import CashFlow
from ..direction import direction_for_party, resolve_signed_obligation
from ..enums import AmountCertainty, CashFlowStatus
from ..identifiers import CurrencyCode
from .enums import CashFlowGenerationSource
from .incremental import stable_cashflow_id
from .inputs import ScheduledPaymentInput
from .result import UnresolvedScheduleEntry
from .sources import ZERO, GenerationScope, SourceOutput, leg_id, obligation_id

__all__ = ["generate_from_schedules"]

_SOURCE = CashFlowGenerationSource.PAYMENT_SCHEDULE


def generate_from_schedules(entries: Iterable[ScheduledPaymentInput], scope: GenerationScope) -> SourceOutput:
    """One cashflow per schedule entry, in input order."""
    out = SourceOutput()
    for sp in entries:
        cf_id = stable_cashflow_id(scope.instrument_id, _SOURCE, sp.schedule_key, leg_id=sp.leg_id)
        curr = CurrencyCode(str(sp.currency))
        obl_id = obligation_id(sp.obligation_id)
        persp = scope.perspective(sp.payer)
        common = dict(
            cashflow_id=cf_id,
            instrument_id=scope.instrument_id,
            cashflow_type=sp.cashflow_type,
            economic_purpose=sp.economic_purpose,
            currency=curr,
            payment_date=sp.payment_date,
            accrual_start=sp.accrual_start,
            accrual_end=sp.accrual_end,
            leg_id=leg_id(sp.leg_id),
            obligation_id=obl_id,
            metadata=scope.metadata(_SOURCE, {"schedule_key": sp.schedule_key}),
        )

        if sp.payment_date is None or sp.amount is None:
            reason = sp.unresolved_date_reason or (
                "Unresolved payment date" if sp.payment_date is None else "Unresolved scheduled payment amount"
            )
            out.unresolved_schedules.append(UnresolvedScheduleEntry(
                schedule_key=sp.schedule_key,
                reason=reason,
                related_cashflow_id=cf_id,
                missing_inputs=sp.outstanding_inputs,
            ))
            out.observe(sp.outstanding_inputs, _SOURCE, cf_id, obl_id)
            out.cashflows.append(CashFlow(
                **common,
                amount=UnresolvedAmount(
                    currency=curr,
                    outstanding_inputs=sp.outstanding_inputs or ("scheduled_payment_input",),
                    unresolved_reason=reason,
                ),
                direction=direction_for_party(persp, payer=sp.payer, receiver=sp.receiver),
                payer=sp.payer,
                receiver=sp.receiver,
                status=CashFlowStatus.UNRESOLVED,
            ))
            continue

        rounded = scope.round_amount(sp.amount, curr)
        obl = resolve_signed_obligation(rounded, str(curr), nominal_payer=sp.payer, nominal_receiver=sp.receiver)
        amount: AnyCashFlowAmount
        if sp.certainty is AmountCertainty.PROJECTED:
            amount = ProjectedAmount(value=obl.magnitude, currency=curr, assumptions=sp.assumptions)
            status = CashFlowStatus.PROJECTED
        elif sp.certainty is AmountCertainty.ESTIMATED:
            amount = EstimatedAmount(value=obl.magnitude, currency=curr, assumptions=sp.assumptions)
            status = CashFlowStatus.INDICATIVE
        elif obl.magnitude == ZERO:
            amount, status = ZeroAmount(currency=curr), CashFlowStatus.CONFIRMED
        else:
            amount, status = KnownAmount(value=obl.magnitude, currency=curr), CashFlowStatus.SCHEDULED
        out.cashflows.append(CashFlow(
            **common,
            amount=amount,
            direction=obl.direction_for(persp),
            payer=obl.payer,
            receiver=obl.receiver,
            status=status,
        ))
    return out
