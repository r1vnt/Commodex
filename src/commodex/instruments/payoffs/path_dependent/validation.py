"""Validation for path-dependent payoffs (Sections 16 & 31.1)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .crossing import CrossingPayoff
from .cumulative import CumulativePathPayoff
from .event_path import EventPathPayoff
from .extrema import RunningExtremaPayoff
from .occupation import OccupationTimePayoff
from .reset import ResettingPathPayoff
from .rolling_average import RollingAveragePayoff
from .running_average import RunningAveragePayoff
from .sequence import SequencePathPayoff
from .statistics import AccumulatedQuantityPayoff, PathStatisticPayoff

__all__ = (
    "PathDependentValidationIssue",
    "PathDependentValidationReport",
    "validate_path_dependent_payoff",
)

_PATH_PAYOFF_TYPES = (
    PathStatisticPayoff,
    AccumulatedQuantityPayoff,
    EventPathPayoff,
    RunningExtremaPayoff,
    CumulativePathPayoff,
    RunningAveragePayoff,
    RollingAveragePayoff,
    CrossingPayoff,
    OccupationTimePayoff,
    SequencePathPayoff,
    ResettingPathPayoff,
)


@dataclass(frozen=True, slots=True)
class PathDependentValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class PathDependentValidationReport:
    payoff_id: str
    issues: tuple[PathDependentValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)


def validate_path_dependent_payoff(
    payoff: Any,
    *,
    raise_on_error: bool = False,
) -> PathDependentValidationReport:
    if not isinstance(payoff, _PATH_PAYOFF_TYPES):
        raise TypeError("Unsupported path-dependent payoff type")
    issues: list[PathDependentValidationIssue] = []
    if isinstance(payoff, (PathStatisticPayoff, RollingAveragePayoff)):
        exp_len = getattr(payoff, "expected_length", None)
        win = getattr(payoff, "window_size", None)
        if exp_len is not None and win is not None and win > exp_len:
            issues.append(
                PathDependentValidationIssue(
                    "WINDOW_EXCEEDS_EXPECTED_LENGTH",
                    f"window_size ({win}) exceeds expected_length ({exp_len})",
                )
            )
    if isinstance(payoff, SequencePathPayoff) and payoff.expected_length is not None:
        if len(payoff.predicates) > payoff.expected_length:
            issues.append(
                PathDependentValidationIssue(
                    "SEQUENCE_EXCEEDS_EXPECTED_LENGTH",
                    f"Sequence requires {len(payoff.predicates)} steps > expected_length ({payoff.expected_length})",
                )
            )
    report = PathDependentValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        msgs = "; ".join(f"[{i.code}] {i.message}" for i in issues if i.severity == "ERROR")
        raise ValueError(f"Path-dependent payoff {payoff.payoff_id!r} failed validation: {msgs}")
    return report
