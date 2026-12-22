"""Cashflows from contractual formulas: fixed, floating and contingent amounts.

Four cases, in order:

* a conditional formula whose condition is still open gives a
  :class:`~..amounts.ConditionalAmount` (the evaluated amount if known, else
  zero if the condition fails);
* a conditional formula whose condition failed gives a confirmed zero;
* a formula not yet evaluated gives a :class:`~..amounts.FormulaAmount`
  listing its outstanding inputs;
* an evaluated formula gives a confirmed amount, which keeps the expression
  for audit.

Outstanding inputs of open formulas become required observations.
"""

from __future__ import annotations

from collections.abc import Iterable

from ..amounts import AnyCashFlowAmount, ConditionalAmount, FormulaAmount, KnownAmount, ZeroAmount
from ..base import CashFlow
from ..direction import direction_for_party, resolve_signed_obligation
from ..enums import CashFlowStatus
from ..identifiers import CurrencyCode
from .enums import CashFlowGenerationSource
from .incremental import stable_cashflow_id
from .inputs import ContractualFormulaInput
from .sources import ZERO, GenerationScope, SourceOutput, leg_id, obligation_id

__all__ = ["generate_from_formulas"]

_SOURCE = CashFlowGenerationSource.CONTRACTUAL_FORMULA


def generate_from_formulas(formulas: Iterable[ContractualFormulaInput], scope: GenerationScope) -> SourceOutput:
    """One cashflow per contractual formula, in input order."""
    out = SourceOutput()
    for fm in formulas:
        cf_id = stable_cashflow_id(scope.instrument_id, _SOURCE, fm.formula_key, leg_id=fm.leg_id)
        curr = CurrencyCode(str(fm.currency))
        obl_id = obligation_id(fm.obligation_id)
        persp = scope.perspective(fm.payer)
        direction = direction_for_party(persp, payer=fm.payer, receiver=fm.receiver)
        common = dict(
            cashflow_id=cf_id,
            instrument_id=scope.instrument_id,
            cashflow_type=fm.cashflow_type,
            economic_purpose=fm.economic_purpose,
            currency=curr,
            payment_date=fm.payment_date,
            leg_id=leg_id(fm.leg_id),
            obligation_id=obl_id,
            metadata=scope.metadata(_SOURCE, {"formula_key": fm.formula_key}),
        )

        if fm.is_conditional and fm.condition_satisfied is None:
            out.observe(fm.outstanding_inputs, _SOURCE, cf_id, obl_id)
            if_true: AnyCashFlowAmount | None = None
            if fm.evaluated_amount is not None:
                mag = abs(scope.round_amount(fm.evaluated_amount, curr))
                if_true = ZeroAmount(currency=curr) if mag == ZERO else KnownAmount(value=mag, currency=curr)
            out.cashflows.append(CashFlow(
                **common,
                amount=ConditionalAmount(
                    currency=curr,
                    condition_expression=fm.condition_expression or fm.formula_expression,
                    formula=fm.formula_expression,
                    if_true_amount=if_true,
                    if_false_amount=ZeroAmount(currency=curr),
                    outstanding_inputs=fm.outstanding_inputs or ("contractual_condition",),
                ),
                direction=direction,
                payer=fm.payer,
                receiver=fm.receiver,
                status=CashFlowStatus.UNRESOLVED,
            ))
        elif fm.is_conditional and fm.condition_satisfied is False:
            out.cashflows.append(CashFlow(
                **common,
                amount=ZeroAmount(currency=curr, formula=fm.formula_expression),
                direction=direction,
                payer=fm.payer,
                receiver=fm.receiver,
                status=CashFlowStatus.CONFIRMED,
            ))
        elif fm.evaluated_amount is None:
            out.observe(fm.outstanding_inputs, _SOURCE, cf_id, obl_id)
            out.cashflows.append(CashFlow(
                **common,
                amount=FormulaAmount(currency=curr, formula=fm.formula_expression, outstanding_inputs=fm.outstanding_inputs),
                direction=direction,
                payer=fm.payer,
                receiver=fm.receiver,
                status=CashFlowStatus.UNRESOLVED,
            ))
        else:
            rounded = scope.round_amount(fm.evaluated_amount, curr)
            obl = resolve_signed_obligation(rounded, str(curr), nominal_payer=fm.payer, nominal_receiver=fm.receiver)
            amount: AnyCashFlowAmount = (
                ZeroAmount(currency=curr, formula=fm.formula_expression)
                if obl.magnitude == ZERO
                else KnownAmount(value=obl.magnitude, currency=curr, formula=fm.formula_expression)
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
