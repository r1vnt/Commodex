"""Assessment calendars describe expected observations, never price data."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date

from ..date_rules import RuleContext, RuleResult
from ..exchanges.registry import (
    MissingMarketCalendarError,
    require_reference,
    select_record,
    snapshot,
)
from ..exchanges.types import AssessmentSchedule, stamp
from ..intervals import date_range
from ..timezones import get_timezone
from ..types import UTCTimestamp


def _filter_candidates(assessments, assessment_id=None, provider=None, benchmark=None,):
    """Pre-filter registry assessments by static selectors once per query or handle."""
    return tuple(
        item
        for item in assessments
        if (assessment_id is None or item.assessment_id == assessment_id)
        and (provider is None or item.provider_id == provider)
        and (benchmark is None or item.benchmark_id == benchmark)
    )


def _select_schedule_from_candidates(candidates, on_date, as_of, strict):
    """Resolve the unique active schedule on *on_date* from pre-filtered candidates."""
    rows = tuple(
        item
        for item in candidates
        if item.effective_from <= on_date
        and (item.effective_to is None or on_date < item.effective_to)
    )
    if not rows:
        raise MissingMarketCalendarError(
            "A unique assessment/provider/benchmark mapping is required."
        )
    # Fast uniqueness check without allocating a set on every day.
    first_id = rows[0].assessment_id
    if len(rows) > 1 and any(item.assessment_id != first_id for item in rows[1:]):
        raise MissingMarketCalendarError(
            "A unique assessment/provider/benchmark mapping is required."
        )
    result = select_record(rows, on_date, as_of, strict=strict)
    require_reference(result.metadata, on_date, as_of, strict)
    return result


def get_assessment_schedule(
    assessment_id=None,
    *,
    registry,
    on_date,
    as_of=None,
    provider=None,
    benchmark=None,
    strict=True,
):
    """Return the unique effective assessment schedule for *on_date*."""
    candidates = _filter_candidates(
        snapshot(registry).assessments,
        assessment_id=assessment_id,
        provider=provider,
        benchmark=benchmark,
    )
    return _select_schedule_from_candidates(candidates, on_date, as_of, strict)


@dataclass(frozen=True, slots=True)
class AssessmentCalendarHandle:
    registry: object
    assessment_id: str | None = None
    provider: str | None = None
    benchmark: str | None = None
    as_of: object = None
    strict: bool = True

    # Cached pre-filtered records so resolve() / is_business_day() avoid scanning
    # the full registry on every call. Excluded from init so replace() recomputes it.
    _candidates: tuple = field(init=False, repr=False, compare=False, hash=False)

    def __post_init__(self):
        state = snapshot(self.registry)
        object.__setattr__(self, "registry", state)
        object.__setattr__(self, "as_of", stamp(self.as_of))

        # Validate registration and cache matching records in a single pass.
        candidates = _filter_candidates(
            state.assessments,
            assessment_id=self.assessment_id,
            provider=self.provider,
            benchmark=self.benchmark,
        )
        if not candidates:
            raise MissingMarketCalendarError(
                "Assessment/provider/benchmark mapping is not registered."
            )
        object.__setattr__(self, "_candidates", candidates)

    def _at(self, as_of):
        cutoff = stamp(as_of)
        if self.as_of is not None and cutoff is not None and cutoff != self.as_of:
            raise ValueError("Assessment snapshot cutoff conflicts.")
        return replace(self, as_of=self.as_of if cutoff is None else cutoff)

    def resolve(self, day):
        """Resolve the concrete calendar for *day* using the handle's cached snapshot."""
        # Bypasses state_or_discovery(), snapshot(), and full-registry scans.
        item = _select_schedule_from_candidates(
            self._candidates, day, self.as_of, self.strict
        )
        return self.registry.calendars.get_calendar(
            item.assessment_calendar_id,
            version=item.metadata.calendar_version,
            on_date=day,
            as_of=self.as_of,
            include_unpublished=not self.strict,
        )

    def _historical_validate(self, day):
        self.resolve(day)

    def is_business_day(self, day):
        return self.resolve(day).is_business_day(day)

    def is_holiday(self, day):
        return self.resolve(day).is_holiday(day)


def get_assessment_calendar(
    *args, registry=None, on_date=None, as_of=None, strict=True, **options
):
    from ..exchanges.coverage import state_or_discovery

    registry = state_or_discovery(registry)
    if on_date is None:
        if len(args) > 1 or options.keys() - {"provider", "benchmark"}:
            raise TypeError(
                "Assessment handle requires an assessment ID or provider/benchmark selectors."
            )
        return AssessmentCalendarHandle(
            registry,
            args[0] if args else None,
            options.get("provider"),
            options.get("benchmark"),
            stamp(as_of),
            strict,
        )

    # Snapshot once instead of twice across schedule and calendar lookups.
    state = snapshot(registry)
    item = get_assessment_schedule(
        *args,
        registry=state,
        on_date=on_date,
        as_of=as_of,
        strict=strict,
        **options,
    )
    return state.calendars.get_calendar(
        item.assessment_calendar_id,
        version=item.metadata.calendar_version,
        on_date=on_date,
        as_of=as_of,
        include_unpublished=not strict,
    )


def _iter_assessment_days(
    assessment_id,
    start,
    end,
    *,
    state,
    as_of,
    strict,
    provider=None,
    benchmark=None,
):
    """Yield (day, schedule_item, calendar) for every open assessment day in [start, end).

    Pre-filters registry candidates once and reuses the resolved schedule and calendar
    so callers do not repeat schedule/calendar lookups for each open day.
    """
    candidates = _filter_candidates(
        state.assessments,
        assessment_id=assessment_id,
        provider=provider,
        benchmark=benchmark,
    )
    get_cal = state.calendars.get_calendar
    include_unpublished = not strict

    for day in date_range(start, end):
        item = _select_schedule_from_candidates(candidates, day, as_of, strict)
        calendar = get_cal(
            item.assessment_calendar_id,
            version=item.metadata.calendar_version,
            on_date=day,
            as_of=as_of,
            include_unpublished=include_unpublished,
        )
        if calendar.is_business_day(day):
            yield day, item, calendar


def get_assessment_dates(
    assessment_id=None,
    start=None,
    end=None,
    *,
    registry,
    as_of=None,
    strict=True,
    **options,
):
    state = snapshot(registry)
    return tuple(
        day
        for day, _, _ in _iter_assessment_days(
            assessment_id,
            start,
            end,
            state=state,
            as_of=as_of,
            strict=strict,
            **options,
        )
    )


def get_assessment_windows(assessment_id=None, *, registry, on_date, **options):
    item = get_assessment_schedule(
        assessment_id, registry=registry, on_date=on_date, **options
    )
    from ..timezones import local_day_bounds

    bounds = local_day_bounds(on_date, item.timezone)
    return tuple(
        window.intersection(bounds)
        for window in item.observation_windows
        if window.overlaps(bounds)
    )


def _publication(item, day, calendar, as_of_stamp):
    """Evaluate the publication timestamp or date using an already-resolved calendar."""
    if item.publication_rule is None:
        if day in item.publication_dates:
            return day
        raise MissingMarketCalendarError(
            "Publication time/date is not supplied; no default fixing time is inferred."
        )
    result = item.publication_rule.evaluate(
        day,
        context=RuleContext(
            calendar=calendar, as_of=as_of_stamp, timezone=item.timezone
        ),
    )
    return result.value if isinstance(result, RuleResult) else result


def get_publication_timestamps(
    assessment_id=None,
    start=None,
    end=None,
    *,
    registry,
    as_of=None,
    strict=True,
    **options,
):
    state = snapshot(registry)
    # Coerce as_of once before the loop instead of on every publication evaluation.
    as_of_stamp = stamp(as_of)
    result = []
    append = result.append

    # Single pass: reuses (item, calendar) from _iter_assessment_days.
    for day, item, calendar in _iter_assessment_days(
        assessment_id,
        start,
        end,
        state=state,
        as_of=as_of,
        strict=strict,
        **options,
    ):
        value = _publication(item, day, calendar, as_of_stamp)
        if not isinstance(value, UTCTimestamp):
            raise MissingMarketCalendarError(
                "Only a publication date is known; the timestamp remains unknown."
            )
        append(value)
    return tuple(result)


def get_publication_dates(
    assessment_id=None,
    start=None,
    end=None,
    *,
    registry,
    as_of=None,
    strict=True,
    **options,
):
    state = snapshot(registry)
    as_of_stamp = stamp(as_of)
    # Deduplicate directly into a set and cache resolved timezone objects locally.
    result: set[date] = set()
    add = result.add
    tz_cache: dict[str, object] = {}

    for day, item, calendar in _iter_assessment_days(
        assessment_id,
        start,
        end,
        state=state,
        as_of=as_of,
        strict=strict,
        **options,
    ):
        value = _publication(item, day, calendar, as_of_stamp)
        if isinstance(value, UTCTimestamp):
            tz_name = item.timezone
            tz = tz_cache.get(tz_name)
            if tz is None:
                tz = get_timezone(tz_name)
                tz_cache[tz_name] = tz
            value = value.value.astimezone(tz).date()
        if type(value) is not date:
            raise MissingMarketCalendarError(
                "Publication rule did not produce a scalar date/timestamp."
            )
        add(value)
    return tuple(sorted(result))


def get_expected_publication(assessment_id, start, end, *, at_or_after=None, **options):
    candidates = get_publication_timestamps(assessment_id, start, end, **options)
    cutoff = stamp(at_or_after)
    # Stream min() directly without materialising an intermediate filtered tuple.
    earliest = min(
        (value for value in candidates if cutoff is None or value >= cutoff),
        default=None,
    )
    if earliest is None:
        raise MissingMarketCalendarError(
            "No publication is expected within the explicit query bounds."
        )
    return earliest


def get_correction_windows(assessment_id=None, *, registry, on_date, **options):
    return get_assessment_schedule(
        assessment_id, registry=registry, on_date=on_date, **options
    ).correction_windows


def get_missing_assessments(assessment_id, start, end, observed_dates, **options):
    # Validate and build the observed set in a single pass.
    observed: set[date] = set()
    for value in observed_dates:
        if type(value) is not date:
            raise TypeError("Assessment observation labels must be exact dates.")
        observed.add(value)
    expected = set(get_assessment_dates(assessment_id, start, end, **options))
    return tuple(sorted(expected - observed))


def get_assessment_schedule_as_of(assessment_id=None, *, as_of, **options):
    return get_assessment_schedule(assessment_id, as_of=as_of, **options)


__all__ = (
    "AssessmentCalendarHandle",
    "AssessmentSchedule",
    "get_assessment_calendar",
    "get_assessment_dates",
    "get_assessment_schedule",
    "get_assessment_schedule_as_of",
    "get_assessment_windows",
    "get_correction_windows",
    "get_expected_publication",
    "get_missing_assessments",
    "get_publication_dates",
    "get_publication_timestamps",
)