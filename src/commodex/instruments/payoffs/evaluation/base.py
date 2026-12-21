"""Shared adapter translating core ``PayoffResult`` and ``ExpressionNode`` results into Section 33 structured results."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Protocol

from ..enums import EvaluationMode, EvaluationStatus, PayoffOutcomeType
from ..expressions.base import ExpressionNode
from ..primitives.types import BooleanValue, DimensionalValue
from ..results.base import PayoffResult as StructuredPayoffResult
from ..results.diagnostics import DiagnosticSeverity, PayoffDiagnostic
from ..results.entitlement import EntitlementResultComponent
from ..results.monetary import MonetaryResultComponent
from ..results.physical import PhysicalResultComponent
from ..results.position import PositionResultComponent
from ..results.quantity import QuantityResultComponent
from ..results.scalar import ScalarResultComponent
from ..results.service import ServiceResultComponent
from ..results.types import PayoffComponentResult
from ..settlement.types import PositionDirection
from ..types import (
    PayoffDefinition,
    PayoffReference,
    PayoffRequirement,
    PayoffResult as CorePayoffResult,
    PayoffState,
)
from .types import EvaluationOptions, EvaluationOutcome

__all__ = (
    "PayoffEvaluatorProtocol",
    "build_payoff_reference",
    "payoff_fingerprint_of",
    "core_result_to_structured",
    "expression_value_to_structured",
)


class PayoffEvaluatorProtocol(Protocol):
    """Protocol implemented by the core evaluator and specialised backends."""

    def evaluate(
        self,
        payoff: Any,
        context: Any = None,
        *,
        options: EvaluationOptions | None = None,
    ) -> EvaluationOutcome: ...


def build_payoff_reference(payoff: Any) -> PayoffReference:
    """Build a :class:`PayoffReference` for any ``BasePayoff``, ``PayoffDefinition``, or ``ExpressionNode``."""
    if isinstance(payoff, PayoffDefinition):
        return payoff.to_reference()
    if isinstance(payoff, ExpressionNode):
        return PayoffReference(
            payoff_id=f"expr:{type(payoff).__name__}",
            payoff_type="expression",
            is_linear=False,
        )
    pid = str(getattr(payoff, "payoff_id", type(payoff).__name__))
    ccy = getattr(payoff, "currency", None) or getattr(payoff, "base_currency", None)
    return PayoffReference(
        payoff_id=pid,
        payoff_type=type(payoff).__name__,
        version=getattr(payoff, "version", None),
        is_linear=False,
        currency=ccy if isinstance(ccy, str) and len(ccy) == 3 else None,
    )


def payoff_fingerprint_of(payoff: Any) -> str:
    """Compute a deterministic fingerprint string for caching and tracing."""
    if hasattr(payoff, "fingerprint") and callable(payoff.fingerprint):
        return str(payoff.fingerprint())
    return f"{type(payoff).__qualname__}:{repr(payoff)}"


def _component_from_core(core: CorePayoffResult, idx: int = 0) -> PayoffComponentResult:
    cid = f"{core.payoff_id}:comp_{idx}"
    diags = tuple(
        PayoffDiagnostic(code="DIAG", message=d, severity=DiagnosticSeverity.INFO)
        for d in core.diagnostics
        if d
    )
    if core.outcome_type is PayoffOutcomeType.CASH and core.currency is not None and core.value is not None:
        return MonetaryResultComponent(
            component_id=cid,
            leg_id=str(core.payoff_id),
            amount=core.value,
            currency=core.currency,
            diagnostics=diags,
        )
    if core.outcome_type is PayoffOutcomeType.QUANTITY:
        qty = core.quantity if core.quantity is not None else (core.value or Decimal("0"))
        return PhysicalResultComponent(
            component_id=cid,
            leg_id=str(core.payoff_id),
            commodity_reference=str(core.payoff_id),
            quantity=abs(qty),
            unit=core.unit or "unit",
            diagnostics=diags,
        )
    if core.outcome_type is PayoffOutcomeType.ENTITLEMENT:
        qty = core.quantity if core.quantity is not None else (core.value or Decimal("0"))
        return EntitlementResultComponent(
            component_id=cid,
            leg_id=str(core.payoff_id),
            entitlement_reference=str(core.payoff_id),
            quantity=abs(qty),
            unit=core.unit or "certificate",
            diagnostics=diags,
        )
    if core.outcome_type is PayoffOutcomeType.POSITION_CREATION:
        qty = core.quantity if core.quantity is not None else Decimal("1")
        return PositionResultComponent(
            component_id=cid,
            leg_id=str(core.payoff_id),
            underlying_reference=str(core.payoff_id),
            direction=PositionDirection.LONG if qty >= Decimal("0") else PositionDirection.SHORT,
            quantity=abs(qty),
            contractual_entry_price=core.value if core.value is not None else Decimal("0"),
            price_currency=core.currency,
            diagnostics=diags,
        )
    if core.outcome_type is PayoffOutcomeType.SERVICE:
        qty = core.quantity if core.quantity is not None else (core.value or Decimal("0"))
        return ServiceResultComponent(
            component_id=cid,
            leg_id=str(core.payoff_id),
            service_type="service",
            facility_reference=str(core.payoff_id),
            quantity=abs(qty),
            unit=core.unit or "unit",
            diagnostics=diags,
        )
    return ScalarResultComponent(
        component_id=cid,
        leg_id=str(core.payoff_id),
        value=core.value if core.value is not None else Decimal("0"),
        unit=core.unit,
        diagnostics=diags,
    )


def core_result_to_structured(
    payoff: Any,
    core: CorePayoffResult,
    *,
    evaluation_mode: EvaluationMode,
    state_before: PayoffState | None = None,
    context_fingerprint: str | None = None,
    preserve_component_children: bool = False,
) -> StructuredPayoffResult:
    """Convert a legacy/core :class:`payoffs.types.PayoffResult` into a rich Section 33 :class:`results.PayoffResult`."""
    ref = build_payoff_reference(payoff)
    reqs = tuple(
        PayoffRequirement(requirement_id=f"missing:{k}", input_name=str(k))
        for k in core.unresolved_requirements
    )
    diags = tuple(
        PayoffDiagnostic(code="EVAL", message=d, severity=DiagnosticSeverity.INFO)
        for d in core.diagnostics
        if d
    )

    comps: list[PayoffComponentResult] = []
    if callable(getattr(core, "structured_components", None)):
        comps.extend(core.structured_components())
    elif core.status is EvaluationStatus.COMPLETE:
        if preserve_component_children and core.component_results:
            for idx, child in enumerate(core.component_results):
                if child.status is EvaluationStatus.COMPLETE:
                    comps.append(_component_from_core(child, idx))
        else:
            comps.append(_component_from_core(core, 0))
    elif core.status is EvaluationStatus.PARTIAL and core.component_results:
        for idx, child in enumerate(core.component_results):
            if child.status is EvaluationStatus.COMPLETE:
                comps.append(_component_from_core(child, idx))

    return StructuredPayoffResult(
        payoff_reference=ref,
        evaluation_status=core.status,
        evaluation_mode=evaluation_mode,
        components=tuple(comps),
        outstanding_requirements=reqs,
        state_before=state_before,
        state_after=core.resulting_state,
        diagnostics=diags,
        context_fingerprint=context_fingerprint,
    )


def expression_value_to_structured(
    expr: Any,
    value: DimensionalValue | BooleanValue | None,
    *,
    status: EvaluationStatus,
    evaluation_mode: EvaluationMode,
    unresolved: tuple[str, ...] = (),
    currency: str | None = None,
    state_before: PayoffState | None = None,
    context_fingerprint: str | None = None,
    extra_diagnostics: tuple[PayoffDiagnostic, ...] = (),
) -> StructuredPayoffResult:
    """Convert an ``ExpressionNode`` evaluation result into a Section 33 :class:`results.PayoffResult`."""
    ref = build_payoff_reference(expr)
    reqs = tuple(
        PayoffRequirement(
            requirement_id=f"missing:{k.name if hasattr(k, 'name') else str(k)}",
            input_name=str(k.name) if hasattr(k, "name") else str(k),
        )
        for k in unresolved
    )
    comps: tuple[PayoffComponentResult, ...] = ()
    if status is EvaluationStatus.COMPLETE and value is not None:
        if isinstance(value, DimensionalValue):
            ccy = currency or (value.unit if len(value.unit) == 3 and value.unit.isalpha() and value.unit.isupper() else None)
            if ccy is not None:
                comps = (MonetaryResultComponent(component_id=f"{ref.payoff_id}:value", amount=value.value, currency=ccy),)
            elif value.unit and value.unit != "1":
                comps = (QuantityResultComponent(component_id=f"{ref.payoff_id}:value", quantity=value.value, unit=value.unit),)
            else:
                comps = (ScalarResultComponent(component_id=f"{ref.payoff_id}:value", value=value.value),)
        elif isinstance(value, BooleanValue):
            comps = (ScalarResultComponent(component_id=f"{ref.payoff_id}:bool", value=Decimal("1") if value.value else Decimal("0")),)

    return StructuredPayoffResult(
        payoff_reference=ref,
        evaluation_status=status,
        evaluation_mode=evaluation_mode,
        components=comps,
        outstanding_requirements=reqs,
        state_before=state_before,
        diagnostics=extra_diagnostics,
        context_fingerprint=context_fingerprint,
    )
