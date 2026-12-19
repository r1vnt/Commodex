"""Validation for historical observation views and revision monotonicity (Section 41.1)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from .types import HistoricalObservation, _req_utc

__all__ = (
    "HistoryValidationIssue",
    "HistoryValidationReport",
    "validate_historical_series",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class HistoryValidationIssue:
    """Single validation issue found in a historical observation sequence."""

    code: str
    message: str
    severity: str = "error"
    observation_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class HistoryValidationReport:
    """Structured validation outcome for historical series."""

    is_valid: bool
    issues: tuple[HistoryValidationIssue, ...]

    @property
    def errors(self) -> tuple[HistoryValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity == "error")


def validate_historical_series(
    observations: Sequence[HistoricalObservation],
    *,
    as_of: datetime | UTCTimestamp | None = None,
) -> HistoryValidationReport:
    """Validate uniqueness, causal timestamps, and point-in-time safety of ``observations``."""
    cutoff = _req_utc(as_of, "as_of") if as_of is not None else None
    issues: list[HistoryValidationIssue] = []

    seen_key_rev: set[tuple[str, str, int]] = set()
    for o in observations:
        if not isinstance(o, HistoricalObservation):
            raise TypeError("All observations must be HistoricalObservation instances")
        kr = (o.observable_reference, o.series_key, o.revision_number)
        if kr in seen_key_rev:
            issues.append(
                HistoryValidationIssue(
                    code="DUPLICATE_SERIES_KEY_REVISION",
                    message=f"Duplicate revision_number {o.revision_number} for ({o.observable_reference}, {o.series_key})",
                    observation_id=o.observation_id,
                )
            )
        else:
            seen_key_rev.add(kr)

        if o.observed_at is not None and o.published_at < o.observed_at:
            issues.append(
                HistoryValidationIssue(
                    code="PUBLISHED_BEFORE_OBSERVED",
                    message="published_at cannot precede observed_at",
                    observation_id=o.observation_id,
                )
            )

        if cutoff is not None and o.knowledge_time > cutoff:
            issues.append(
                HistoryValidationIssue(
                    code="EXCEEDS_AS_OF_CUTOFF",
                    message=f"Observation knowledge_time {o.knowledge_time.isoformat()} > as_of {cutoff.isoformat()}",
                    observation_id=o.observation_id,
                )
            )

    return HistoryValidationReport(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
