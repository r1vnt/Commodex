"""Central incremental, idempotent cashflow generation engine integrating all generation sources.

Each source has its own module (``from_payoffs``, ``from_lifecycle``,
``from_schedules``, ``from_delivery``, ``from_formulas``, ``from_obligations``).
The engine runs them in a fixed order, adds plug-in handler output, reconciles
the candidates against prior cashflows, matches external payment evidence and
assembles the result.
"""

from __future__ import annotations

from collections.abc import Sequence

from ...base.protocols import InstrumentProtocol
from ..amounts import ConditionalAmount
from ..base import CashFlow
from ..enums import AmountCertainty, CashFlowStatus
from .context import CashFlowContext
from .enums import CashFlowGenerationSource, DiagnosticSeverity
from .from_delivery import generate_from_deliveries
from .from_formulas import generate_from_formulas
from .from_lifecycle import generate_from_lifecycle_events
from .from_obligations import match_payment_evidence
from .from_payoffs import generate_from_exercises, generate_from_payoffs
from .from_schedules import generate_from_schedules
from .incremental import reconcile_incremental_generation
from .protocols import CashFlowGenerator, SourceCashFlowHandler
from .result import CashFlowGenerationResult, GenerationDiagnostic
from .sources import GenerationScope, SourceOutput

__all__ = ("CashFlowGenerationEngine",)


class CashFlowGenerationEngine:
    """Instrument-independent, deterministic, incremental cashflow generation engine.

    Implements :class:`CashFlowGenerator` and orchestrates the supported generation sources:
    payoff outcomes, lifecycle events, payment schedules, physical delivery obligations, exercise
    outcomes, contractual formulas, external payment records (settlement evidence only), and
    revised observations, plus any custom :class:`SourceCashFlowHandler` plug-ins.
    """

    def __init__(self, *, handlers: Sequence[SourceCashFlowHandler] = ()) -> None:
        self._handlers: tuple[SourceCashFlowHandler, ...] = tuple(handlers)

    def generate(
        self,
        instrument: InstrumentProtocol,
        context: CashFlowContext,
    ) -> CashFlowGenerationResult:
        """Generate and incrementally reconcile cashflows for `instrument` under `context`."""
        if not isinstance(context, CashFlowContext):
            raise TypeError(f"Expected CashFlowContext, got {type(context).__name__}")

        scope = GenerationScope.for_instrument(instrument, context)
        inst_id = scope.instrument_id
        inst_version = scope.instrument_version
        spec_version = scope.specification_version

        output: SourceOutput = (
            generate_from_payoffs(context.payoff_outcomes, scope)
            + generate_from_lifecycle_events(context.lifecycle_events, scope)
            + generate_from_schedules(context.payment_schedule_entries, scope)
            + generate_from_deliveries(context.delivery_obligations, scope)
            + generate_from_exercises(context.exercise_outcomes, scope)
            + generate_from_formulas(context.contractual_formulas, scope)
        )
        candidates = output.cashflows
        diagnostics = output.diagnostics
        cancelled_obligations = set(context.cancelled_obligation_ids) | output.cancelled_obligation_ids

        # Custom plugin source handlers
        for handler in self._handlers:
            candidates.extend(handler.produce(instrument, context))

        # ------------------------------------------------------------------
        # 7. Incremental & idempotent reconciliation (also handles Revised Observations & Cancellations)
        # ------------------------------------------------------------------
        for rev in context.revised_observations:
            known_ids = {c.cashflow_id for c in candidates} | {p.cashflow_id for p in context.prior_cashflows}
            if rev.prior_cashflow_id not in known_ids:
                diagnostics.append(
                    GenerationDiagnostic(
                        code="REVISED_OBSERVATION_TARGET_MISSING",
                        severity=DiagnosticSeverity.WARNING,
                        message=f"Revised observation {rev.revision_key!r} references unknown cashflow {rev.prior_cashflow_id}",
                        source=CashFlowGenerationSource.REVISED_OBSERVATION,
                        related_cashflow_id=rev.prior_cashflow_id,
                    )
                )

        reconciled, diff = reconcile_incremental_generation(
            candidates,
            context.prior_cashflows,
            cancelled_obligation_ids=frozenset(cancelled_obligations),
            revised_observations=context.revised_observations,
            perspective_party=context.perspective_party,
        )

        # ------------------------------------------------------------------
        # 8. External payment records -> Settlement evidence ONLY (never a new economic obligation!)
        # ------------------------------------------------------------------
        settlement_evidence, evidence_diagnostics = match_payment_evidence(context.external_payment_records, reconciled)
        diagnostics.extend(evidence_diagnostics)

        # ------------------------------------------------------------------
        # Partition reconciled cashflows cleanly into resolved, unresolved, and conditional
        # ------------------------------------------------------------------
        resolved_cfs: list[CashFlow] = []
        unresolved_cfs: list[CashFlow] = []
        conditional_cfs: list[CashFlow] = []

        for cf in reconciled:
            if cf.amount.certainty is AmountCertainty.CONDITIONAL or isinstance(cf.amount, ConditionalAmount):
                conditional_cfs.append(cf)
            elif cf.status is CashFlowStatus.UNRESOLVED or cf.amount.certainty in {
                AmountCertainty.UNRESOLVED,
                AmountCertainty.FORMULA,
                AmountCertainty.PARTIAL,
            }:
                unresolved_cfs.append(cf)
            else:
                resolved_cfs.append(cf)

        warnings = tuple(d for d in diagnostics if d.severity is DiagnosticSeverity.WARNING)

        return CashFlowGenerationResult(
            instrument_id=inst_id,
            instrument_version=inst_version,
            specification_version=spec_version,
            context=context,
            cashflows=tuple(resolved_cfs),
            unresolved_cashflows=tuple(unresolved_cfs),
            unresolved_schedules=tuple(output.unresolved_schedules),
            required_observations=tuple(output.required_observations),
            required_lifecycle_events=tuple(output.required_lifecycle_events),
            conditional_obligations=tuple(conditional_cfs),
            non_monetary_outcomes=tuple(output.non_monetary_outcomes),
            settlement_evidence=settlement_evidence,
            warnings=warnings,
            diagnostics=tuple(diagnostics),
            reconciliation_diff=diff,
        )


# Protocol conformance assertion
_ENGINE_PROTO_CHECK: CashFlowGenerator = CashFlowGenerationEngine()
