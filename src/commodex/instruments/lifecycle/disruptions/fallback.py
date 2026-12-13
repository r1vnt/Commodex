"""Only expose references selected by Core. Observations are supplied separately."""

from ....core.conventions.settlement.exceptions_policy import DisruptionResponseAction as Action
from .types import DisruptionCase


def resolve_fallback(case: DisruptionCase) -> str:
    outcome = case.outcome
    if (outcome.action_applied not in (Action.USE_FALLBACK, Action.SUBSTITUTE_BENCHMARK)
            or not outcome.substitute_reference or outcome.requires_manual_resolution
            or outcome.substitute_reference == case.benchmark_id):
        raise ValueError("No authorised replacement reference")
    return outcome.substitute_reference
