"""Cashflows from evaluated payoffs and from option exercise.

* **Payoff outcomes:** a payoff result becomes a monetary obligation through
  :func:`~..resolution.resolve_payoff_result_to_cashflow`, so the sign of the
  payoff decides who pays. Unresolved payoff requirements become required
  observations, and a non-monetary leg (e.g. a delivery) is kept as a
  :class:`~.result.NonMonetaryOutcome`.
* **Exercise outcomes:** an exercise the counterparty has not confirmed is a
  conditional cashflow. Once confirmed without a settlement amount it is
  unresolved, and with an amount it is confirmed. Exercise into a physical
  position records the position as non-monetary, with a cashflow only for any
  cash component.
"""

from __future__ import annotations

from collections.abc import Iterable

from ..amounts import AnyCashFlowAmount, ConditionalAmount, KnownAmount, UnresolvedAmount, ZeroAmount
from ..base import CashFlow
from ..direction import direction_for_party, resolve_signed_obligation
from ..enums import CashFlowStatus
from ..identifiers import CurrencyCode
from ..resolution import resolve_payoff_result_to_cashflow
from .enums import CashFlowGenerationSource, NonMonetaryOutcomeKind
from .incremental import stable_cashflow_id
from .inputs import ExerciseOutcomeInput, PayoffOutcomeInput
from .result import NonMonetaryOutcome, RequiredLifecycleEvent
from .sources import ZERO, GenerationScope, SourceOutput, leg_id, obligation_id

__all__ = ["generate_from_exercises", "generate_from_payoffs"]

_PAYOFF = CashFlowGenerationSource.PAYOFF_OUTCOME
_EXERCISE = CashFlowGenerationSource.EXERCISE_OUTCOME


def generate_from_payoffs(outcomes: Iterable[PayoffOutcomeInput], scope: GenerationScope) -> SourceOutput:
    """One cashflow per payoff outcome, signed by the payoff result."""
    out = SourceOutput()
    ctx = scope.context
    for po in outcomes:
        cf_id = stable_cashflow_id(scope.instrument_id, _PAYOFF, po.obligation_key, leg_id=po.leg_id)
        obl_id = obligation_id(po.obligation_id)
        out.cashflows.append(resolve_payoff_result_to_cashflow(
            po.payoff_result,
            cashflow_id=cf_id,
            instrument_id=scope.instrument_id,
            cashflow_type=po.cashflow_type,
            currency=po.currency,
            payment_date=po.payment_date,
            nominal_payer=po.nominal_payer,
            nominal_receiver=po.nominal_receiver,
            perspective_party=ctx.perspective_party,
            payoff_reference=po.payoff_reference,
            formula=po.formula,
            determination_date=po.determination_date,
            accrual_start=po.accrual_start,
            accrual_end=po.accrual_end,
            leg_id=po.leg_id,
            obligation_id=obl_id,
            economic_purpose=po.economic_purpose,
            scenario_id=po.scenario_id,
            metadata=scope.metadata(_PAYOFF),
        ))
        out.observe((*po.payoff_result.unresolved_requirements, *po.required_observations), _PAYOFF, cf_id, obl_id)
        if po.non_monetary_description is not None:
            out.non_monetary_outcomes.append(NonMonetaryOutcome(
                outcome_id=f"NM-{cf_id}",
                kind=po.non_monetary_kind or NonMonetaryOutcomeKind.OTHER,
                source=_PAYOFF,
                description=po.non_monetary_description,
                related_obligation_id=obl_id,
                related_cashflow_id=cf_id,
            ))
    return out


def generate_from_exercises(outcomes: Iterable[ExerciseOutcomeInput], scope: GenerationScope) -> SourceOutput:
    """Exercise settlements: conditional until confirmed, then unresolved or confirmed."""
    out = SourceOutput()
    for ex in outcomes:
        cf_id = stable_cashflow_id(scope.instrument_id, _EXERCISE, ex.exercise_key, leg_id=ex.leg_id)
        curr = CurrencyCode(str(ex.currency))
        obl_id = obligation_id(ex.obligation_id)
        persp = scope.perspective(ex.holder)
        meta = scope.metadata(_EXERCISE, {"exercise_key": ex.exercise_key})

        if ex.settlement_is_physical_or_position:
            out.non_monetary_outcomes.append(NonMonetaryOutcome(
                outcome_id=f"NM-EX-{ex.exercise_key}",
                kind=NonMonetaryOutcomeKind.POSITION_ESTABLISHMENT,
                source=_EXERCISE,
                description=ex.resulting_position_description or f"Exercise into non-monetary position ({ex.exercise_key})",
                related_obligation_id=obl_id,
                related_cashflow_id=cf_id if ex.cash_settlement_amount is not None else None,
            ))
            if ex.cash_settlement_amount is None:
                continue

        common = dict(
            cashflow_id=cf_id,
            instrument_id=scope.instrument_id,
            cashflow_type=ex.cashflow_type,
            currency=curr,
            payment_date=ex.payment_date,
            leg_id=leg_id(ex.leg_id),
            obligation_id=obl_id,
            metadata=meta,
        )
        if not ex.exercise_confirmed:
            out.required_lifecycle_events.append(RequiredLifecycleEvent(
                event_type="exercise_confirmation",
                source=_EXERCISE,
                related_cashflow_id=cf_id,
                related_obligation_id=obl_id,
                description=f"Awaiting exercise confirmation for {ex.exercise_key}",
            ))
            out.cashflows.append(CashFlow(
                **common,
                amount=ConditionalAmount(
                    currency=curr,
                    condition_expression=f"exercise_confirmed:{ex.exercise_key}",
                    if_false_amount=ZeroAmount(currency=curr),
                    outstanding_inputs=("exercise_confirmation",),
                ),
                direction=direction_for_party(persp, payer=ex.writer, receiver=ex.holder),
                payer=ex.writer,
                receiver=ex.holder,
                status=CashFlowStatus.UNRESOLVED,
            ))
        elif ex.cash_settlement_amount is None:
            missing = ex.missing_observations or ("exercise_settlement_price",)
            out.observe(missing, _EXERCISE, cf_id, obl_id)
            out.cashflows.append(CashFlow(
                **common,
                amount=UnresolvedAmount(
                    currency=curr,
                    outstanding_inputs=missing,
                    unresolved_reason="Confirmed exercise awaiting settlement determination",
                ),
                direction=direction_for_party(persp, payer=ex.writer, receiver=ex.holder),
                payer=ex.writer,
                receiver=ex.holder,
                status=CashFlowStatus.UNRESOLVED,
            ))
        else:
            rounded = scope.round_amount(ex.cash_settlement_amount, curr)
            obl = resolve_signed_obligation(rounded, str(curr), nominal_payer=ex.writer, nominal_receiver=ex.holder)
            amount: AnyCashFlowAmount = (
                ZeroAmount(currency=curr) if obl.magnitude == ZERO else KnownAmount(value=obl.magnitude, currency=curr)
            )
            out.cashflows.append(CashFlow(
                **common,
                amount=amount,
                direction=obl.direction_for(persp),
                payer=obl.payer,
                receiver=obl.receiver,
                status=CashFlowStatus.CONFIRMED,
            ))
    return out
