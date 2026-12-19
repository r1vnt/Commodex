"""Alignment validation checking look-ahead cutoffs, spread limits, and completeness (Section 38.3)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from ....core.calendar.types import UTCTimestamp
from .multi_series import MultiSeriesAlignmentResult
from .types import (
    AlignmentResult,
    _non_negative_timedelta,
    _req_utc,
)

__all__ = (
    "AlignmentValidationIssue",
    "AlignmentValidationReport",
    "validate_alignment",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class AlignmentValidationIssue:
    """Single validation issue found while inspecting an alignment result."""

    code: str
    message: str
    severity: str = "error"
    target_key: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class AlignmentValidationReport:
    """Structured alignment validation report."""

    is_valid: bool
    issues: tuple[AlignmentValidationIssue, ...]

    @property
    def errors(self) -> tuple[AlignmentValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity == "error")

    @property
    def warnings(self) -> tuple[AlignmentValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity == "warning")


def validate_alignment(
    result: AlignmentResult | MultiSeriesAlignmentResult,
    *,
    as_of: datetime | UTCTimestamp | None = None,
    max_allowed_spread: timedelta | None = None,
    require_all_matched: bool = False,
) -> AlignmentValidationReport:
    """Validate point-in-time safety, timing spread tolerances, and match completeness (Section 38.3)."""
    cutoff = _req_utc(as_of, "as_of") if as_of is not None else result.as_of
    max_spread = (
        _non_negative_timedelta(max_allowed_spread, "max_allowed_spread")
        if max_allowed_spread is not None
        else None
    )
    issues: list[AlignmentValidationIssue] = []

    if isinstance(result, AlignmentResult):
        for m in result.matches:
            if not m.is_matched:
                if require_all_matched:
                    issues.append(
                        AlignmentValidationIssue(
                            code="UNMATCHED_TARGET",
                            message=f"Target {m.target_key!r} could not be matched ({m.status.value})",
                            target_key=m.target_key,
                        )
                    )
                continue
            obs = m.matched_observation
            assert obs is not None
            if cutoff is not None and obs.knowledge_time > cutoff:
                issues.append(
                    AlignmentValidationIssue(
                        code="LOOKAHEAD_VIOLATION",
                        message=f"Matched observation {obs.observation_id!r} became available after as_of",
                        target_key=m.target_key,
                    )
                )
            if max_spread is not None and m.time_difference is not None and abs(m.time_difference) > max_spread:
                issues.append(
                    AlignmentValidationIssue(
                        code="SPREAD_TOLERANCE_EXCEEDED",
                        message=f"Time difference {abs(m.time_difference)} exceeds max_allowed_spread ({max_spread})",
                        target_key=m.target_key,
                    )
                )
    elif isinstance(result, MultiSeriesAlignmentResult):
        for row in result.rows:
            t_key = row.target_timestamp.isoformat()
            if require_all_matched and not row.all_matched:
                missing_names = [k for k, v in row.observations.items() if v is None]
                issues.append(
                    AlignmentValidationIssue(
                        code="INCOMPLETE_MULTI_SERIES_ROW",
                        message=f"Missing aligned observations for series: {', '.join(missing_names)}",
                        target_key=t_key,
                    )
                )
            if row.synchronisation.lookahead_violations:
                issues.append(
                    AlignmentValidationIssue(
                        code="LOOKAHEAD_VIOLATION",
                        message=row.synchronisation.reason,
                        target_key=t_key,
                    )
                )
            if (
                max_spread is not None
                and row.synchronisation.observation_time_spread is not None
                and row.synchronisation.observation_time_spread > max_spread
            ):
                issues.append(
                    AlignmentValidationIssue(
                        code="SPREAD_TOLERANCE_EXCEEDED",
                        message=(
                            f"Cross-series spread {row.synchronisation.observation_time_spread} "
                            f"exceeds max_allowed_spread ({max_spread})"
                        ),
                        target_key=t_key,
                    )
                )
            if cutoff is not None:
                for s_name, obs in row.observations.items():
                    if obs is not None and obs.knowledge_time > cutoff:
                        issues.append(
                            AlignmentValidationIssue(
                                code="LOOKAHEAD_VIOLATION",
                                message=f"Series {s_name!r} observation {obs.observation_id!r} exceeds as_of cutoff",
                                target_key=t_key,
                            )
                        )
    else:
        raise TypeError("result must be an AlignmentResult or MultiSeriesAlignmentResult")

    return AlignmentValidationReport(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
