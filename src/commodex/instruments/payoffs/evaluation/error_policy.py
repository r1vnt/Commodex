"""Error handling policies for payoff evaluation and batch runs (Section 34)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ...specifications.identifiers import _text

__all__ = (
    "EvaluationErrorPolicy",
    "EvaluationErrorRecord",
)


class EvaluationErrorPolicy(StrEnum):
    """Controls how runtime domain or resolution errors are surfaced during evaluation."""

    RAISE = "raise"
    RETURN_ERROR_RESULT = "return_error_result"
    COLLECT_AND_CONTINUE = "collect_and_continue"


@dataclass(frozen=True, slots=True, kw_only=True)
class EvaluationErrorRecord:
    """Structured record of an evaluation error captured under non-raising error policies."""

    payoff_id: str
    error_type: str
    message: str
    stage: str = "evaluate"

    def __post_init__(self) -> None:
        object.__setattr__(self, "payoff_id", _text(self.payoff_id, "payoff_id"))
        object.__setattr__(self, "error_type", _text(self.error_type, "error_type"))
        object.__setattr__(self, "message", _text(self.message, "message"))
        object.__setattr__(self, "stage", _text(self.stage, "stage"))
