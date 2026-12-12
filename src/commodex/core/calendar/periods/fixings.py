"""Scheduled observations, holiday rolling, partial-period states, and price availability."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, localcontext
from fractions import Fraction
from typing import Any

from .. import adjustments as adj
from .. import business_days as bd
from .. import trading_days as td
from ..benchmark_calendars.providers import AssessmentSeriesSpec, get_assessment_series
from ..benchmark_calendars.publication_schedules import expected_publication_timestamp
from ..lifecycle.types import instant
from ..timezones import get_timezone
from ..types import (
    DateRange,
    IntervalSet,
    LocalTimestamp,
    TimeInterval,
    UTCTimestamp,
    YearMonth,
)
from .enums import (
    FixingAvailabilityState,
    FixingStatus,
    FixingWeightingBasis,
    HolidayCollisionPolicy,
    HolidayTreatment,
    PeriodPurpose,
    PeriodType,
)
from .exceptions import (
    HistoricalPeriodCoverageError,
    IncompatiblePeriodError,
    InvalidPeriodWeightError,
    InvalidPricingPeriodError,
    MissingHistoricalWeightError,
    MissingPeriodContextError,
    NegativePeriodWeightError,
    UnsupportedPeriodTypeError,
)
from .types import (
    PricingPeriod,
    QuantityInterval,
    decimal,
    provenance,
    text,
)


@dataclass(frozen=True, slots=True)
class PriceReference:
    """Identifies an assessment provider and exact series for observation lookup."""

    provider_id: str
    series_id: str
    benchmark_id: str | None = None
    assessment_calendar_id: str | None = None
    timezone: str = "UTC"
    local_publication_time: time | None = None
    publication_lag_days: int = 0
    publication_lag: timedelta = timedelta()
    fallback_series_id: str | None = None

    def __post_init__(self) -> None:
        text(self.provider_id)
        text(self.series_id)
        object.__setattr__(self, "provider_id", self.provider_id.strip().upper())
        object.__setattr__(self, "series_id", self.series_id.strip().upper())
        bm = self.benchmark_id if self.benchmark_id is not None else self.series_id
        text(bm)
        object.__setattr__(self, "benchmark_id", bm)
        get_timezone(self.timezone)
        if self.local_publication_time is not None and (
            type(self.local_publication_time) is not time
            or self.local_publication_time.tzinfo is not None
        ):
            raise InvalidPricingPeriodError(
                "local_publication_time must be a timezone-naive datetime.time."
            )
        if type(self.publication_lag_days) is not int or self.publication_lag_days < 0:
            raise InvalidPricingPeriodError(
                "publication_lag_days must be non-negative int."
            )
        if (
            not isinstance(self.publication_lag, timedelta)
            or self.publication_lag < timedelta()
        ):
            raise InvalidPricingPeriodError(
                "publication_lag must be a non-negative timedelta."
            )
        if self.fallback_series_id is not None:
            text(self.fallback_series_id)
            object.__setattr__(
                self, "fallback_series_id", self.fallback_series_id.strip().upper()
            )

    @classmethod
    def from_series(
        cls, spec_or_id: AssessmentSeriesSpec | str, *, provider_id: str | None = None
    ) -> PriceReference:
        spec = (
            spec_or_id
            if isinstance(spec_or_id, AssessmentSeriesSpec)
            else get_assessment_series(spec_or_id, provider_id=provider_id)
        )
        return cls(
            provider_id=spec.provider_id,
            series_id=spec.series_id,
            benchmark_id=spec.benchmark_id,
            assessment_calendar_id=spec.calendar_id,
            timezone=spec.timezone,
            local_publication_time=spec.local_publication_time,
            publication_lag_days=spec.publication_lag_days,
            publication_lag=spec.publication_lag,
            fallback_series_id=spec.fallback_series_id,
        )


@dataclass(frozen=True, slots=True)
class ScheduledFixing:
    """Single contractual observation retaining both scheduled and adjusted reference dates."""

    fixing_id: str
    benchmark_id: str
    observation_timestamp: UTCTimestamp
    expected_publication_timestamp: UTCTimestamp | None = None
    weight: object = 1
    is_projected: bool = False
    scheduled_date: date | None = None
    adjusted_date: date | None = None
    price_reference: PriceReference | None = None
    normalised_weight: object = None
    holiday_treatment: HolidayTreatment | None = None
    rolled_from_dates: tuple[date, ...] = ()

    def __post_init__(self) -> None:
        text(self.fixing_id)
        text(self.benchmark_id)
        object.__setattr__(
            self, "observation_timestamp", instant(self.observation_timestamp)
        )
        if self.expected_publication_timestamp is not None:
            object.__setattr__(
                self,
                "expected_publication_timestamp",
                instant(self.expected_publication_timestamp),
            )
        object.__setattr__(self, "weight", decimal(self.weight))
        if self.weight < 0:
            raise NegativePeriodWeightError("Fixing weights must be nonnegative.")
        if (
            self.expected_publication_timestamp is not None
            and self.expected_publication_timestamp < self.observation_timestamp
        ):
            raise InvalidPricingPeriodError(
                "Expected publication cannot precede the observation."
            )
        if self.scheduled_date is not None and type(self.scheduled_date) is not date:
            raise InvalidPricingPeriodError(
                "ScheduledFixing.scheduled_date must be exact datetime.date or None."
            )
        if self.adjusted_date is not None and type(self.adjusted_date) is not date:
            raise InvalidPricingPeriodError(
                "ScheduledFixing.adjusted_date must be exact datetime.date or None."
            )
        if self.price_reference is not None and not isinstance(
            self.price_reference, PriceReference
        ):
            raise TypeError("Expected PriceReference.")
        if self.normalised_weight is not None:
            nw = decimal(self.normalised_weight)
            if nw < 0:
                raise NegativePeriodWeightError(
                    "Normalised fixing weight must be nonnegative."
                )
            object.__setattr__(self, "normalised_weight", nw)
        if self.holiday_treatment is not None:
            object.__setattr__(
                self,
                "holiday_treatment",
                HolidayTreatment.from_wire(self.holiday_treatment),
            )
        rolled = tuple(self.rolled_from_dates)
        if any(type(d) is not date for d in rolled):
            raise InvalidPricingPeriodError(
                "rolled_from_dates must contain exact dates."
            )
        object.__setattr__(self, "rolled_from_dates", rolled)


@dataclass(frozen=True, slots=True)
class FixingSchedule:
    """Contractual sequence of scheduled observations with weighting and provenance."""

    schedule_id: str
    period_id: str
    benchmark_id: str
    fixings: tuple[ScheduledFixing, ...]
    as_of: UTCTimestamp
    version: str = "1"
    is_projected: bool = False
    calendar_versions: tuple[str, ...] = ()
    provenance: tuple[object, ...] = ()
    weighting_basis: FixingWeightingBasis | None = None
    total_weight: object = None
    price_reference: PriceReference | None = None

    def __post_init__(self) -> None:
        for name in ("schedule_id", "period_id", "benchmark_id", "version"):
            text(getattr(self, name))
        object.__setattr__(self, "fixings", tuple(self.fixings))
        object.__setattr__(self, "as_of", instant(self.as_of))
        object.__setattr__(self, "calendar_versions", tuple(self.calendar_versions))
        object.__setattr__(self, "provenance", provenance(self.provenance))
        if len({f.fixing_id for f in self.fixings}) != len(self.fixings) or any(
            f.benchmark_id != self.benchmark_id for f in self.fixings
        ):
            raise InvalidPricingPeriodError(
                "Fixing identities/benchmarks are inconsistent."
            )
        if self.weighting_basis is not None:
            object.__setattr__(
                self,
                "weighting_basis",
                FixingWeightingBasis.from_wire(self.weighting_basis),
            )
        if self.total_weight is not None:
            tw = decimal(self.total_weight)
            if tw < 0:
                raise NegativePeriodWeightError(
                    "Total schedule weight must be nonnegative."
                )
            if tw != sum((f.weight for f in self.fixings), Decimal(0)):
                raise InvalidPeriodWeightError(
                    "Total schedule weight must equal the contractual fixing weights."
                )
            object.__setattr__(self, "total_weight", tw)
        if self.price_reference is not None and not isinstance(
            self.price_reference, PriceReference
        ):
            raise TypeError("Expected PriceReference.")

    @property
    def contractual_total_weight(self) -> Decimal:
        if self.total_weight is not None:
            return self.total_weight
        return sum((decimal(f.weight) for f in self.fixings), Decimal(0))

    @property
    def observation_count(self) -> int:
        return len(self.fixings)


@dataclass(frozen=True, slots=True)
class PricingObservation:
    """Published or corrected price observation linked by observation/publication/reception timestamps."""

    observation_id: str
    fixing_id: str
    benchmark_id: str
    value: object
    observation_timestamp: UTCTimestamp
    published_at: UTCTimestamp | None
    received_at: UTCTimestamp | None
    recorded_at: UTCTimestamp
    source_id: str
    revision_id: str | None = None
    is_preliminary: bool = False
    is_corrected: bool = False
    series_id: str | None = None
    reference_date: date | None = None

    def __post_init__(self) -> None:
        for name in ("observation_id", "fixing_id", "benchmark_id", "source_id"):
            text(getattr(self, name))
        object.__setattr__(self, "value", decimal(self.value))
        for name in (
            "observation_timestamp",
            "published_at",
            "received_at",
            "recorded_at",
        ):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, instant(getattr(self, name)))
        for name in ("is_preliminary", "is_corrected"):
            if type(getattr(self, name)) is not bool:
                raise TypeError("Observation flags must be bool.")
        if self.series_id is not None:
            text(self.series_id)
        if self.reference_date is not None and type(self.reference_date) is not date:
            raise InvalidPricingPeriodError(
                "PricingObservation.reference_date must be exact datetime.date or None."
            )


@dataclass(frozen=True, slots=True)
class ResolvedFixing:
    fixing: ScheduledFixing
    status: FixingStatus
    observation: PricingObservation | None = None
    substituted_from: str | None = None


@dataclass(frozen=True, slots=True)
class PartialFixingEntry:
    """Single contractual observation partitioned into Available / Due / Scheduled state."""

    fixing: ScheduledFixing
    state: FixingAvailabilityState
    status: FixingStatus
    normalised_weight: object
    observation: PricingObservation | None = None
    substituted_from: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "state", FixingAvailabilityState.from_wire(self.state))
        object.__setattr__(self, "status", FixingStatus.from_wire(self.status))
        object.__setattr__(self, "normalised_weight", decimal(self.normalised_weight))


@dataclass(frozen=True, slots=True)
class PartialFixingSummary:
    """Partial-period valuation partition preserving the full contractual denominator."""

    schedule_id: str
    benchmark_id: str
    as_of: UTCTimestamp
    entries: tuple[PartialFixingEntry, ...]
    total_count: int
    available_count: int
    due_count: int
    scheduled_count: int
    total_weight: object
    available_weight: object
    due_weight: object
    scheduled_weight: object
    fixed_weight_share: object
    due_weight_share: object
    scheduled_weight_share: object
    outstanding_weight_share: object
    fixed_weighted_contribution: object
    interim_average_of_available: object = None
    warnings: tuple[str, ...] = ()

    @property
    def outstanding_count(self) -> int:
        return self.due_count + self.scheduled_count

    @property
    def outstanding_weight(self) -> Decimal:
        return self.due_weight + self.scheduled_weight

    @property
    def available_entries(self) -> tuple[PartialFixingEntry, ...]:
        return tuple(
            e for e in self.entries if e.state == FixingAvailabilityState.AVAILABLE
        )

    @property
    def due_entries(self) -> tuple[PartialFixingEntry, ...]:
        return tuple(
            e
            for e in self.entries
            if e.state == FixingAvailabilityState.DUE_AWAITING_DATA
        )

    @property
    def scheduled_entries(self) -> tuple[PartialFixingEntry, ...]:
        return tuple(
            e for e in self.entries if e.state == FixingAvailabilityState.SCHEDULED
        )

    @property
    def available_fixings(self) -> tuple[ScheduledFixing, ...]:
        return tuple(e.fixing for e in self.available_entries)

    @property
    def due_fixings(self) -> tuple[ScheduledFixing, ...]:
        return tuple(e.fixing for e in self.due_entries)

    @property
    def scheduled_fixings(self) -> tuple[ScheduledFixing, ...]:
        return tuple(e.fixing for e in self.scheduled_entries)


@dataclass(frozen=True, slots=True)
class FixingScheduleResult:
    schedule: FixingSchedule
    results: tuple[ResolvedFixing, ...]
    as_of: UTCTimestamp
    excluded_ids: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "results", tuple(self.results))
        object.__setattr__(self, "as_of", instant(self.as_of))
        object.__setattr__(self, "excluded_ids", tuple(self.excluded_ids))
        object.__setattr__(self, "warnings", tuple(self.warnings))

    @property
    def fixings(self) -> tuple[ScheduledFixing, ...]:
        return self.schedule.fixings

    @property
    def effective_fixings(self) -> tuple[ScheduledFixing, ...]:
        return tuple(f for f in self.fixings if f.fixing_id not in self.excluded_ids)

    def summarize(self) -> PartialFixingSummary:
        """Return clean 3-state partition (Available / Due, awaiting data / Scheduled) with contractual weights."""
        return summarise_fixing_schedule_result(self)


def observation_availability(
    record: PricingObservation, *, availability: str = "later"
) -> UTCTimestamp | None:
    if availability == "published":
        timestamp = record.published_at
    elif availability == "received":
        timestamp = record.received_at
    elif availability == "later":
        if record.published_at is None or record.received_at is None:
            return None
        timestamp = max(record.published_at, record.received_at)
    else:
        raise InvalidPricingPeriodError(
            "Availability basis must be published/received/later."
        )
    return (
        None
        if timestamp is None
        else max(timestamp, record.recorded_at, record.observation_timestamp)
    )


class InMemoryPricingObservationProvider:
    def __init__(self, observations=()) -> None:
        records = tuple(observations)
        if any(not isinstance(o, PricingObservation) for o in records):
            raise TypeError("Expected PricingObservation records.")
        ids: dict[str, PricingObservation] = {}
        for record in records:
            if record.observation_id in ids and ids[record.observation_id] != record:
                raise HistoricalPeriodCoverageError(
                    "Conflicting pricing observation ID."
                )
            ids[record.observation_id] = record
        self._records = tuple(ids.values())

    def get_observations(
        self,
        benchmark_id: str,
        period: Any,
        as_of: Any,
        *,
        fallback_benchmark_id: str | None = None,
    ):
        cutoff = instant(as_of)
        allowed = (
            {benchmark_id}
            if fallback_benchmark_id is None
            else {benchmark_id, fallback_benchmark_id}
        )
        start = period.start if hasattr(period, "start") else None
        end = period.end if hasattr(period, "end") else None
        return tuple(
            o
            for o in self._records
            if (o.benchmark_id in allowed or o.series_id in allowed)
            and o.recorded_at <= cutoff
            and (start is None or start <= o.observation_timestamp)
            and (end is None or o.observation_timestamp < end)
        )


class LegacyPricingObservationProviderAdapter:
    """Explicitly adapt a three-argument provider; fallback lookup uses a second call.

    Provider exceptions propagate unchanged. Use this only for providers whose
    ``get_observations(benchmark_id, period, as_of)`` lacks the fallback keyword.
    """

    def __init__(self, provider: Any) -> None:
        self.provider = provider

    def get_observations(
        self, benchmark_id, period, as_of, *, fallback_benchmark_id=None
    ):
        primary = tuple(self.provider.get_observations(benchmark_id, period, as_of))
        if fallback_benchmark_id is None or fallback_benchmark_id == benchmark_id:
            return primary
        return primary + tuple(
            self.provider.get_observations(fallback_benchmark_id, period, as_of)
        )


def _calendar_as_of(calendar: Any, as_of: UTCTimestamp | None) -> UTCTimestamp | None:
    if as_of is None or calendar is None:
        return None
    if type(calendar) is bd.BusinessDayCalendar:
        return None
    return as_of


def _is_eligible_day(
    day: date, frequency: str, calendar: Any, as_of: UTCTimestamp | None
) -> bool:
    eff_as_of = _calendar_as_of(calendar, as_of)
    if isinstance(calendar, AssessmentSeriesSpec):
        return calendar.is_publication_day(day, as_of=eff_as_of)
    if frequency == "trading" or (
        frequency == "settlement" and type(calendar) is not bd.BusinessDayCalendar
    ):
        return bool(td.is_trading_day(day, calendar, as_of=eff_as_of))
    if calendar is not None:
        return bool(bd.is_business_day(day, calendar, as_of=eff_as_of))
    return True


def _adjust_observation_date(
    label: date,
    *,
    frequency: str,
    calendar: Any,
    treatment: HolidayTreatment,
    as_of: UTCTimestamp | None,
) -> date | None:
    if _is_eligible_day(label, frequency, calendar, as_of):
        return label
    if treatment == HolidayTreatment.SKIP:
        return None
    eff_cal = (
        calendar.to_calendar()
        if isinstance(calendar, AssessmentSeriesSpec)
        else calendar
    )
    if eff_cal is None:
        raise MissingPeriodContextError(
            "Rolling an ineligible fixing date requires an explicit calendar."
        )
    eligibility = "trading" if frequency == "trading" else "business"
    res = adj.adjust_date(
        label,
        treatment.value,
        calendar=eff_cal,
        eligibility=eligibility,
        as_of=_calendar_as_of(eff_cal, as_of),
    )
    return res.value if hasattr(res, "value") else res


def _resolve_price_ref(
    price_reference: PriceReference | AssessmentSeriesSpec | str | None,
    fallback_benchmark: str | None,
) -> tuple[PriceReference | None, AssessmentSeriesSpec | None]:
    if price_reference is None:
        return None, None
    if isinstance(price_reference, PriceReference):
        return price_reference, None
    if isinstance(price_reference, AssessmentSeriesSpec):
        return PriceReference.from_series(price_reference), price_reference
    if isinstance(price_reference, str):
        spec = get_assessment_series(price_reference)
        return PriceReference.from_series(spec), spec
    raise TypeError(
        "price_reference must be PriceReference, AssessmentSeriesSpec, series_id string, or None."
    )


def _compute_weights(
    fixings: list[ScheduledFixing],
    *,
    basis: FixingWeightingBasis,
    weights: Any,
    period: PricingPeriod,
    tz: str,
) -> list[ScheduledFixing]:
    if not fixings:
        return []
    n = len(fixings)
    raw_weights: list[Decimal]
    if weights is not None:
        if isinstance(weights, dict):
            raw_weights = []
            for f in fixings:
                if f.fixing_id in weights:
                    raw_weights.append(decimal(weights[f.fixing_id]))
                elif f.scheduled_date is not None and f.scheduled_date in weights:
                    raw_weights.append(decimal(weights[f.scheduled_date]))
                elif f.adjusted_date is not None and f.adjusted_date in weights:
                    raw_weights.append(decimal(weights[f.adjusted_date]))
                else:
                    local_d = f.observation_timestamp.to_local(tz).naive.date()
                    if local_d in weights:
                        raw_weights.append(decimal(weights[local_d]))
                    else:
                        raise InvalidPeriodWeightError(
                            f"Missing weight entry for fixing {f.fixing_id!r}."
                        )
        elif isinstance(weights, (tuple, list)):
            seq = list(weights)
            if seq and isinstance(seq[0], QuantityInterval):
                raw_weights = []
                for f in fixings:
                    matched = [
                        decimal(q.quantity)
                        for q in seq
                        if q.interval.contains(f.observation_timestamp)
                    ]
                    if not matched:
                        raise InvalidPeriodWeightError(
                            f"No physical/volume quantity interval covers fixing {f.fixing_id!r}."
                        )
                    raw_weights.append(sum(matched, Decimal(0)))
            else:
                if len(seq) != n:
                    raise InvalidPeriodWeightError(
                        f"Expected {n} explicit weights, got {len(seq)}."
                    )
                raw_weights = [decimal(x) for x in seq]
        else:
            raise TypeError(
                "weights must be a sequence, date/id mapping, or QuantityInterval tuple."
            )
    elif basis == FixingWeightingBasis.DAY_COUNT:
        dates_seq = [
            (
                f.adjusted_date
                or f.scheduled_date
                or f.observation_timestamp.to_local(tz).naive.date()
            )
            for f in fixings
        ]
        end_d = period.end.to_local(tz).naive.date()
        raw_weights = []
        for idx, d in enumerate(dates_seq):
            nxt = (
                dates_seq[idx + 1]
                if idx + 1 < len(dates_seq)
                else max(d + timedelta(days=1), end_d)
            )
            span = max(1, (nxt - d).days)
            raw_weights.append(Decimal(span))
    else:
        raw_weights = [Decimal(f.weight) for f in fixings]

    for w in raw_weights:
        if w < 0:
            raise NegativePeriodWeightError("Fixing weights must be nonnegative.")

    total_frac = sum((Fraction(w) for w in raw_weights), Fraction(0))
    if total_frac == 0:
        raise InvalidPeriodWeightError(
            "Sum of contractual fixing weights must be positive."
        )

    out: list[ScheduledFixing] = []
    with localcontext() as ctx:
        ctx.prec = 50
        for f, raw_w in zip(fixings, raw_weights):
            norm = Decimal((Fraction(raw_w) / total_frac).numerator) / Decimal(
                (Fraction(raw_w) / total_frac).denominator
            )
            out.append(replace(f, weight=raw_w, normalised_weight=norm))
    return out


def generate_fixing_schedule(
    period: PricingPeriod,
    *,
    frequency: str,
    benchmark_id: str | None = None,
    calendar: Any = None,
    local_times: tuple[time, ...] | None = None,
    timezone: str | None = None,
    explicit: Any = (),
    publication_lag: timedelta = timedelta(),
    publication_lag_days: int = 0,
    publication_time: time | None = None,
    holiday_treatment: HolidayTreatment | str = HolidayTreatment.SKIP,
    collision_policy: HolidayCollisionPolicy | str = HolidayCollisionPolicy.KEEP_BOTH,
    weighting_basis: FixingWeightingBasis | str | None = None,
    weights: Any = None,
    price_reference: PriceReference | AssessmentSeriesSpec | str | None = None,
    weekday: int | None = None,
    month_day: int | None = None,
    calendar_version: str | None = None,
    max_fixings: int = 100000,
) -> FixingSchedule:
    """Expand fixing frequency rules into scheduled & adjusted observations with weights."""
    p_ref, series_spec = _resolve_price_ref(price_reference, benchmark_id)
    if series_spec is not None:
        calendar = series_spec if calendar is None else calendar
        timezone = series_spec.timezone if timezone is None else timezone
        if local_times is None:
            local_times = (series_spec.local_publication_time,)
        if publication_time is None:
            publication_time = series_spec.local_publication_time
        if publication_lag_days == 0:
            publication_lag_days = series_spec.publication_lag_days
        if publication_lag == timedelta():
            publication_lag = series_spec.publication_lag
    elif p_ref is not None:
        timezone = p_ref.timezone if timezone is None else timezone
        if publication_time is None:
            publication_time = p_ref.local_publication_time
        if local_times is None and p_ref.local_publication_time is not None:
            local_times = (p_ref.local_publication_time,)
        if publication_lag_days == 0:
            publication_lag_days = p_ref.publication_lag_days
        if publication_lag == timedelta():
            publication_lag = p_ref.publication_lag

    benchmark = (
        benchmark_id
        or (p_ref.benchmark_id if p_ref is not None else None)
        or period.benchmark_id
    )
    if benchmark is None:
        raise MissingPeriodContextError(
            "Fixings require an explicit benchmark identity."
        )
    if not isinstance(publication_lag, timedelta) or publication_lag < timedelta():
        raise InvalidPricingPeriodError("Publication lag must be nonnegative.")
    if type(publication_lag_days) is not int or publication_lag_days < 0:
        raise InvalidPricingPeriodError("Publication lag days must be nonnegative int.")

    treatment = HolidayTreatment.from_wire(holiday_treatment)
    collision = HolidayCollisionPolicy.from_wire(collision_policy)
    w_basis = (
        FixingWeightingBasis.from_wire(weighting_basis)
        if weighting_basis is not None
        else (FixingWeightingBasis.EXPLICIT if weights is not None else None)
    )

    use_profile_clock = timezone is None or timezone == period.timezone
    timezone = timezone or period.timezone
    fixings: list[ScheduledFixing] = []
    fixed_offset = (
        None
        if period.profile is None or not use_profile_clock
        else period.profile.fixed_offset
    )

    if frequency != "explicit" and not local_times:
        raise MissingPeriodContextError(
            "Fixing clock times must be explicitly supplied by the contractual benchmark methodology."
        )

    def _pub_ts(
        obs_ts: UTCTimestamp, ref_d: date | None, clock: time | None
    ) -> UTCTimestamp:
        if (
            publication_lag_days > 0
            and ref_d is not None
            and (publication_time or clock) is not None
        ):
            eff_cal = (
                calendar.to_calendar()
                if isinstance(calendar, AssessmentSeriesSpec)
                else calendar
            )
            return expected_publication_timestamp(
                ref_d,
                local_publication_time=publication_time or clock,
                timezone=timezone,
                publication_lag_days=publication_lag_days,
                publication_lag=publication_lag,
                calendar=eff_cal,
                as_of=_calendar_as_of(eff_cal, period.as_of),
            )
        if publication_time is not None and ref_d is not None:
            return expected_publication_timestamp(
                ref_d,
                local_publication_time=publication_time,
                timezone=timezone,
                publication_lag_days=publication_lag_days,
                publication_lag=publication_lag,
                calendar=None,
                as_of=period.as_of,
            )
        return UTCTimestamp(obs_ts.value + publication_lag)

    def _obs_ts(ref_d: date, clock: time) -> UTCTimestamp:
        if fixed_offset is not None:
            from .profiles import local_boundary

            return local_boundary(ref_d, clock, period.profile)
        return LocalTimestamp.from_parts(ref_d, clock, timezone).to_utc(
            ambiguous="raise", nonexistent="raise"
        )

    if frequency == "explicit":
        for index, value in enumerate(explicit):
            if isinstance(value, ScheduledFixing):
                fixing = value
            elif type(value) is date:
                if not local_times:
                    raise MissingPeriodContextError(
                        "Fixing clock times must be explicitly supplied for date-only explicit dates."
                    )
                adj_d = _adjust_observation_date(
                    value,
                    frequency="business",
                    calendar=calendar,
                    treatment=treatment,
                    as_of=period.as_of,
                )
                if adj_d is None:
                    continue
                for clock in local_times:
                    ts = _obs_ts(adj_d, clock)
                    fixing = ScheduledFixing(
                        f"{period.period_id}:fix:{len(fixings)}",
                        benchmark,
                        ts,
                        _pub_ts(ts, adj_d, clock),
                        is_projected=period.is_projected,
                        scheduled_date=value,
                        adjusted_date=adj_d,
                        price_reference=p_ref,
                        holiday_treatment=treatment,
                        rolled_from_dates=(value,),
                    )
                    if (
                        fixing.benchmark_id != benchmark
                        or not period.eligible_intervals.contains(
                            fixing.observation_timestamp
                        )
                    ):
                        raise InvalidPricingPeriodError(
                            "Explicit fixing lies outside its benchmark or eligible pricing period."
                        )
                    fixings.append(fixing)
                continue
            else:
                ts = instant(value)
                d_loc = ts.to_local(timezone).naive.date()
                fixing = ScheduledFixing(
                    f"{period.period_id}:fix:{index}",
                    benchmark,
                    ts,
                    _pub_ts(ts, d_loc, None),
                    scheduled_date=d_loc,
                    adjusted_date=d_loc,
                    price_reference=p_ref,
                )
            if (
                fixing.benchmark_id != benchmark
                or not period.eligible_intervals.contains(fixing.observation_timestamp)
            ):
                raise InvalidPricingPeriodError(
                    "Explicit fixing lies outside its benchmark or eligible pricing period."
                )
            fixings.append(fixing)
    else:
        allowed_freqs = (
            "daily",
            "calendar",
            "business",
            "trading",
            "pricing",
            "settlement",
            "weekly",
            "monthly",
            "period_end",
        )
        if frequency not in allowed_freqs:
            raise UnsupportedPeriodTypeError(
                "Use an explicit contractual schedule for irregular/event-linked fixings."
            )
        if (
            frequency in ("business", "trading", "pricing", "settlement")
            and calendar is None
        ):
            raise MissingPeriodContextError(
                "Eligible fixing days require their explicit pricing calendar."
            )
        if fixed_offset is not None:
            first = period.start.value.astimezone(timezone_fixed(fixed_offset)).date()
            last = period.end.value.astimezone(timezone_fixed(fixed_offset)).date()
        else:
            first = period.start.to_local(timezone).naive.date()
            last = period.end.to_local(timezone).naive.date()
        if (last - first).days > 36600:
            raise UnsupportedPeriodTypeError(
                "Fixing generation exceeds its bounded daily horizon."
            )

        for ordinal in range(first.toordinal(), last.toordinal() + 1):
            label = date.fromordinal(ordinal)
            # Determine if `label` is a scheduled candidate date under frequency
            if frequency == "weekly":
                if type(weekday) is not int or not 0 <= weekday <= 6:
                    raise MissingPeriodContextError(
                        "Weekly fixings need an explicitly selected weekday."
                    )
                if label.weekday() != weekday:
                    continue
            elif frequency == "monthly":
                if month_day == "end":
                    from calendar import monthrange

                    if label.day != monthrange(label.year, label.month)[1]:
                        continue
                else:
                    if type(month_day) is not int or not 1 <= month_day <= 31:
                        raise MissingPeriodContextError(
                            "Monthly fixings need an explicitly selected calendar day."
                        )
                    if label.day != month_day:
                        continue

            if frequency == "calendar":
                adj_date: date | None = label
            else:
                adj_freq = (
                    "business"
                    if frequency in ("daily", "weekly", "monthly", "period_end")
                    else (
                        "trading"
                        if frequency == "settlement"
                        and type(calendar) is not bd.BusinessDayCalendar
                        else ("business" if frequency == "settlement" else frequency)
                    )
                )
                adj_date = _adjust_observation_date(
                    label,
                    frequency=adj_freq,
                    calendar=calendar,
                    treatment=treatment,
                    as_of=period.as_of,
                )
            if adj_date is None:
                continue

            for clock in local_times:
                # Check contractual eligibility against unadjusted scheduled date when rolling inside period,
                # OR adjusted timestamp inside period when unrolled:
                value = _obs_ts(adj_date, clock)
                sched_ts = _obs_ts(label, clock)
                in_period = (
                    period.eligible_intervals.contains(value)
                    if treatment == HolidayTreatment.SKIP
                    else (
                        period.eligible_intervals.contains(sched_ts)
                        or period.eligible_intervals.contains(value)
                    )
                )
                if in_period:
                    fixings.append(
                        ScheduledFixing(
                            f"{period.period_id}:fix:{len(fixings)}",
                            benchmark,
                            value,
                            _pub_ts(value, adj_date, clock),
                            is_projected=period.is_projected,
                            scheduled_date=label,
                            adjusted_date=adj_date,
                            price_reference=p_ref,
                            holiday_treatment=treatment
                            if treatment != HolidayTreatment.SKIP
                            else None,
                            rolled_from_dates=(label,) if adj_date != label else (),
                        )
                    )
                if len(fixings) > max_fixings:
                    raise InvalidPricingPeriodError(
                        "Fixing schedule exceeds its materialisation bound."
                    )

        if frequency == "period_end":
            fixings = fixings[-1:]

    if collision != HolidayCollisionPolicy.KEEP_BOTH and len(fixings) > 1:
        grouped: dict[tuple[UTCTimestamp, str], list[ScheduledFixing]] = {}
        for f in fixings:
            key = (f.observation_timestamp, f.benchmark_id)
            grouped.setdefault(key, []).append(f)
        merged: list[ScheduledFixing] = []
        for items in grouped.values():
            if len(items) == 1:
                merged.append(items[0])
            else:
                first_item = items[0]
                all_sched = tuple(
                    d
                    for item in items
                    for d in (
                        item.rolled_from_dates
                        or ((item.scheduled_date,) if item.scheduled_date else ())
                    )
                )
                combined_w = (
                    sum((decimal(item.weight) for item in items), Decimal(0))
                    if collision == HolidayCollisionPolicy.MERGE
                    else decimal(first_item.weight)
                )
                merged.append(
                    replace(
                        first_item,
                        weight=combined_w,
                        rolled_from_dates=all_sched,
                    )
                )
        fixings = merged

    if len(fixings) > max_fixings:
        raise InvalidPricingPeriodError("Too many fixings.")
    fixings.sort(
        key=lambda f: (
            f.observation_timestamp,
            f.scheduled_date or f.adjusted_date or date.min,
            f.fixing_id,
        )
    )

    if w_basis is not None or weights is not None:
        fixings = _compute_weights(
            fixings,
            basis=w_basis or FixingWeightingBasis.EQUAL,
            weights=weights,
            period=period,
            tz=timezone,
        )

    total_w = (
        sum((decimal(f.weight) for f in fixings), Decimal(0)) if fixings else Decimal(0)
    )
    sources = period.provenance
    if series_spec is not None:
        from ..types import CalendarProvenance

        source = series_spec.provenance or CalendarProvenance(
            source_id=series_spec.series_id,
            source_name="Commodex assessment model",
            verification_status=series_spec.verification_status,
            notes=(
                "Research model; provider-published schedule has not been independently verified.",
            ),
        )
        sources = sources + (source,)
    return FixingSchedule(
        f"{period.period_id}:fixings",
        period.period_id,
        benchmark,
        tuple(fixings),
        period.as_of,
        is_projected=period.is_projected,
        calendar_versions=period.calendar_versions
        + (() if calendar_version is None else (calendar_version,)),
        provenance=sources,
        weighting_basis=w_basis,
        total_weight=total_w if (w_basis is not None or weights is not None) else None,
        price_reference=p_ref,
    )


def timezone_fixed(offset: timedelta):
    return timezone(offset)


def generate_monthly_fixing_schedule(
    month_or_period: PricingPeriod | YearMonth | DateRange,
    *,
    frequency: str = "daily",
    benchmark_id: str | None = None,
    price_reference: PriceReference | AssessmentSeriesSpec | str | None = None,
    provider_id: str | None = None,
    series_id: str | None = None,
    calendar: Any = None,
    holiday_treatment: HolidayTreatment | str = HolidayTreatment.SKIP,
    collision_policy: HolidayCollisionPolicy | str = HolidayCollisionPolicy.KEEP_BOTH,
    local_time: time | None = None,
    local_times: tuple[time, ...] | None = None,
    local_publication_time: time | None = None,
    timezone: str | None = None,
    publication_lag_days: int = 0,
    publication_lag: timedelta = timedelta(),
    weighting_basis: FixingWeightingBasis | str = FixingWeightingBasis.EQUAL,
    weights: Any = None,
    weekday: int | None = None,
    month_day: int | str | None = None,
    explicit: Any = (),
    as_of: UTCTimestamp | datetime | None = None,
    calendar_version: str | None = None,
    allow_projected: bool = False,
) -> FixingSchedule:
    """High-level builder for a monthly (or DateRange) fixing schedule with calendar, lag, and weights."""
    if series_id is not None and price_reference is None:
        price_reference = get_assessment_series(series_id, provider_id=provider_id)
    p_ref, series_spec = _resolve_price_ref(price_reference, benchmark_id)
    eff_tz = timezone or (
        series_spec.timezone if series_spec else (p_ref.timezone if p_ref else "UTC")
    )
    eff_bm = benchmark_id or (p_ref.benchmark_id if p_ref else "BENCHMARK.DEFAULT")
    if isinstance(month_or_period, PricingPeriod):
        period = month_or_period
    else:
        if isinstance(month_or_period, YearMonth):
            dr = month_or_period.to_date_range()
            label_id = (
                month_or_period.code()
                if hasattr(month_or_period, "code")
                else str(month_or_period)
            )
        elif isinstance(month_or_period, DateRange):
            dr = month_or_period
            label_id = f"{dr.start.isoformat()}..{dr.end.isoformat()}"
        else:
            raise InvalidPricingPeriodError(
                "month_or_period must be PricingPeriod, YearMonth, or DateRange."
            )
        s_utc = LocalTimestamp.from_parts(dr.start, time(0, 0), eff_tz).to_utc(
            ambiguous="earlier", nonexistent="shift_forward"
        )
        e_utc = LocalTimestamp.from_parts(dr.end, time(0, 0), eff_tz).to_utc(
            ambiguous="earlier", nonexistent="shift_forward"
        )
        cutoff = instant(as_of) if as_of is not None else s_utc
        period = PricingPeriod(
            period_id=f"FIX:{label_id}:{eff_bm}",
            tenor=month_or_period if isinstance(month_or_period, YearMonth) else None,
            period_type=PeriodType.MONTHLY
            if isinstance(month_or_period, YearMonth)
            else PeriodType.CUSTOM,
            purpose=PeriodPurpose.FIXING,
            start=s_utc,
            end=e_utc,
            eligible_intervals=IntervalSet((TimeInterval(s_utc, e_utc),)),
            timezone=eff_tz,
            profile_id=p_ref.series_id if p_ref is not None else "FIXING.DEFAULT",
            profile_version="1.0",
            benchmark_id=eff_bm,
            as_of=cutoff,
            is_projected=allow_projected,
        )

    eff_clocks = local_times
    if eff_clocks is None and local_time is not None:
        eff_clocks = (local_time,)
    elif eff_clocks is None and local_publication_time is not None:
        eff_clocks = (local_publication_time,)
    elif eff_clocks is None and series_spec is not None:
        eff_clocks = (series_spec.local_publication_time,)
    elif eff_clocks is None and frequency != "explicit":
        eff_clocks = (time(16, 30),)

    return generate_fixing_schedule(
        period,
        frequency=frequency,
        benchmark_id=eff_bm,
        calendar=calendar,
        local_times=eff_clocks,
        timezone=eff_tz,
        explicit=explicit,
        publication_lag=publication_lag,
        publication_lag_days=publication_lag_days,
        publication_time=local_publication_time,
        holiday_treatment=holiday_treatment,
        collision_policy=collision_policy,
        weighting_basis=weighting_basis,
        weights=weights,
        price_reference=series_spec if series_spec is not None else p_ref,
        weekday=weekday,
        month_day=month_day,
        calendar_version=calendar_version,
    )


def _rank_record(
    record: PricingObservation, availability: str
) -> tuple[UTCTimestamp, UTCTimestamp]:
    av = observation_availability(record, availability=availability)
    assert av is not None
    return (av, record.recorded_at)


def get_period_observation_schedule_as_of(
    schedule: FixingSchedule,
    provider: Any,
    period: PricingPeriod | None,
    as_of: Any,
    *,
    availability: str = "later",
    allow_preliminary: bool = False,
    accept_corrections: bool = True,
    missing_policy: str = "pending",
    source_priority: tuple[str, ...] = (),
    authorised_substitution: bool = False,
    max_substitution_age: timedelta | None = None,
    fallback_benchmark_id: str | None = None,
    allow_series_matching: bool = False,
) -> FixingScheduleResult:
    """Resolve supplied observations at ``as_of`` separating corrections, missing data, and future fixings."""
    cutoff = instant(as_of)
    if schedule.as_of > cutoff or (period is not None and period.as_of > cutoff):
        raise HistoricalPeriodCoverageError(
            "Schedule/period was unavailable at the requested cutoff."
        )
    if period is not None and schedule.period_id != period.period_id:
        raise IncompatiblePeriodError(
            "Fixing schedule belongs to another pricing period."
        )

    if period is not None:
        query_period: Any = period
    elif schedule.fixings:
        span_start = UTCTimestamp(
            min(f.observation_timestamp for f in schedule.fixings).value
            - timedelta(days=1)
        )
        span_end = UTCTimestamp(
            max(f.observation_timestamp for f in schedule.fixings).value
            + timedelta(days=1)
        )
        query_period = TimeInterval(span_start, span_end)
    else:
        query_period = TimeInterval(
            cutoff, UTCTimestamp(cutoff.value + timedelta(seconds=1))
        )

    if provider is None:
        records: tuple[PricingObservation, ...] = ()
    elif isinstance(provider, (tuple, list)):
        records = tuple(
            o
            for o in provider
            if o.recorded_at <= cutoff
            and query_period.start <= o.observation_timestamp < query_period.end
        )
    else:
        records = tuple(
            provider.get_observations(
                schedule.benchmark_id,
                query_period,
                cutoff,
                fallback_benchmark_id=fallback_benchmark_id,
            )
        )

    expected = {f.fixing_id: f for f in schedule.fixings}
    by_obs_ts: dict[UTCTimestamp, list[ScheduledFixing]] = {}
    for f in schedule.fixings:
        by_obs_ts.setdefault(f.observation_timestamp, []).append(f)

    revisions: dict[tuple[str, str], PricingObservation] = {}
    fallback_revisions: dict[tuple[str, UTCTimestamp, str], PricingObservation] = {}

    for record in records:
        available = observation_availability(record, availability=availability)
        if available is None or available > cutoff:
            continue
        if record.is_preliminary and not allow_preliminary:
            continue
        if record.is_corrected and not accept_corrections:
            continue

        is_fallback = fallback_benchmark_id is not None and (
            record.benchmark_id == fallback_benchmark_id
            or record.series_id == fallback_benchmark_id
        )
        if is_fallback:
            fb_key = (
                fallback_benchmark_id,
                record.observation_timestamp,
                record.source_id,
            )
            old_fb = fallback_revisions.get(fb_key)
            r_new = _rank_record(record, availability)
            if (
                old_fb is not None
                and _rank_record(old_fb, availability) == r_new
                and old_fb != record
            ):
                raise HistoricalPeriodCoverageError(
                    "Ambiguous observation correction precedence."
                )
            if old_fb is None or r_new > _rank_record(old_fb, availability):
                fallback_revisions[fb_key] = record
            continue

        target_fixing_ids: list[str]
        if record.fixing_id in expected:
            if record.benchmark_id != schedule.benchmark_id:
                raise IncompatiblePeriodError(
                    "Observation provider returned an unrelated benchmark/fixing."
                )
            if (
                record.observation_timestamp
                != expected[record.fixing_id].observation_timestamp
            ):
                raise InvalidPricingPeriodError(
                    "Observation timestamp does not match its scheduled fixing."
                )
            target_fixing_ids = [record.fixing_id]
        elif (
            allow_series_matching
            and record.benchmark_id == schedule.benchmark_id
            and record.observation_timestamp in by_obs_ts
        ):
            target_fixing_ids = [
                f.fixing_id for f in by_obs_ts[record.observation_timestamp]
            ]
        else:
            raise IncompatiblePeriodError(
                "Observation provider returned an unrelated benchmark/fixing."
            )

        for fid in target_fixing_ids:
            key = (fid, record.source_id)
            old = revisions.get(key)
            r_new = _rank_record(record, availability)
            if (
                old is not None
                and _rank_record(old, availability) == r_new
                and old != record
            ):
                raise HistoricalPeriodCoverageError(
                    "Ambiguous observation correction precedence."
                )
            if old is None or r_new > _rank_record(old, availability):
                revisions[key] = record

    # Group once: resolving a long strip must not scan every revision for each fixing.
    grouped: dict[str, list[PricingObservation]] = {}
    for (fid, _source), record in revisions.items():
        grouped.setdefault(fid, []).append(record)
    fallback_grouped: dict[UTCTimestamp, list[PricingObservation]] = {}
    for (_benchmark, obs_ts, _source), record in fallback_revisions.items():
        fallback_grouped.setdefault(obs_ts, []).append(record)
    priorities = {
        source: index for index, source in reversed(tuple(enumerate(source_priority)))
    }

    def select_source(candidates: list[PricingObservation]) -> PricingObservation:
        ranked = [o for o in candidates if o.source_id in priorities]
        if ranked:
            return min(ranked, key=lambda o: priorities[o.source_id])
        if len({o.value for o in candidates}) == 1:
            return min(candidates, key=lambda o: (o.source_id, o.observation_id))
        raise HistoricalPeriodCoverageError(
            "Conflicting pricing sources require explicit precedence."
        )

    selected = {fid: select_source(candidates) for fid, candidates in grouped.items()}

    valid_policies = {
        "raise",
        "pending",
        "mark_unavailable",
        "exclude_and_renormalise",
        "previous_available",
        "following_available",
        "fallback_assessment",
        "reschedule",
        "external_determination",
    }
    if missing_policy not in valid_policies:
        raise InvalidPricingPeriodError("Unknown missing fixing policy.")
    if (
        missing_policy
        in ("exclude_and_renormalise", "previous_available", "following_available")
        and not authorised_substitution
    ):
        raise MissingPeriodContextError(
            "Changing contractual observations requires explicit methodology authorisation."
        )

    results: list[ResolvedFixing] = []
    excluded: list[str] = []
    warnings: list[str] = []

    for fixing in schedule.fixings:
        record = selected.get(fixing.fixing_id)
        if record is not None:
            results.append(
                ResolvedFixing(
                    fixing,
                    FixingStatus.CORRECTED
                    if record.is_corrected
                    else FixingStatus.PUBLISHED,
                    record,
                )
            )
            continue

        # Classify due/scheduled based on expected publication time when present, otherwise observation time:
        due_gate = (
            fixing.expected_publication_timestamp
            if fixing.expected_publication_timestamp is not None
            else fixing.observation_timestamp
        )
        if fixing.observation_timestamp > cutoff:
            status = FixingStatus.SCHEDULED
        elif (
            fixing.expected_publication_timestamp is not None
            and fixing.expected_publication_timestamp > cutoff
        ):
            status = FixingStatus.ELAPSED
        else:
            if missing_policy == "raise":
                raise MissingHistoricalWeightError(
                    "A required published fixing is unavailable."
                )
            if missing_policy == "fallback_assessment":
                if fallback_benchmark_id is None:
                    raise MissingPeriodContextError(
                        "fallback_assessment policy requires fallback_benchmark_id."
                    )
                fb_cands = fallback_grouped.get(fixing.observation_timestamp, [])
                if fb_cands:
                    chosen_fb = select_source(fb_cands)
                    results.append(
                        ResolvedFixing(
                            fixing,
                            FixingStatus.SUBSTITUTED,
                            chosen_fb,
                            fallback_benchmark_id,
                        )
                    )
                    continue
            status = (
                FixingStatus.PENDING
                if missing_policy == "pending"
                else FixingStatus.UNAVAILABLE
            )
            if missing_policy == "exclude_and_renormalise":
                excluded.append(fixing.fixing_id)
                warnings.append(
                    "Contractually authorised exclusion; preserve the original scheduled fixing record."
                )
            elif missing_policy in ("previous_available", "following_available"):
                if (
                    max_substitution_age is None
                    or not isinstance(max_substitution_age, timedelta)
                    or max_substitution_age < timedelta()
                ):
                    raise MissingPeriodContextError(
                        "Fixing substitution requires its explicit maximum time displacement."
                    )
                earlier = missing_policy == "previous_available"
                sub_cands = [
                    o
                    for o in selected.values()
                    if (
                        o.observation_timestamp < fixing.observation_timestamp
                        if earlier
                        else o.observation_timestamp > fixing.observation_timestamp
                    )
                    and abs(o.observation_timestamp - fixing.observation_timestamp)
                    <= max_substitution_age
                ]
                if not sub_cands:
                    raise MissingHistoricalWeightError(
                        "No authorised available replacement fixing is within the displacement bound."
                    )
                chosen = min(
                    sub_cands,
                    key=lambda o: (
                        abs(o.observation_timestamp - fixing.observation_timestamp),
                        o.observation_id,
                    ),
                )
                results.append(
                    ResolvedFixing(
                        fixing, FixingStatus.SUBSTITUTED, chosen, chosen.fixing_id
                    )
                )
                continue
        # Ensure we didn't misclassify expected publication gate if expected_publication <= cutoff vs observation > cutoff
        _ = due_gate
        results.append(ResolvedFixing(fixing, status))

    return FixingScheduleResult(
        schedule,
        tuple(results),
        cutoff,
        tuple(excluded),
        tuple(dict.fromkeys(warnings)),
    )


def summarise_fixing_schedule_result(
    result: FixingScheduleResult,
) -> PartialFixingSummary:
    """Summarize any :class:`FixingScheduleResult` into Available / Due / Scheduled with contractual denominator."""
    schedule = result.schedule
    cutoff = result.as_of
    raw_weights = [decimal(f.weight) for f in schedule.fixings]
    total_frac = sum((Fraction(w) for w in raw_weights), Fraction(0))
    total_dec = sum(raw_weights, Decimal(0))

    entries: list[PartialFixingEntry] = []
    avail_count = due_count = sched_count = 0
    avail_frac = due_frac = sched_frac = Fraction(0)
    avail_dec = due_dec = sched_dec = Decimal(0)
    weighted_price_frac = Fraction(0)

    with localcontext() as ctx:
        ctx.prec = 50
        for resolved, raw_w in zip(result.results, raw_weights):
            f = resolved.fixing
            share_frac = (
                (Fraction(raw_w) / total_frac) if total_frac > 0 else Fraction(0)
            )
            share_dec = (
                Decimal(share_frac.numerator) / Decimal(share_frac.denominator)
                if f.normalised_weight is None
                else decimal(f.normalised_weight)
            )
            if resolved.observation is not None:
                state = FixingAvailabilityState.AVAILABLE
                avail_count += 1
                avail_frac += Fraction(raw_w)
                avail_dec += raw_w
                weighted_price_frac += Fraction(raw_w) * Fraction(
                    resolved.observation.value
                )
            else:
                gate = (
                    f.expected_publication_timestamp
                    if f.expected_publication_timestamp is not None
                    else f.observation_timestamp
                )
                if gate > cutoff:
                    state = FixingAvailabilityState.SCHEDULED
                    sched_count += 1
                    sched_frac += Fraction(raw_w)
                    sched_dec += raw_w
                else:
                    state = FixingAvailabilityState.DUE_AWAITING_DATA
                    due_count += 1
                    due_frac += Fraction(raw_w)
                    due_dec += raw_w
            entries.append(
                PartialFixingEntry(
                    fixing=f,
                    state=state,
                    status=resolved.status,
                    normalised_weight=share_dec,
                    observation=resolved.observation,
                    substituted_from=resolved.substituted_from,
                )
            )

        def _dec_ratio(num: Fraction, den: Fraction) -> Decimal:
            if den == 0:
                return Decimal(0)
            ratio = num / den
            return Decimal(ratio.numerator) / Decimal(ratio.denominator)

        fixed_share = _dec_ratio(avail_frac, total_frac)
        due_share = _dec_ratio(due_frac, total_frac)
        sched_share = _dec_ratio(sched_frac, total_frac)
        out_share = _dec_ratio(due_frac + sched_frac, total_frac)
        fixed_contrib = (
            _dec_ratio(weighted_price_frac, total_frac)
            if avail_count > 0
            else Decimal(0)
        )
        interim_avg = (
            _dec_ratio(weighted_price_frac, avail_frac) if avail_frac > 0 else None
        )

    return PartialFixingSummary(
        schedule_id=schedule.schedule_id,
        benchmark_id=schedule.benchmark_id,
        as_of=cutoff,
        entries=tuple(entries),
        total_count=len(entries),
        available_count=avail_count,
        due_count=due_count,
        scheduled_count=sched_count,
        total_weight=total_dec,
        available_weight=avail_dec,
        due_weight=due_dec,
        scheduled_weight=sched_dec,
        fixed_weight_share=fixed_share,
        due_weight_share=due_share,
        scheduled_weight_share=sched_share,
        outstanding_weight_share=out_share,
        fixed_weighted_contribution=fixed_contrib,
        interim_average_of_available=interim_avg,
        warnings=result.warnings,
    )


def partition_fixing_schedule_as_of(
    schedule: FixingSchedule,
    provider: Any = None,
    *,
    as_of: Any,
    period: PricingPeriod | None = None,
    availability: str = "later",
    allow_preliminary: bool = False,
    accept_corrections: bool = True,
    missing_policy: str = "pending",
    source_priority: tuple[str, ...] = (),
    authorised_substitution: bool = False,
    max_substitution_age: timedelta | None = None,
    fallback_benchmark_id: str | None = None,
    allow_series_matching: bool = False,
) -> PartialFixingSummary:
    """Partition ``schedule`` at ``as_of`` into Available / Due, awaiting data / Scheduled states."""
    result = get_period_observation_schedule_as_of(
        schedule,
        provider,
        period,
        as_of,
        availability=availability,
        allow_preliminary=allow_preliminary,
        accept_corrections=accept_corrections,
        missing_policy=missing_policy,
        source_priority=source_priority,
        authorised_substitution=authorised_substitution,
        max_substitution_age=max_substitution_age,
        fallback_benchmark_id=fallback_benchmark_id,
        allow_series_matching=allow_series_matching,
    )
    return summarise_fixing_schedule_result(result)


def generate_settlement_fixing_schedule(
    month_or_period: PricingPeriod | YearMonth | DateRange,
    *,
    calendar: Any,
    benchmark_id: str,
    settlement_time: time = time(16, 30),
    timezone: str = "UTC",
    period_end_only: bool = False,
    **options,
) -> FixingSchedule:
    """Build an exchange settlement-price fixing schedule (every trading day or period-end only)."""
    freq = "period_end" if period_end_only else "settlement"
    return generate_monthly_fixing_schedule(
        month_or_period,
        frequency=freq,
        benchmark_id=benchmark_id,
        calendar=calendar,
        local_time=settlement_time,
        timezone=timezone,
        **options,
    )


def generate_arithmetic_average_schedule(
    month_or_period: PricingPeriod | YearMonth | DateRange,
    *,
    frequency: str = "daily",
    **options,
) -> FixingSchedule:
    """Build an equally weighted arithmetic average schedule preserving contractual weights."""
    options.setdefault("weighting_basis", FixingWeightingBasis.EQUAL)
    return generate_monthly_fixing_schedule(
        month_or_period, frequency=frequency, **options
    )


def generate_weighted_average_schedule(
    month_or_period: PricingPeriod | YearMonth | DateRange,
    *,
    weights: Any = None,
    weighting_basis: FixingWeightingBasis | str = FixingWeightingBasis.EXPLICIT,
    frequency: str = "daily",
    **options,
) -> FixingSchedule:
    """Build a weighted averaging schedule (day-count, volume, or explicit contractual weights)."""
    return generate_monthly_fixing_schedule(
        month_or_period,
        frequency=frequency,
        weighting_basis=weighting_basis,
        weights=weights,
        **options,
    )


def _fixing_date(f: ScheduledFixing) -> date:
    return f.adjusted_date or f.scheduled_date or f.observation_timestamp.value.date()


def get_historical_fixing_dates(
    schedule_or_result: FixingSchedule | FixingScheduleResult | PartialFixingSummary,
    *,
    as_of: Any = None,
) -> tuple[date, ...]:
    """Identify historical fixing dates without retrieving market prices."""
    if isinstance(schedule_or_result, PartialFixingSummary):
        return tuple(
            _fixing_date(e.fixing)
            for e in schedule_or_result.entries
            if e.state != FixingAvailabilityState.SCHEDULED
        )
    if isinstance(schedule_or_result, FixingScheduleResult):
        cutoff = instant(as_of) if as_of is not None else schedule_or_result.as_of
        return tuple(
            _fixing_date(r.fixing)
            for r in schedule_or_result.results
            if r.observation is not None or r.fixing.observation_timestamp <= cutoff
        )
    cutoff = instant(as_of) if as_of is not None else schedule_or_result.as_of
    return tuple(
        _fixing_date(f)
        for f in schedule_or_result.fixings
        if f.observation_timestamp <= cutoff
    )


def get_remaining_unfixed_fixings(
    schedule_or_result: FixingSchedule | FixingScheduleResult | PartialFixingSummary,
    *,
    as_of: Any = None,
) -> tuple[ScheduledFixing, ...]:
    """Identify remaining unfixed observations without requiring price retrieval."""
    if isinstance(schedule_or_result, PartialFixingSummary):
        return tuple(
            e.fixing
            for e in schedule_or_result.entries
            if e.state != FixingAvailabilityState.AVAILABLE
        )
    if isinstance(schedule_or_result, FixingScheduleResult):
        return tuple(
            r.fixing for r in schedule_or_result.results if r.observation is None
        )
    cutoff = instant(as_of) if as_of is not None else schedule_or_result.as_of
    return tuple(
        f for f in schedule_or_result.fixings if f.observation_timestamp > cutoff
    )


def get_remaining_fixing_dates(
    schedule_or_result: FixingSchedule | FixingScheduleResult | PartialFixingSummary,
    *,
    as_of: Any = None,
) -> tuple[date, ...]:
    """Identify remaining unfixed fixing dates (e.g. remaining 7 of 22 on an Asian option)."""
    return tuple(
        _fixing_date(f)
        for f in get_remaining_unfixed_fixings(schedule_or_result, as_of=as_of)
    )


def get_elapsed_pricing_observations(
    schedule: FixingSchedule, reference: Any
) -> tuple[ScheduledFixing, ...]:
    ref = instant(reference)
    return tuple(f for f in schedule.fixings if f.observation_timestamp < ref)


def get_remaining_pricing_observations(
    schedule: FixingSchedule, reference: Any
) -> tuple[ScheduledFixing, ...]:
    ref = instant(reference)
    return tuple(f for f in schedule.fixings if f.observation_timestamp >= ref)


def get_known_pricing_observations(
    result: FixingScheduleResult,
) -> tuple[ResolvedFixing, ...]:
    return tuple(r for r in result.results if r.observation is not None)


__all__ = (
    "FixingSchedule",
    "FixingScheduleResult",
    "InMemoryPricingObservationProvider",
    "LegacyPricingObservationProviderAdapter",
    "PartialFixingEntry",
    "PartialFixingSummary",
    "PriceReference",
    "PricingObservation",
    "ResolvedFixing",
    "ScheduledFixing",
    "generate_arithmetic_average_schedule",
    "generate_fixing_schedule",
    "generate_monthly_fixing_schedule",
    "generate_settlement_fixing_schedule",
    "generate_weighted_average_schedule",
    "get_elapsed_pricing_observations",
    "get_historical_fixing_dates",
    "get_known_pricing_observations",
    "get_period_observation_schedule_as_of",
    "get_remaining_fixing_dates",
    "get_remaining_pricing_observations",
    "get_remaining_unfixed_fixings",
    "observation_availability",
    "partition_fixing_schedule_as_of",
    "summarise_fixing_schedule_result",
)
