"""Scenario and batch-scenario payoff evaluation backends (Section 34.1 & 34.3)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

from ..context import PayoffContext
from ..enums import EvaluationMode
from ..results.scenario import ScenarioResultEntry, ScenarioResultSet
from .scalar import evaluate_scalar
from .types import EvaluationBackendKind, EvaluationOptions, EvaluationOutcome

__all__ = (
    "evaluate_scenario",
    "evaluate_scenarios",
)

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _as_scenario_context(scenario_context: Any) -> PayoffContext:
    if isinstance(scenario_context, PayoffContext):
        if scenario_context.evaluation_mode not in (EvaluationMode.SCENARIO, EvaluationMode.SIMULATED):
            return replace(scenario_context, evaluation_mode=EvaluationMode.SCENARIO)
        return scenario_context
    if isinstance(scenario_context, Mapping):
        return PayoffContext(
            evaluation_mode=EvaluationMode.SCENARIO,
            effective_at=_EPOCH,
            knowledge_time=_EPOCH,
            hypothetical_observations=dict(scenario_context),
        )
    raise TypeError(f"Unsupported scenario context type: {type(scenario_context).__name__}")


def evaluate_scenario(
    payoff: Any,
    scenario_context: Any,
    *,
    options: EvaluationOptions | None = None,
) -> EvaluationOutcome:
    """Evaluate ``payoff`` under a single hypothetical scenario context (strictly tagged non-realised) (Section 34.3)."""
    ctx = _as_scenario_context(scenario_context)
    out = evaluate_scalar(payoff, ctx, options=options)
    return replace(out, backend=EvaluationBackendKind.SCENARIO)


def evaluate_scenarios(
    payoff: Any,
    scenarios: Mapping[str, Any] | Sequence[tuple[str, Any]],
    *,
    set_id: str = "scenario_set",
    options: EvaluationOptions | None = None,
) -> ScenarioResultSet:
    """Evaluate ``payoff`` across a named collection of hypothetical scenarios (Section 34.3)."""
    items = list(scenarios.items()) if isinstance(scenarios, Mapping) else list(scenarios)
    entries: list[ScenarioResultEntry] = []
    for sc_id, sc_ctx in items:
        out = evaluate_scenario(payoff, sc_ctx, options=options)
        entries.append(ScenarioResultEntry(scenario_id=str(sc_id), result=out.result))
    return ScenarioResultSet(set_id=set_id, entries=tuple(entries))
