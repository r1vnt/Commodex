"""Assessment calendars describe expected observations, never price data."""

from dataclasses import dataclass, replace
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
    rows = tuple(
        item
        for item in snapshot(registry).assessments
        if (assessment_id is None or item.assessment_id == assessment_id)
        and (provider is None or item.provider_id == provider)
        and (benchmark is None or item.benchmark_id == benchmark)
        and item.effective_from <= on_date
        and (item.effective_to is None or on_date < item.effective_to)
    )
    identifiers = {item.assessment_id for item in rows}
    if len(identifiers) != 1:
        raise MissingMarketCalendarError(
            "A unique assessment/provider/benchmark mapping is required."
        )
    result = select_record(rows, on_date, as_of, strict=strict)
    require_reference(result.metadata, on_date, as_of, strict)
    return result


@dataclass(frozen=True, slots=True)
class AssessmentCalendarHandle:
    registry: object
    assessment_id: str | None = None
    provider: str | None = None
    benchmark: str | None = None
    as_of: object = None
    strict: bool = True

    def __post_init__(self):
        object.__setattr__(self, "registry", snapshot(self.registry))
        object.__setattr__(self, "as_of", stamp(self.as_of))
        if not any(
            (self.assessment_id is None or item.assessment_id == self.assessment_id)
            and (self.provider is None or item.provider_id == self.provider)
            and (self.benchmark is None or item.benchmark_id == self.benchmark)
            for item in self.registry.assessments
        ):
            raise MissingMarketCalendarError(
                "Assessment/provider/benchmark mapping is not registered."
            )

    def _at(self, as_of):
        cutoff = stamp(as_of)
        if self.as_of is not None and cutoff is not None and cutoff != self.as_of:
            raise ValueError("Assessment snapshot cutoff conflicts.")
        return replace(self, as_of=self.as_of if cutoff is None else cutoff)

    def resolve(self, day):
        return get_assessment_calendar(
            self.assessment_id,
            registry=self.registry,
            on_date=day,
            as_of=self.as_of,
            strict=self.strict,
            provider=self.provider,
            benchmark=self.benchmark,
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
    item = get_assessment_schedule(
        *args, registry=registry, on_date=on_date, as_of=as_of, strict=strict, **options
    )
    return snapshot(registry).calendars.get_calendar(
        item.assessment_calendar_id,
        version=item.metadata.calendar_version,
        on_date=on_date,
        as_of=as_of,
        include_unpublished=not strict,
    )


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
    state, result = snapshot(registry), []
    for day in date_range(start, end):
        item = get_assessment_schedule(
            assessment_id,
            registry=state,
            on_date=day,
            as_of=as_of,
            strict=strict,
            **options,
        )
        calendar = state.calendars.get_calendar(
            item.assessment_calendar_id,
            version=item.metadata.calendar_version,
            on_date=day,
            as_of=as_of,
            include_unpublished=not strict,
        )
        if calendar.is_business_day(day):
            result.append(day)
    return tuple(result)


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


def _publication(item, day, state, as_of, strict):
    if item.publication_rule is None:
        if day in item.publication_dates:
            return day
        raise MissingMarketCalendarError(
            "Publication time/date is not supplied; no default fixing time is inferred."
        )
    calendar = state.calendars.get_calendar(
        item.assessment_calendar_id,
        version=item.metadata.calendar_version,
        on_date=day,
        as_of=as_of,
        include_unpublished=not strict,
    )
    result = item.publication_rule.evaluate(
        day,
        context=RuleContext(
            calendar=calendar, as_of=stamp(as_of), timezone=item.timezone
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
    result = []
    for day in get_assessment_dates(
        assessment_id, start, end, registry=state, as_of=as_of, strict=strict, **options
    ):
        item = get_assessment_schedule(
            assessment_id,
            registry=state,
            on_date=day,
            as_of=as_of,
            strict=strict,
            **options,
        )
        value = _publication(item, day, state, as_of, strict)
        if not isinstance(value, UTCTimestamp):
            raise MissingMarketCalendarError(
                "Only a publication date is known; the timestamp remains unknown."
            )
        result.append(value)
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
    state, result = snapshot(registry), []
    for day in get_assessment_dates(
        assessment_id, start, end, registry=state, as_of=as_of, strict=strict, **options
    ):
        item = get_assessment_schedule(
            assessment_id,
            registry=state,
            on_date=day,
            as_of=as_of,
            strict=strict,
            **options,
        )
        value = _publication(item, day, state, as_of, strict)
        if isinstance(value, UTCTimestamp):
            value = value.value.astimezone(get_timezone(item.timezone)).date()
        if type(value) is not date:
            raise MissingMarketCalendarError(
                "Publication rule did not produce a scalar date/timestamp."
            )
        result.append(value)
    return tuple(sorted(set(result)))


def get_expected_publication(assessment_id, start, end, *, at_or_after=None, **options):
    candidates = get_publication_timestamps(assessment_id, start, end, **options)
    cutoff = stamp(at_or_after)
    available = tuple(
        value for value in candidates if cutoff is None or value >= cutoff
    )
    if not available:
        raise MissingMarketCalendarError(
            "No publication is expected within the explicit query bounds."
        )
    return min(available)


def get_correction_windows(assessment_id=None, *, registry, on_date, **options):
    return get_assessment_schedule(
        assessment_id, registry=registry, on_date=on_date, **options
    ).correction_windows


def get_missing_assessments(assessment_id, start, end, observed_dates, **options):
    expected = set(get_assessment_dates(assessment_id, start, end, **options))
    dates = tuple(observed_dates)
    if any(type(value) is not date for value in dates):
        raise TypeError("Assessment observation labels must be exact dates.")
    return tuple(sorted(expected - set(dates)))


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
