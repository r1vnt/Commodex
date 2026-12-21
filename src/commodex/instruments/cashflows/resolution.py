"""Payoff-to-cashflow resolution bridge translating ``payoffs/`` evaluation results into immutable ``CashFlow`` records."""

from __future__ import annotations

from . import exceptions as errors

from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ..payoffs.context import PayoffContext
from ..payoffs.enums import EvaluationMode, EvaluationStatus
from ..payoffs.types import PayoffParameters, PayoffResult
from .amounts import (
    AmountPrecisionPolicy,
    AmountProvenance,
    CashFlowAmount,
    ConditionalAmount,
    FormulaAmount,
    KnownAmount,
    PartialAmount,
    ScenarioAmount,
    UnresolvedAmount,
    ZeroAmount,
)
from .base import CashFlow
from .direction import resolve_signed_obligation
from .enums import (
    CalculationStatus,
    CashFlowDirection,
    CashFlowStatus,
    CashFlowType,
    CustomCashFlowType,
    EconomicPurpose,
    ObligationStatus,
)
from .identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from .metadata import CashFlowMetadata
from .money import _exact_decimal
from .references import PartyReference, PayoffReference
from .status import CashFlowState

__all__ = (
    "build_payoff_context_from_inputs",
    "resolve_payoff_result_to_cashflow",
    "DependencyKind",
    "ResolutionStepRecord",
    "DependencyResolutionResult",
    "topological_resolution_order",
    "resolve_cashflow_dependencies",
)


def build_payoff_context_from_inputs(
    *,
    observations: Mapping[str, Any] | None = None,
    parameters: Mapping[str, Any] | None = None,
    evaluation_mode: EvaluationMode = EvaluationMode.REALISED,
    effective_at: datetime | None = None,
    knowledge_time: datetime | None = None,
) -> PayoffContext:
    """Construct a ``PayoffContext`` from explicit observation and parameter dictionaries."""
    now = effective_at or datetime.now(timezone.utc)
    kt = knowledge_time or now
    params: dict[str, Any] = dict(parameters or {})
    if observations:
        for k, v in observations.items():
            params[str(k)] = v
    return PayoffContext(
        evaluation_mode=evaluation_mode,
        effective_at=now,
        knowledge_time=kt,
        contractual_parameters=PayoffParameters(values=params) if params else None,
    )


def resolve_payoff_result_to_cashflow(
    result: PayoffResult,
    *,
    cashflow_id: CashFlowId | str,
    instrument_id: InstrumentId | str,
    cashflow_type: CashFlowType | CustomCashFlowType,
    currency: CurrencyCode | str,
    payment_date: date | None,
    nominal_payer: PartyReference,
    nominal_receiver: PartyReference,
    perspective_party: PartyReference | str | None = None,
    payoff_reference: PayoffReference | None = None,
    formula: str | None = None,
    determination_date: date | None = None,
    accrual_start: date | None = None,
    accrual_end: date | None = None,
    leg_id: LegId | str | None = None,
    obligation_id: ObligationId | str | None = None,
    economic_purpose: EconomicPurpose | None = None,
    precision_policy: AmountPrecisionPolicy | None = None,
    provenance: AmountProvenance | None = None,
    metadata: CashFlowMetadata | None = None,
    known_inputs: Mapping[str, Any] | None = None,
    scenario_id: str | None = None,
) -> CashFlow:
    """Convert an evaluated :class:`PayoffResult` into an immutable :class:`CashFlow`.

    - Preserves ``UnresolvedAmount``, ``FormulaAmount``, ``PartialAmount``, ``ScenarioAmount``,
      ``ZeroAmount``, and ``KnownAmount`` semantics cleanly.
    - Explicitly reverses ``payer`` and ``receiver`` when a negative commodity price or payoff
      value reverses the commercial flow direction.
    """
    if not isinstance(result, PayoffResult):
        raise TypeError(f"Expected PayoffResult, got {type(result).__name__}")
    ccy = CurrencyCode(str(currency))
    if result.currency is not None and result.currency.upper() != str(ccy):
        raise errors.CurrencyMismatchError(f"PayoffResult.currency ({result.currency}) does not match target currency ({ccy})")

    ref = payoff_reference or PayoffReference(
        payoff_id=str(result.payoff_id),
        payoff_type="payoff_result",
        currency=str(ccy),
    )
    persp = perspective_party if perspective_party is not None else nominal_payer
    persp_id = persp.party_id if isinstance(persp, PartyReference) else str(persp)
    nominal_direction = CashFlowDirection.PAY if persp_id == nominal_payer.party_id else CashFlowDirection.RECEIVE

    if result.mode is EvaluationMode.SYMBOLIC:
        cf_amount: CashFlowAmount = FormulaAmount(
            currency=ccy,
            formula=formula or f"payoff:{result.payoff_id}",
            payoff_reference=ref,
            known_inputs=known_inputs or {},
            outstanding_inputs=result.unresolved_requirements,
            precision_policy=precision_policy,
            provenance=provenance,
        )
        return CashFlow(
            cashflow_id=CashFlowId(str(cashflow_id)),
            instrument_id=InstrumentId(str(instrument_id)),
            cashflow_type=cashflow_type,
            amount=cf_amount,
            currency=ccy,
            direction=nominal_direction,
            payment_date=payment_date,
            determination_date=determination_date,
            accrual_start=accrual_start,
            accrual_end=accrual_end,
            payer=nominal_payer,
            receiver=nominal_receiver,
            leg_id=LegId(str(leg_id)) if leg_id is not None else None,
            obligation_id=ObligationId(str(obligation_id)) if obligation_id is not None else None,
            payoff_reference=ref,
            economic_purpose=economic_purpose,
            status=CashFlowStatus.UNRESOLVED,
            state=CashFlowState(calculation_status=CalculationStatus.UNRESOLVED),
            metadata=metadata or CashFlowMetadata(),
        )

    if result.status is EvaluationStatus.PARTIAL:
        known_part = abs(_exact_decimal(result.value, "partial_value")) if result.value is not None else Decimal("0")
        outstanding = result.unresolved_requirements or ("remaining_payoff_components",)
        cf_amount = PartialAmount(
            known_value=known_part,
            currency=ccy,
            formula=formula,
            payoff_reference=ref,
            known_inputs=known_inputs or {},
            outstanding_inputs=outstanding,
            precision_policy=precision_policy,
            provenance=provenance,
        )
        return CashFlow(
            cashflow_id=CashFlowId(str(cashflow_id)),
            instrument_id=InstrumentId(str(instrument_id)),
            cashflow_type=cashflow_type,
            amount=cf_amount,
            currency=ccy,
            direction=nominal_direction,
            payment_date=payment_date,
            determination_date=determination_date,
            accrual_start=accrual_start,
            accrual_end=accrual_end,
            payer=nominal_payer,
            receiver=nominal_receiver,
            leg_id=LegId(str(leg_id)) if leg_id is not None else None,
            obligation_id=ObligationId(str(obligation_id)) if obligation_id is not None else None,
            payoff_reference=ref,
            economic_purpose=economic_purpose,
            status=CashFlowStatus.UNRESOLVED,
            state=CashFlowState(calculation_status=CalculationStatus.PARTIAL),
            metadata=metadata or CashFlowMetadata(),
        )

    if result.status is not EvaluationStatus.COMPLETE or result.value is None:
        outstanding = result.unresolved_requirements
        reason = (
            f"unresolved_inputs:{','.join(outstanding)}"
            if outstanding
            else f"payoff_status:{result.status.value}"
        )
        cf_amount = UnresolvedAmount(
            currency=ccy,
            formula=formula,
            payoff_reference=ref,
            known_inputs=known_inputs or {},
            outstanding_inputs=outstanding,
            unresolved_reason=reason,
            precision_policy=precision_policy,
            provenance=provenance,
        )
        return CashFlow(
            cashflow_id=CashFlowId(str(cashflow_id)),
            instrument_id=InstrumentId(str(instrument_id)),
            cashflow_type=cashflow_type,
            amount=cf_amount,
            currency=ccy,
            direction=nominal_direction,
            payment_date=payment_date,
            determination_date=determination_date,
            accrual_start=accrual_start,
            accrual_end=accrual_end,
            payer=nominal_payer,
            receiver=nominal_receiver,
            leg_id=LegId(str(leg_id)) if leg_id is not None else None,
            obligation_id=ObligationId(str(obligation_id)) if obligation_id is not None else None,
            payoff_reference=ref,
            economic_purpose=economic_purpose,
            status=CashFlowStatus.UNRESOLVED,
            state=CashFlowState(calculation_status=CalculationStatus.UNRESOLVED),
            metadata=metadata or CashFlowMetadata(),
        )

    # Complete evaluation: apply precision rounding (if any) and resolve sign/direction explicitly
    raw_signed = result.value
    if precision_policy is not None:
        sign = Decimal("-1") if raw_signed < Decimal("0") else Decimal("1")
        raw_signed = sign * precision_policy.apply(abs(raw_signed))

    obl = resolve_signed_obligation(
        raw_signed,
        str(ccy),
        nominal_payer=nominal_payer,
        nominal_receiver=nominal_receiver,
    )
    direction = obl.direction_for(persp)

    if result.mode is EvaluationMode.SCENARIO or scenario_id is not None:
        cf_amount = ScenarioAmount(
            scenario_id=scenario_id or "scenario",
            value=obl.magnitude,
            currency=ccy,
            formula=formula,
            payoff_reference=ref,
            known_inputs=known_inputs or {},
            precision_policy=precision_policy,
            provenance=provenance,
        )
        cf_status = CashFlowStatus.PROJECTED
        cf_state = CashFlowState(calculation_status=CalculationStatus.PROJECTED)
    elif obl.magnitude == Decimal("0"):
        cf_amount = ZeroAmount(
            currency=ccy,
            reason="payoff_evaluated_to_zero",
            formula=formula,
            payoff_reference=ref,
            known_inputs=known_inputs or {},
            precision_policy=precision_policy,
            provenance=provenance,
        )
        cf_status = CashFlowStatus.CONFIRMED
        cf_state = CashFlowState(
            calculation_status=CalculationStatus.DETERMINED,
            obligation_status=ObligationStatus.EXTINGUISHED,
        )
    else:
        cf_amount = KnownAmount(
            value=obl.magnitude,
            currency=ccy,
            formula=formula,
            payoff_reference=ref,
            known_inputs=known_inputs or {},
            precision_policy=precision_policy,
            provenance=provenance,
        )
        cf_status = CashFlowStatus.CONFIRMED
        cf_state = CashFlowState(calculation_status=CalculationStatus.DETERMINED)

    return CashFlow(
        cashflow_id=CashFlowId(str(cashflow_id)),
        instrument_id=InstrumentId(str(instrument_id)),
        cashflow_type=cashflow_type,
        amount=cf_amount,
        currency=ccy,
        direction=direction,
        payment_date=payment_date,
        determination_date=determination_date,
        accrual_start=accrual_start,
        accrual_end=accrual_end,
        payer=obl.payer,
        receiver=obl.receiver,
        leg_id=LegId(str(leg_id)) if leg_id is not None else None,
        obligation_id=ObligationId(str(obligation_id)) if obligation_id is not None else None,
        payoff_reference=ref,
        economic_purpose=economic_purpose,
        status=cf_status,
        state=cf_state,
        metadata=metadata or CashFlowMetadata(),
    )


class DependencyKind(StrEnum):
    """Type of unresolved dependency governing a cashflow."""

    AMOUNT = "amount"
    PAYMENT_DATE = "payment_date"
    CONDITION = "condition"
    OBSERVATION = "observation"
    LIFECYCLE_EVENT = "lifecycle_event"


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolutionStepRecord:
    """Audit record of resolving dates, conditions, and amounts for one cashflow in dependency order."""

    cashflow_id: CashFlowId
    resolved_date: bool = False
    resolved_condition: bool = False
    resolved_amount: bool = False
    remaining_inputs: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class DependencyResolutionResult:
    """Complete result of topological dependency-based cashflow resolution."""

    cashflows: Mapping[CashFlowId, CashFlow]
    execution_order: tuple[CashFlowId, ...]
    unresolved_ids: tuple[CashFlowId, ...]
    steps: tuple[ResolutionStepRecord, ...]

    @property
    def ordered_cashflows(self) -> tuple[CashFlow, ...]:
        return tuple(self.cashflows[cid] for cid in self.execution_order)


def topological_resolution_order(
    cashflow_ids: Sequence[CashFlowId],
    dependencies: Mapping[CashFlowId, Sequence[CashFlowId]],
) -> tuple[CashFlowId, ...]:
    """Compute a deterministic topological order so dependencies resolve before dependents; rejects cycles."""
    id_set = set(cashflow_ids)
    in_degree: dict[CashFlowId, int] = {cid: 0 for cid in cashflow_ids}
    dependents: dict[CashFlowId, list[CashFlowId]] = {cid: [] for cid in cashflow_ids}

    for node, deps in dependencies.items():
        if node not in id_set:
            continue
        for dep in deps:
            if dep not in id_set:
                continue
            if dep == node:
                raise errors.CircularCashFlowDependencyError(f"Circular cashflow dependency detected: {node} depends on itself")
            dependents[dep].append(node)
            in_degree[node] += 1

    ready = deque(sorted((cid for cid, deg in in_degree.items() if deg == 0), key=str))
    order: list[CashFlowId] = []
    while ready:
        curr = ready.popleft()
        order.append(curr)
        for nxt in sorted(dependents[curr], key=str):
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                ready.append(nxt)

    if len(order) != len(cashflow_ids):
        unresolved_cycle = sorted(str(cid) for cid in id_set - set(order))
        raise errors.CircularCashFlowDependencyError(f"Circular cashflow dependency detected among: {', '.join(unresolved_cycle)}")
    return tuple(order)


def resolve_cashflow_dependencies(
    cashflows: Sequence[CashFlow],
    *,
    dependencies: Mapping[CashFlowId | str, Sequence[CashFlowId | str]] | None = None,
    date_resolvers: Mapping[CashFlowId | str, Callable[[CashFlow, Mapping[CashFlowId, CashFlow]], date | None]] | None = None,
    condition_evaluators: Mapping[CashFlowId | str, Callable[[CashFlow, Mapping[CashFlowId, CashFlow]], bool | None]] | None = None,
    amount_resolvers: Mapping[CashFlowId | str, Callable[[CashFlow, Mapping[CashFlowId, CashFlow]], CashFlowAmount | Decimal | None]] | None = None,
) -> DependencyResolutionResult:
    """Resolve cashflow payment dates, contractual conditions, and amounts in topological dependency order."""
    by_id: dict[CashFlowId, CashFlow] = {cf.cashflow_id: cf for cf in cashflows}
    norm_deps: dict[CashFlowId, tuple[CashFlowId, ...]] = {}
    if dependencies:
        for k, v in dependencies.items():
            ck = k if isinstance(k, CashFlowId) else CashFlowId(str(k))
            norm_deps[ck] = tuple(d if isinstance(d, CashFlowId) else CashFlowId(str(d)) for d in v)

    order = topological_resolution_order(tuple(by_id.keys()), norm_deps)

    d_res = {
        (k if isinstance(k, CashFlowId) else CashFlowId(str(k))): fn
        for k, fn in (date_resolvers or {}).items()
    }
    c_res = {
        (k if isinstance(k, CashFlowId) else CashFlowId(str(k))): fn
        for k, fn in (condition_evaluators or {}).items()
    }
    a_res = {
        (k if isinstance(k, CashFlowId) else CashFlowId(str(k))): fn
        for k, fn in (amount_resolvers or {}).items()
    }

    resolved_map: dict[CashFlowId, CashFlow] = dict(by_id)
    steps: list[ResolutionStepRecord] = []

    for cid in order:
        cf = resolved_map[cid]
        did_date = False
        did_cond = False
        did_amt = False

        # 1. Resolve payment date dependency
        if cf.payment_date is None and cid in d_res:
            new_date = d_res[cid](cf, resolved_map)
            if new_date is not None:
                cf = replace(cf, payment_date=new_date)
                did_date = True

        # 2. Resolve contractual condition dependency on ConditionalAmount
        if isinstance(cf.amount, ConditionalAmount) and cid in c_res:
            verdict = c_res[cid](cf, resolved_map)
            if verdict is True and cf.amount.if_true_amount is not None:
                new_amt = cf.amount.if_true_amount
                new_status = CashFlowStatus.CONFIRMED if new_amt.is_definitive else cf.status
                cf = replace(
                    cf,
                    amount=new_amt,
                    status=new_status,
                    state=CashFlowState(
                        calculation_status=(
                            CalculationStatus.DETERMINED if new_amt.is_definitive else CalculationStatus.UNRESOLVED
                        ),
                        obligation_status=ObligationStatus.ACTIVE,
                    ),
                )
                did_cond = True
            elif verdict is False:
                new_amt = cf.amount.if_false_amount or ZeroAmount(currency=cf.currency, reason="condition_not_met")
                cf = replace(
                    cf,
                    amount=new_amt,
                    status=CashFlowStatus.CONFIRMED,
                    state=CashFlowState(
                        calculation_status=CalculationStatus.DETERMINED,
                        obligation_status=ObligationStatus.EXTINGUISHED,
                    ),
                )
                did_cond = True

        # 3. Resolve amount dependency
        if cid in a_res and not cf.amount.is_definitive:
            out_val = a_res[cid](cf, resolved_map)
            if out_val is not None:
                if isinstance(out_val, CashFlowAmount):
                    new_amt = out_val
                else:
                    dec = _exact_decimal(out_val, "resolved_amount")
                    new_amt = (
                        ZeroAmount(currency=cf.currency)
                        if dec == Decimal("0")
                        else KnownAmount(value=abs(dec), currency=cf.currency)
                    )
                cf = replace(
                    cf,
                    amount=new_amt,
                    status=CashFlowStatus.CONFIRMED if new_amt.is_definitive else cf.status,
                    state=CashFlowState(
                        calculation_status=(
                            CalculationStatus.DETERMINED if new_amt.is_definitive else CalculationStatus.UNRESOLVED
                        )
                    ),
                )
                did_amt = True

        resolved_map[cid] = cf
        steps.append(
            ResolutionStepRecord(
                cashflow_id=cid,
                resolved_date=did_date,
                resolved_condition=did_cond,
                resolved_amount=did_amt,
                remaining_inputs=cf.amount.outstanding_inputs,
            )
        )

    unresolved_ids = tuple(
        cid
        for cid in order
        if (not resolved_map[cid].amount.is_resolved) or (resolved_map[cid].payment_date is None)
    )
    return DependencyResolutionResult(
        cashflows=resolved_map,
        execution_order=order,
        unresolved_ids=unresolved_ids,
        steps=tuple(steps),
    )
