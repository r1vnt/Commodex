"""Partly realised cashflows: some components are known, the rest are still open.

A monthly average-price swap halfway through its pricing period is the usual
case: the fixings already published give a realised amount, the remaining
days are unknown. ``PARTIAL`` specs emit a :class:`~..amounts.PartialAmount`
carrying the realised value and both component lists, never a determined
obligation.

:func:`partial_progress` summarises how far a partial cashflow has got, for
monitoring which positions are nearly fixed.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from ..amounts import PartialAmount
from ..base import CashFlow
from ..enums import CalculationStatus, CashFlowStatus
from ..identifiers import CashFlowId, CurrencyCode
from ..status import CashFlowState
from .models import ProjectedCashFlowItem
from .support import SpecContext

__all__ = ["PartialProgress", "partial_progress", "project_partial"]


def project_partial(ctx: SpecContext) -> ProjectedCashFlowItem:
    """A partial amount with the realised value and outstanding components."""
    spec = ctx.spec
    if spec.realised_known_amount is None:
        raise ValueError(f"PARTIAL spec {spec.cashflow_id} requires realised_known_amount")
    outstanding = spec.required_input_keys or ("remaining_unresolved_components",)
    cf = ctx.cashflow(
        amount=PartialAmount(
            known_value=spec.realised_known_amount,
            currency=ctx.target_currency,
            formula=spec.formula_expression,
            known_inputs=spec.known_terms,
            outstanding_inputs=outstanding,
            resolved_component_ids=spec.resolved_component_ids,
            unresolved_component_ids=spec.unresolved_component_ids,
        ),
        status=CashFlowStatus.UNRESOLVED,
        state=CashFlowState(calculation_status=CalculationStatus.PARTIAL),
        metadata=ctx.metadata(is_determined=False, used_keys=()),
    )
    return ProjectedCashFlowItem(method=spec.method, cashflow=cf, is_determined_obligation=False,
                                 missing_input_keys=outstanding)


@dataclass(frozen=True, slots=True)
class PartialProgress:
    """How much of a partial cashflow is known."""

    cashflow_id: CashFlowId
    currency: CurrencyCode
    realised_value: Decimal
    resolved_components: int
    unresolved_components: int

    @property
    def total_components(self) -> int:
        return self.resolved_components + self.unresolved_components

    @property
    def completion_ratio(self) -> Decimal | None:
        """Share of components resolved, or None when the cashflow lists no components."""
        if not self.total_components:
            return None
        return Decimal(self.resolved_components) / Decimal(self.total_components)


def partial_progress(cashflows: Iterable[CashFlow]) -> tuple[PartialProgress, ...]:
    """Progress of every cashflow with a partial amount; other cashflows are ignored."""
    out = []
    for cf in cashflows:
        if not isinstance(cf, CashFlow):
            raise TypeError(f"Expected CashFlow, got {type(cf).__name__}")
        amt = cf.amount
        if isinstance(amt, PartialAmount):
            out.append(PartialProgress(
                cf.cashflow_id, cf.currency, amt.known_value,
                len(amt.resolved_component_ids), len(amt.unresolved_component_ids),
            ))
    return tuple(out)
