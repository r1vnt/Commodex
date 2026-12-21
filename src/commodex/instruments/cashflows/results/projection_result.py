"""Result objects for known and projected future cashflows."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from ..base import CashFlow
from ..identifiers import CurrencyCode
from ..projection.assumptions import ProjectionAssumptions
from ..projection.models import (
    ProjectedCashFlowItem,
    ProjectionResult,
    ScenarioProjectionResult,
    ScenarioProjectionSet,
)
from .cashflow_schedule import CashFlowSchedule
from .diagnostics import CashFlowDiagnostics, DiagnosticMessage, DiagnosticSeverity

__all__ = (
    "ProjectionResult",
    "ProjectedCashFlowItem",
    "ScenarioProjectionResult",
    "ScenarioProjectionSet",
    "ProjectionSummaryResult",
)


@dataclass(frozen=True, kw_only=True)
class ProjectionSummaryResult:
    """High-level immutable summary pairing a :class:`ProjectionResult` with schedule and diagnostics."""

    assumptions: ProjectionAssumptions
    projection: ProjectionResult
    schedule: CashFlowSchedule
    diagnostics: CashFlowDiagnostics = field(default_factory=CashFlowDiagnostics)

    @classmethod
    def from_projection_result(
        cls,
        result: ProjectionResult,
        *,
        diagnostics: CashFlowDiagnostics | None = None,
    ) -> ProjectionSummaryResult:
        if not isinstance(result, ProjectionResult):
            raise TypeError(f"Expected ProjectionResult, got {type(result).__name__}")
        missing: list[str] = []
        msgs: list[DiagnosticMessage] = []
        for item in result.items:
            missing.extend(item.missing_input_keys)
            if item.missing_input_keys:
                msgs.append(
                    DiagnosticMessage(
                        code="PROJECTION_MISSING_INPUTS",
                        severity=DiagnosticSeverity.WARNING,
                        message=(
                            f"CashFlow {item.cashflow.cashflow_id} missing projection inputs: "
                            f"{', '.join(item.missing_input_keys)}"
                        ),
                        cashflow_id=item.cashflow.cashflow_id,
                    )
                )
        auto_diag = CashFlowDiagnostics(missing_inputs=tuple(missing), messages=tuple(msgs))
        merged = CashFlowDiagnostics.merge((auto_diag, diagnostics)) if diagnostics is not None else auto_diag
        return cls(
            assumptions=result.assumptions,
            projection=result,
            schedule=CashFlowSchedule.from_cashflows(result.cashflows, diagnostics=merged),
            diagnostics=merged,
        )

    @property
    def determined_obligations(self) -> tuple[CashFlow, ...]:
        return self.projection.determined_obligations

    @property
    def projected_cashflows(self) -> tuple[CashFlow, ...]:
        return self.projection.projected_only_cashflows

    @property
    def unresolved_cashflows(self) -> tuple[CashFlow, ...]:
        return self.projection.unresolved_cashflows

    @property
    def totals_by_currency(self) -> dict[CurrencyCode, Decimal]:
        return self.projection.totals_by_currency
