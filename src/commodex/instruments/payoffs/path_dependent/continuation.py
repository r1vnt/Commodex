"""Path continuation combining realised historical state with future scenario/simulated paths (Section 31.1).

Strictly preserves the separation between realised history and hypothetical continuations:
combining realised ``HistoricalPathState`` with simulated future observations ALWAYS marks
the continued state ``is_realised=False`` and never mutates the realised history.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from ..enums import EvaluationMode
from .historical_state import HistoricalPathState, extend_historical_path_state

__all__ = (
    "PathContinuationResult",
    "continue_path_from_history",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PathContinuationResult:
    """Combined outcome of realised historical state plus continuation observations."""

    prior_state: HistoricalPathState
    continued_state: HistoricalPathState
    continuation_mode: EvaluationMode
    continuation_count: int
    contains_hypothetical_data: bool


def continue_path_from_history(
    prior_state: HistoricalPathState,
    continuation_values: Sequence[Decimal],
    *,
    as_of: datetime,
    continuation_mode: EvaluationMode = EvaluationMode.SCENARIO,
    continuation_weights: Sequence[Decimal] | None = None,
) -> PathContinuationResult:
    """Continue a path from ``prior_state`` using new realised, scenario, or simulated observations."""
    mode = (
        continuation_mode
        if isinstance(continuation_mode, EvaluationMode)
        else EvaluationMode(str(continuation_mode))
    )
    cont_is_realised = mode is EvaluationMode.REALISED
    continued = extend_historical_path_state(
        prior_state,
        continuation_values,
        as_of=as_of,
        new_weights=continuation_weights,
        is_realised=cont_is_realised,
    )
    return PathContinuationResult(
        prior_state=prior_state,
        continued_state=continued,
        continuation_mode=mode,
        continuation_count=len(continuation_values),
        contains_hypothetical_data=not continued.is_realised,
    )
