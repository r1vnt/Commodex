"""Benchmark assessment-day exposure without price calculations.

Date-only feeds use an inclusive publication-date cutoff. For intraday or
received/recorded-time policies, pass Calendar's point-in-time fixing results
to assessment_from_fixings instead. Calendar retains responsibility for the
market schedule and for selecting available price observations.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from ...calendar.periods.enums import FixingStatus
from ...calendar.periods.fixings import FixingScheduleResult
from ...calendar.timezones import get_timezone
from ..types import EffectivePeriod


__all__ = [
    "AssessmentStatus",
    "ScheduledAssessment",
    "AssessmentPublication",
    "BenchmarkSubstitution",
    "AssessmentEntry",
    "AssessmentExposure",
    "assessment_exposure",
    "assessment_from_fixings",
    "count_assessment_days",
]


def _id(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected a nonempty benchmark identifier")
    return value.strip()


def _date(value: date) -> date:
    if type(value) is not date:
        raise TypeError("Expected a civil date")
    return value


class AssessmentStatus(StrEnum):
    SCHEDULED = "scheduled"
    PENDING = "pending"
    MISSING = "missing"
    EXCLUDED = "excluded"
    PRELIMINARY = "preliminary"
    PUBLISHED = "published"
    CORRECTED = "corrected"


@dataclass(frozen=True, slots=True)
class ScheduledAssessment:
    """Contractual slot, optionally with an independently confirmed assessment date."""

    benchmark_id: str
    assessment_date: date
    expected_publication_date: date | None = None
    fixing_date: date | None = None
    excluded: bool = False
    actual_assessment_date: date | None = None

    def __post_init__(self):
        object.__setattr__(self, "benchmark_id", _id(self.benchmark_id))
        _date(self.assessment_date)
        if self.expected_publication_date is not None:
            _date(self.expected_publication_date)
        if self.fixing_date is not None:
            _date(self.fixing_date)
        if self.actual_assessment_date is not None:
            _date(self.actual_assessment_date)
        if type(self.excluded) is not bool:
            raise TypeError("excluded must be boolean")


@dataclass(frozen=True, slots=True)
class AssessmentPublication:
    """One release. Supply scheduled_date when the assessment itself moved."""

    benchmark_id: str
    assessment_date: date
    publication_date: date
    scheduled_date: date | None = None
    is_preliminary: bool = False
    is_corrected: bool = False
    revision: int = 0

    def __post_init__(self):
        object.__setattr__(self, "benchmark_id", _id(self.benchmark_id))
        _date(self.assessment_date)
        _date(self.publication_date)
        if self.scheduled_date is not None:
            _date(self.scheduled_date)
        if type(self.revision) is not int or self.revision < 0:
            raise ValueError("revision must be a nonnegative integer")
        if type(self.is_preliminary) is not bool or type(self.is_corrected) is not bool:
            raise TypeError("Publication flags must be boolean")


@dataclass(frozen=True, slots=True)
class BenchmarkSubstitution:
    """Replace a benchmark on scheduled assessment dates in [start, end)."""

    benchmark_id: str
    replacement_id: str
    period: EffectivePeriod

    def __post_init__(self):
        object.__setattr__(self, "benchmark_id", _id(self.benchmark_id))
        object.__setattr__(self, "replacement_id", _id(self.replacement_id))
        if self.benchmark_id == self.replacement_id:
            raise ValueError("Replacement must be a different benchmark")
        if not isinstance(self.period, EffectivePeriod):
            raise TypeError("Expected an EffectivePeriod")


@dataclass(frozen=True, slots=True)
class AssessmentEntry:
    scheduled: ScheduledAssessment
    effective_benchmark_id: str
    status: AssessmentStatus
    publication: AssessmentPublication | None
    eligible: bool
    fixing_id: str | None = None

    @property
    def actual_assessment_date(self) -> date | None:
        if self.publication is not None:
            return self.publication.assessment_date
        return self.scheduled.actual_assessment_date

    @property
    def publication_date(self) -> date | None:
        return self.publication.publication_date if self.publication else None

    @property
    def substituted(self) -> bool:
        return self.scheduled.benchmark_id != self.effective_benchmark_id


@dataclass(frozen=True, slots=True)
class AssessmentExposure:
    """One entry per contractual slot, including exclusions and missing releases.

    Date lists contain unique dates across benchmarks. Filter by contractual
    benchmark before counting if a separate averaging denominator is needed.
    """

    entries: tuple[AssessmentEntry, ...]

    def for_benchmark(self, benchmark_id: str) -> AssessmentExposure:
        key = _id(benchmark_id)
        return AssessmentExposure(tuple(e for e in self.entries if e.scheduled.benchmark_id == key))

    @property
    def scheduled_assessment_dates(self) -> tuple[date, ...]:
        return tuple(sorted({e.scheduled.assessment_date for e in self.entries}))

    @property
    def actual_assessment_dates(self) -> tuple[date, ...]:
        return tuple(sorted({d for e in self.entries if (d := e.actual_assessment_date) is not None}))

    @property
    def publication_dates(self) -> tuple[date, ...]:
        return tuple(sorted({e.publication.publication_date for e in self.entries if e.publication}))

    @property
    def fixing_dates(self) -> tuple[date, ...]:
        return tuple(sorted({e.scheduled.fixing_date for e in self.entries if e.scheduled.fixing_date}))

    @property
    def missing_assessments(self) -> tuple[AssessmentEntry, ...]:
        return tuple(e for e in self.entries if e.status == AssessmentStatus.MISSING)

    @property
    def excluded_assessments(self) -> tuple[AssessmentEntry, ...]:
        return tuple(e for e in self.entries if e.status == AssessmentStatus.EXCLUDED)

    @property
    def eligible_assessments(self) -> tuple[AssessmentEntry, ...]:
        return tuple(e for e in self.entries if e.eligible)


def count_assessment_days(exposure: AssessmentExposure, *, benchmark_id: str | None = None) -> int:
    """Count distinct eligible actual assessment dates, never publication events."""
    if benchmark_id is not None:
        exposure = exposure.for_benchmark(benchmark_id)
    return len({e.actual_assessment_date for e in exposure.eligible_assessments})


def _published_status(pub: AssessmentPublication) -> AssessmentStatus:
    if pub.is_corrected:
        return AssessmentStatus.CORRECTED
    if pub.is_preliminary:
        return AssessmentStatus.PRELIMINARY
    return AssessmentStatus.PUBLISHED


def assessment_exposure(
    schedule: Iterable[ScheduledAssessment],
    publications: Iterable[AssessmentPublication] = (),
    *,
    as_of: date,
    substitutions: Iterable[BenchmarkSubstitution] = (),
    allow_preliminary: bool = False,
    accept_corrections: bool = True,
) -> AssessmentExposure:
    """Resolve the latest eligible release per benchmark and scheduled date.

    Without an expected publication date the assessment date is the due date.
    Preliminary-only releases remain identifiable even when ineligible.
    Corrections replace earlier publications without adding averaging days.
    """
    _date(as_of)
    if type(allow_preliminary) is not bool or type(accept_corrections) is not bool:
        raise TypeError("Publication policies must be boolean")
    rules = tuple(substitutions)
    if any(not isinstance(rule, BenchmarkSubstitution) for rule in rules):
        raise TypeError("Expected BenchmarkSubstitution")
    releases = {}
    identities = {}
    for pub in publications:
        if not isinstance(pub, AssessmentPublication):
            raise TypeError("Expected AssessmentPublication")
        if pub.publication_date > as_of or pub.assessment_date > as_of:
            continue
        key = (pub.benchmark_id, pub.scheduled_date or pub.assessment_date)
        accepted = (allow_preliminary or not pub.is_preliminary) and (
            accept_corrections or not pub.is_corrected
        )
        rank = (accepted, pub.publication_date, pub.revision, pub.is_corrected, not pub.is_preliminary)
        if identities.setdefault((key, rank), pub) != pub:
            raise ValueError(f"Ambiguous publication for {key}")
        previous = releases.get(key)
        if previous is None or rank > previous[0]:
            releases[key] = (rank, pub, accepted)

    entries = {}
    for item in schedule:
        if not isinstance(item, ScheduledAssessment):
            raise TypeError("Expected ScheduledAssessment")
        day = item.assessment_date
        if item.actual_assessment_date is not None and item.actual_assessment_date > as_of:
            raise ValueError("Confirmed assessment date is later than the cutoff")
        key = (item.benchmark_id, day)
        if key in entries:
            raise ValueError(f"Duplicate scheduled assessment {key}")
        replacements = [
            rule.replacement_id for rule in rules
            if rule.benchmark_id == item.benchmark_id and rule.period.contains(day)
        ]
        if len(replacements) > 1:
            raise ValueError(f"Overlapping benchmark substitutions for {key}")
        effective = replacements[0] if replacements else item.benchmark_id
        release = releases.get((effective, day))
        pub = release[1] if release else None
        if item.excluded:
            status = AssessmentStatus.EXCLUDED
        elif pub:
            status = _published_status(pub)
        elif day > as_of:
            status = AssessmentStatus.SCHEDULED
        elif (item.expected_publication_date or day) > as_of:
            status = AssessmentStatus.PENDING
        else:
            status = AssessmentStatus.MISSING
        eligible = not item.excluded and day <= as_of and release is not None and release[2]
        entries[key] = AssessmentEntry(item, effective, status, pub, eligible)
    return AssessmentExposure(tuple(entries[k] for k in sorted(entries)))


def assessment_from_fixings(*results: FixingScheduleResult) -> AssessmentExposure:
    """Use Calendar's resolved observations and exclusions at one shared cutoff.

    Convert timestamps in the fixing's price-reference timezone (UTC if absent).
    Explicit observation reference dates take precedence over timestamp dates.
    """
    entries = []
    seen = set()
    for result in results:
        if not isinstance(result, FixingScheduleResult):
            raise TypeError("Expected Calendar FixingScheduleResult")
        if result.as_of != results[0].as_of:
            raise ValueError("Cannot mix assessment cutoffs")
        excluded = set(result.excluded_ids)
        for resolved in result.results:
            fixing = resolved.fixing
            key = (fixing.benchmark_id, fixing.fixing_id)
            if key in seen:
                raise ValueError(f"Duplicate fixing {key}")
            seen.add(key)
            ref = fixing.price_reference or result.schedule.price_reference
            zone = get_timezone(ref.timezone if ref else "UTC")
            observed = fixing.observation_timestamp.value.astimezone(zone).date()
            expected = fixing.expected_publication_timestamp
            slot = ScheduledAssessment(
                fixing.benchmark_id,
                fixing.scheduled_date or observed,
                expected.value.astimezone(zone).date() if expected else None,
                fixing.adjusted_date or observed,
                fixing.fixing_id in excluded,
            )
            obs = resolved.observation
            pub = None
            if obs is not None:
                if obs.published_at is None:
                    raise ValueError("A resolved observation needs a known publication date")
                if obs.published_at > result.as_of:
                    raise ValueError("Publication is later than the assessment cutoff")
                pub = AssessmentPublication(
                    obs.benchmark_id,
                    obs.reference_date or obs.observation_timestamp.value.astimezone(zone).date(),
                    obs.published_at.value.astimezone(zone).date(),
                    slot.assessment_date,
                    is_preliminary=obs.is_preliminary,
                    is_corrected=obs.is_corrected,
                )
            if slot.excluded:
                status = AssessmentStatus.EXCLUDED
            elif pub:
                status = _published_status(pub)
            elif resolved.status == FixingStatus.SCHEDULED:
                status = AssessmentStatus.SCHEDULED
            elif resolved.status == FixingStatus.ELAPSED:
                status = AssessmentStatus.PENDING
            else:
                status = AssessmentStatus.MISSING
            entries.append(AssessmentEntry(
                slot, pub.benchmark_id if pub else slot.benchmark_id, status, pub,
                pub is not None and not slot.excluded, fixing.fixing_id,
            ))
    return AssessmentExposure(tuple(entries))
