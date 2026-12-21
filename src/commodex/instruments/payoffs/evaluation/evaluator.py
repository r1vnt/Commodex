"""Seven-stage Section 34.2 payoff evaluation pipeline orchestrator."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from ..enums import EvaluationStatus
from ..results.base import PayoffResult as StructuredPayoffResult
from ..results.diagnostics import DiagnosticSeverity, PayoffDiagnostic
from ..results.monetary import MonetaryResultComponent
from ..settlement.cash import CashSettlementOutcome
from ..settlement.currency_conversion import convert_cash_settlement_currency
from ..settlement.outcome_mapping import map_payoff_result_to_settlement_outcome
from ..settlement.rounding import apply_settlement_rounding
from ..settlement.types import BaseSettlementOutcome
from .base import build_payoff_reference
from .composite import evaluate_composite
from .conditional import evaluate_conditional
from .context_resolution import resolve_evaluation_context
from .dependency_resolution import resolve_evaluation_dependencies
from .dispatcher import select_evaluation_backend
from .error_policy import EvaluationErrorPolicy, EvaluationErrorRecord
from .partial import partially_evaluate
from .path import evaluate_path
from .periodic import evaluate_periodic
from .requirement_resolution import resolve_input_requirements
from .scalar import evaluate_scalar
from .scenario import evaluate_scenario
from .stateful import evaluate_stateful
from .symbolic import evaluate_symbolically
from .terminal import evaluate_terminal
from .tracing import EvaluationTracer
from .types import (
    EvaluationAdjustmentSpec,
    EvaluationBackendKind,
    EvaluationOptions,
    EvaluationOutcome,
)
from .validation import validate_evaluation_context

__all__ = ("PayoffEvaluator",)


def _apply_adjustments(
    outcome: EvaluationOutcome,
    adjustments: EvaluationAdjustmentSpec | None,
) -> EvaluationOutcome:
    if adjustments is None or not outcome.result.is_complete:
        return outcome

    settlement: BaseSettlementOutcome | None = outcome.settlement_outcome
    if adjustments.map_to_settlement and settlement is None:
        if outcome.core_result is not None:
            settlement = map_payoff_result_to_settlement_outcome(
                outcome.core_result,
                treat_zero_as_no_obligation=adjustments.treat_zero_as_no_obligation,
            )
        elif len(outcome.result.components) == 1 and isinstance(outcome.result.components[0], MonetaryResultComponent):
            mc = outcome.result.components[0]
            settlement = CashSettlementOutcome(
                outcome_id=f"{outcome.payoff_id}:cash",
                amount=mc.amount,
                currency=mc.currency,
            )

    if settlement is not None:
        if adjustments.target_currency is not None and isinstance(settlement, CashSettlementOutcome):
            assert adjustments.fx_rate is not None
            settlement = convert_cash_settlement_currency(
                settlement,
                target_currency=adjustments.target_currency,
                fx_rate=adjustments.fx_rate,
                fx_reference=adjustments.fx_reference,
                round_decimals=adjustments.round_decimals,
                rounding_mode=adjustments.rounding_mode,
            )
        elif adjustments.round_decimals is not None:
            settlement = apply_settlement_rounding(
                settlement,
                decimals=adjustments.round_decimals,
                rounding_mode=adjustments.rounding_mode,
            )

    # Mirror FX/rounding adjustments into monetary result components when single monetary component
    new_result = outcome.result
    if isinstance(settlement, CashSettlementOutcome) and len(outcome.result.components) == 1 and isinstance(
        outcome.result.components[0], MonetaryResultComponent
    ):
        old_mc = outcome.result.components[0]
        new_mc = replace(old_mc, amount=settlement.amount, currency=settlement.currency, unit=settlement.currency)
        new_result = replace(outcome.result, components=(new_mc,))

    return replace(outcome, result=new_result, settlement_outcome=settlement)


class PayoffEvaluator:
    """Executes the full Section 34.2 evaluation pipeline for any Commodex payoff or expression."""

    def __init__(self, *, registry: Any = None) -> None:
        self._registry = registry

    def evaluate(
        self,
        payoff: Any,
        context: Any = None,
        *,
        options: EvaluationOptions | None = None,
    ) -> EvaluationOutcome:
        opts = options or EvaluationOptions()
        rc = resolve_evaluation_context(context)
        ref = build_payoff_reference(payoff)
        backend = select_evaluation_backend(payoff, evaluation_mode=rc.evaluation_mode, options=opts)
        tracer = (
            EvaluationTracer(
                payoff_id=ref.payoff_id,
                backend=backend,
                recorded_at=rc.effective_at,
                context_fingerprint=rc.context_fingerprint,
            )
            if opts.enable_tracing
            else None
        )

        def _trace(stage: str, status: str = "ok", detail: str = "") -> None:
            if tracer is not None:
                tracer.record(stage, status=status, detail=detail)

        try:
            # Stage 1: Payoff definition
            _trace("payoff_definition", "ok", f"type={type(payoff).__name__}")

            # Stage 2: Resolve dependencies
            dep_res = resolve_evaluation_dependencies(payoff, rc.raw_context, registry=self._registry)
            _trace("resolve_dependencies", "ok" if dep_res.all_resolved else "unresolved", f"deps={len(dep_res.dependencies)}")

            # Stage 3: Validate inputs / context
            if opts.validate_context:
                ctx_val = validate_evaluation_context(rc.raw_context, payoff=payoff)
                if not ctx_val.is_valid:
                    msgs = "; ".join(f"[{i.code}] {i.message}" for i in ctx_val.issues if i.severity == "ERROR")
                    raise ValueError(f"Invalid evaluation context: {msgs}")
                _trace("validate_inputs", "ok", "context_valid")
            else:
                _trace("validate_inputs", "skipped", "validate_context=False")

            # Stage 4: Check completeness
            functions = getattr(self._registry, "function_registry", None)
            req_summary = resolve_input_requirements(
                payoff, rc.raw_context, functions=functions,
                registry=self._registry if isinstance(self._registry, Mapping) else None
            )
            _trace(
                "check_completeness",
                "ok" if req_summary.is_complete else "partial",
                f"resolved={len(req_summary.resolved_inputs)}, missing={len(req_summary.missing_inputs)}",
            )

            # Stage 5: Dispatch & evaluate backend
            dispatch_map = {
                EvaluationBackendKind.SCALAR: evaluate_scalar,
                EvaluationBackendKind.EXPRESSION: evaluate_scalar,
                EvaluationBackendKind.TERMINAL: evaluate_terminal,
                EvaluationBackendKind.PERIODIC: evaluate_periodic,
                EvaluationBackendKind.PATH: evaluate_path,
                EvaluationBackendKind.STATEFUL: evaluate_stateful,
                EvaluationBackendKind.CONDITIONAL: evaluate_conditional,
                EvaluationBackendKind.COMPOSITE: evaluate_composite,
                EvaluationBackendKind.PARTIAL: partially_evaluate,
                EvaluationBackendKind.SYMBOLIC: evaluate_symbolically,
                EvaluationBackendKind.SCENARIO: evaluate_scenario,
            }
            handler = dispatch_map[backend]
            kwargs = {"function_registry": functions} if handler in (evaluate_scalar, partially_evaluate) else {}
            outcome = handler(payoff, rc.raw_context, options=opts, **kwargs)
            _trace("evaluate_expression", outcome.result.evaluation_status.value, f"backend={backend.value}")

            # Stage 6: Apply contractual adjustments
            if opts.adjustments is not None:
                outcome = _apply_adjustments(outcome, opts.adjustments)
                _trace("apply_contractual_adjustments", "ok", f"settlement={type(outcome.settlement_outcome).__name__}")
            else:
                _trace("apply_contractual_adjustments", "skipped", "no_adjustments")

            # Stage 7: Return typed payoff result
            _trace("return_typed_result", outcome.result.evaluation_status.value, f"components={len(outcome.result.components)}")
            return replace(outcome, trace=tracer.freeze() if tracer is not None else None)

        except Exception as exc:
            _trace("error", "error", f"{type(exc).__name__}: {exc}")
            if opts.error_policy is EvaluationErrorPolicy.RAISE:
                raise
            err = EvaluationErrorRecord(
                payoff_id=ref.payoff_id,
                error_type=type(exc).__name__,
                message=str(exc),
                stage="evaluate",
            )
            err_result = StructuredPayoffResult(
                payoff_reference=ref,
                evaluation_status=EvaluationStatus.INVALID,
                evaluation_mode=rc.evaluation_mode,
                components=(),
                state_before=rc.state_before,
                diagnostics=(
                    PayoffDiagnostic(code=err.error_type, message=err.message, severity=DiagnosticSeverity.ERROR),
                ),
                context_fingerprint=rc.context_fingerprint,
            )
            return EvaluationOutcome(
                payoff_id=ref.payoff_id,
                backend=backend,
                result=err_result,
                trace=tracer.freeze() if tracer is not None else None,
                error=err,
            )
