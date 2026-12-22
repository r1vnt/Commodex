"""External inputs still needed to determine and settle cashflows, without evaluating them.

Amounts already declare what they lack. ``outstanding_inputs`` on every
amount, the expression of a :class:`FormulaAmount` or :class:`ConditionalAmount`,
and the unresolved components of a :class:`PartialAmount` all say so. This
module turns those declarations, plus missing payment dates, parties and FX
pairs, into typed :class:`CashFlowRequirement` records. The same input needed
by several cashflows becomes one requirement listing every cashflow that waits
on it, so a caller can fetch each input once.

Nothing here reads market data or resolves anything. Feed the supplied values
to :func:`~.resolution.resolve_cashflow_dependencies` or the generation engine.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum

from .amounts import CashFlowAmount, ConditionalAmount, FormulaAmount, PartialAmount
from .base import CashFlow
from .identifiers import CashFlowId, CurrencyCode

__all__ = [
    "CashFlowRequirement",
    "RequirementKind",
    "collect_requirements",
    "get_cashflow_requirements",
    "is_ready",
    "missing_requirements",
]


class RequirementKind(StrEnum):
    """What a cashflow is waiting for. The input name prefix matches the kind."""

    INPUT = "input"
    """A named input from ``outstanding_inputs``, e.g. a fixing or a final quantity."""
    FORMULA = "formula"
    """A formula amount still awaiting evaluation."""
    CONDITION = "condition"
    """A contractual condition still awaiting evaluation."""
    COMPONENT = "component"
    """An unresolved component of a partially known amount."""
    AMOUNT = "amount"
    """An amount with no declared inputs, which needs an explicit determination."""
    PAYMENT_DATE = "payment_date"
    PARTY = "party"
    """Explicit payer and receiver, required to settle."""
    FX = "fx"
    """A conversion into the settlement currency."""


@dataclass(frozen=True, slots=True)
class CashFlowRequirement:
    """One external input and every cashflow waiting on it.

    ``input_name`` is the bind key. Named inputs are used verbatim, and other
    kinds are prefixed, e.g. ``"payment_date:CF-1"`` or ``"fx:EUR/USD"``.
    ``required`` is False only for inputs inside an untaken conditional branch.
    """

    kind: RequirementKind
    input_name: str
    cashflow_ids: tuple[CashFlowId, ...]
    required: bool = True
    detail: str | None = None

    @property
    def requirement_id(self) -> str:
        return f"{self.kind.value}:{self.input_name}"


def _amount_inputs(cf_id: CashFlowId, amount: CashFlowAmount, *, required: bool) -> list[CashFlowRequirement]:
    out = [CashFlowRequirement(RequirementKind.INPUT, name, (cf_id,), required) for name in amount.outstanding_inputs]
    if isinstance(amount, FormulaAmount) and amount.value is None and amount.formula:
        out.append(CashFlowRequirement(RequirementKind.FORMULA, f"formula:{cf_id}", (cf_id,), required, amount.formula))
    elif isinstance(amount, ConditionalAmount):
        out.append(CashFlowRequirement(
            RequirementKind.CONDITION, f"condition:{cf_id}", (cf_id,), required, amount.condition_expression,
        ))
        for branch in (amount.if_true_amount, amount.if_false_amount):
            if branch is not None:
                out += _amount_inputs(cf_id, branch, required=False)
    elif isinstance(amount, PartialAmount):
        out += [
            CashFlowRequirement(RequirementKind.COMPONENT, f"component:{cid}", (cf_id,), required)
            for cid in amount.unresolved_component_ids
        ]
    return out


def get_cashflow_requirements(
    cashflow: CashFlow,
    *,
    require_parties: bool = False,
    settlement_currency: CurrencyCode | str | None = None,
) -> tuple[CashFlowRequirement, ...]:
    """Inputs one cashflow still needs.

    Set ``require_parties`` when the cashflow must be settleable, because
    settlement needs both payer and receiver. Pass ``settlement_currency`` to
    require an FX conversion when the cashflow is denominated in another currency.
    """
    if not isinstance(cashflow, CashFlow):
        raise TypeError(f"Expected CashFlow, got {type(cashflow).__name__}")
    cf_id = cashflow.cashflow_id
    reqs = _amount_inputs(cf_id, cashflow.amount, required=True)
    if cashflow.amount.value is None and not reqs:
        reqs.append(CashFlowRequirement(
            RequirementKind.AMOUNT, f"amount:{cf_id}", (cf_id,), True, cashflow.amount.unresolved_reason,
        ))
    if cashflow.payment_date is None and cashflow.metadata.adjusted_payment_date is None:
        reqs.append(CashFlowRequirement(RequirementKind.PAYMENT_DATE, f"payment_date:{cf_id}", (cf_id,)))
    if require_parties:
        for role, party in (("payer", cashflow.payer), ("receiver", cashflow.receiver)):
            if party is None:
                reqs.append(CashFlowRequirement(RequirementKind.PARTY, f"{role}:{cf_id}", (cf_id,)))
    if settlement_currency is not None:
        target = CurrencyCode(str(settlement_currency))
        if cashflow.currency != target:
            reqs.append(CashFlowRequirement(RequirementKind.FX, f"fx:{cashflow.currency}/{target}", (cf_id,)))
    return tuple(reqs)


def collect_requirements(
    cashflows: Iterable[CashFlow],
    *,
    require_parties: bool = False,
    settlement_currency: CurrencyCode | str | None = None,
) -> tuple[CashFlowRequirement, ...]:
    """Merge requirements across cashflows: one record per ``(kind, input_name)``.

    A merged requirement is required if any cashflow requires it. Output is
    sorted by kind and input name for deterministic reporting.
    """
    merged: dict[tuple[RequirementKind, str], CashFlowRequirement] = {}
    for cf in cashflows:
        for req in get_cashflow_requirements(cf, require_parties=require_parties,
                                             settlement_currency=settlement_currency):
            key = (req.kind, req.input_name)
            prior = merged.get(key)
            if prior is None:
                merged[key] = req
                continue
            ids = prior.cashflow_ids + tuple(i for i in req.cashflow_ids if i not in prior.cashflow_ids)
            merged[key] = CashFlowRequirement(
                req.kind, req.input_name, ids, prior.required or req.required, prior.detail or req.detail,
            )
    return tuple(merged[k] for k in sorted(merged, key=lambda k: (k[0].value, k[1])))


def missing_requirements(
    cashflows: Iterable[CashFlow],
    supplied: Iterable[str] | Mapping[str, object],
    *,
    include_optional: bool = False,
    require_parties: bool = False,
    settlement_currency: CurrencyCode | str | None = None,
) -> tuple[CashFlowRequirement, ...]:
    """Requirements whose ``input_name`` is absent from ``supplied``.

    ``supplied`` may be the mapping of values about to be passed to a resolver.
    Optional branch inputs are skipped unless ``include_optional`` is set.
    """
    if isinstance(supplied, str):
        raise TypeError("supplied must be a collection of input names")
    names = set(supplied.keys() if isinstance(supplied, Mapping) else supplied)
    return tuple(
        req for req in collect_requirements(
            cashflows, require_parties=require_parties, settlement_currency=settlement_currency,
        )
        if req.input_name not in names and (req.required or include_optional)
    )


def is_ready(cashflow: CashFlow, *, require_parties: bool = False) -> bool:
    """True when the cashflow needs no further required input."""
    return not any(r.required for r in get_cashflow_requirements(cashflow, require_parties=require_parties))
