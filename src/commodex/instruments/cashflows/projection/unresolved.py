"""Projections that cannot produce a number yet: symbolic formulas and missing-data handling.

* ``SYMBOLIC`` specs always emit an unevaluated :class:`~..amounts.FormulaAmount`
  that keeps the known contractual terms and lists the inputs still needed.
* :func:`handle_missing_inputs` applies the assumptions' missing-data policy
  when any method lacks an input: raise, skip the cashflow, emit a symbolic
  formula, or (by default) emit an unresolved amount.
* :func:`missing_inputs_report` reads a finished projection and ranks the
  missing inputs by how many cashflows each one is blocking, which shows what
  data to source first.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from ..amounts import AnyCashFlowAmount, FormulaAmount, UnresolvedAmount
from ..enums import CalculationStatus, CashFlowStatus
from ..identifiers import CashFlowId
from ..status import CashFlowState
from .enums import ProjectionMissingDataPolicy
from .models import ProjectedCashFlowItem, ProjectionResult
from .support import SpecContext

__all__ = [
    "MissingInput",
    "handle_missing_inputs",
    "missing_inputs_report",
    "project_symbolic",
]


def project_symbolic(ctx: SpecContext) -> ProjectedCashFlowItem:
    """An unevaluated formula preserving known terms; never a determined obligation."""
    spec = ctx.spec
    cf = ctx.cashflow(
        amount=FormulaAmount(
            currency=ctx.target_currency,
            formula=spec.formula_expression or f"symbolic:{spec.cashflow_id}",
            known_inputs=spec.known_terms,
            outstanding_inputs=spec.required_input_keys,
        ),
        status=CashFlowStatus.UNRESOLVED,
        state=CashFlowState(calculation_status=CalculationStatus.UNRESOLVED),
        metadata=ctx.metadata(is_determined=False, used_keys=()),
    )
    return ProjectedCashFlowItem(method=spec.method, cashflow=cf, is_determined_obligation=False,
                                 missing_input_keys=spec.required_input_keys)


def handle_missing_inputs(ctx: SpecContext, missing_inputs: tuple[str, ...]) -> ProjectedCashFlowItem | None:
    """Apply the missing-data policy for a spec lacking ``missing_inputs``. Returns None for SKIP."""
    spec = ctx.spec
    policy = ctx.assumptions.missing_data_policy
    if policy is ProjectionMissingDataPolicy.ERROR:
        raise ValueError(
            f"Missing required projection inputs for cashflow {spec.cashflow_id}: {', '.join(missing_inputs)}"
        )
    if policy is ProjectionMissingDataPolicy.SKIP:
        return None
    amount: AnyCashFlowAmount
    if policy is ProjectionMissingDataPolicy.EMIT_SYMBOLIC:
        amount = FormulaAmount(
            currency=ctx.target_currency,
            formula=spec.formula_expression or f"symbolic:{spec.cashflow_id}",
            known_inputs=spec.known_terms,
            outstanding_inputs=missing_inputs,
        )
    else:
        amount = UnresolvedAmount(
            currency=ctx.target_currency,
            formula=spec.formula_expression,
            known_inputs=spec.known_terms,
            outstanding_inputs=missing_inputs,
            unresolved_reason=f"Missing future projection assumptions: {', '.join(missing_inputs)}",
        )
    cf = ctx.cashflow(
        amount=amount,
        status=CashFlowStatus.UNRESOLVED,
        state=CashFlowState(calculation_status=CalculationStatus.UNRESOLVED),
        metadata=ctx.metadata(is_determined=False, used_keys=()),
    )
    return ProjectedCashFlowItem(method=spec.method, cashflow=cf, is_determined_obligation=False,
                                 missing_input_keys=missing_inputs)


@dataclass(frozen=True, slots=True)
class MissingInput:
    """One assumption key and the cashflows waiting on it."""

    key: str
    cashflow_ids: tuple[CashFlowId, ...]

    @property
    def blocking_count(self) -> int:
        return len(self.cashflow_ids)


def missing_inputs_report(results: ProjectionResult | Iterable[ProjectedCashFlowItem]) -> Mapping[str, MissingInput]:
    """Missing assumption keys, most-blocking first (ties by key).

    Accepts a result or its items. Skipped cashflows are not included, because
    a skipped spec leaves no item to report on.
    """
    items = results.items if isinstance(results, ProjectionResult) else tuple(results)
    acc: dict[str, list[CashFlowId]] = {}
    for item in items:
        for key in item.missing_input_keys:
            ids = acc.setdefault(key, [])
            if item.cashflow.cashflow_id not in ids:
                ids.append(item.cashflow.cashflow_id)
    ordered = sorted(acc.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    return MappingProxyType({k: MissingInput(k, tuple(v)) for k, v in ordered})
