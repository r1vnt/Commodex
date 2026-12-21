"""Independent PRA assessment series calendars keyed by (provider_id, series_id)."""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field as field
from dataclasses import replace as replace
from datetime import date, time, timedelta
from functools import lru_cache
from threading import RLock
from typing import Any

from ...business_days import BusinessDayCalendar, is_business_day
from ...enums import VerificationStatus
from ...exchanges.registry import MissingMarketCalendarError
from ...timezones import get_timezone
from ...types import CalendarProvenance, UTCTimestamp
from ..publication_schedules import expected_publication_timestamp

_SUPPORTED_DEFAULT_PROVIDERS = ("PLATTS", "ARGUS", "ICIS", "FASTMARKETS")
# Reusable zero-duration constant to avoid per-instance timedelta() allocations.
_ZERO_TIMEDELTA = timedelta(0)

Weekmask = tuple[bool, bool, bool, bool, bool, bool, bool]
@dataclass(frozen=True, slots=True)
class AssessmentSeriesSpec:
    """Publication calendar specification for an individual PRA series (not merely provider-wide)."""

    provider_id: str
    series_id: str
    benchmark_id: str
    timezone: str
    local_publication_time: time
    publication_weekdays: tuple[int, ...] = (0, 1, 2, 3, 4)
    publication_lag_days: int = 0
    publication_lag: timedelta = _ZERO_TIMEDELTA
    holidays: frozenset[date] = frozenset()
    calendar_id: str | None = None
    correction_policy: str = "accept_with_audit"
    fallback_series_id: str | None = None
    description: str = ""
    verification_status: VerificationStatus = VerificationStatus.SYNTHETIC
    effective_from: date = date(1900, 1, 1)
    effective_to: date | None = None
    provenance: CalendarProvenance | None = None

    # Internal derived slots: excluded from init/repr/compare/hash so dataclasses.replace()
    # automatically resets and recomputes them when any field changes.
    _weekmask: Weekmask = field(init=False, repr=False, compare=False, hash=False)
    _base_calendar: BusinessDayCalendar | None = field(default=None, init=False, repr=False, compare=False, hash=False)

    def __post_init__(self) -> None:
        # Direct attribute validation avoids dynamic getattr() overhead.
        if type(self.provider_id) is not str or not self.provider_id.strip():
            raise ValueError("AssessmentSeriesSpec.provider_id must be a non-empty string.")
        if type(self.series_id) is not str or not self.series_id.strip():
            raise ValueError("AssessmentSeriesSpec.series_id must be a non-empty string.")
        if type(self.benchmark_id) is not str or not self.benchmark_id.strip():
            raise ValueError("AssessmentSeriesSpec.benchmark_id must be a non-empty string.")

        object.__setattr__(self, "provider_id", self.provider_id.strip().upper())
        object.__setattr__(self, "series_id", self.series_id.strip().upper())

        # Validate timezone identifier eagerly at construction time.
        get_timezone(self.timezone)

        if (type(self.local_publication_time) is not time or self.local_publication_time.tzinfo is not None):
            raise TypeError("local_publication_time must be a timezone-naive datetime.time.")

        # Normalise publication_weekdays to a sorted, deduplicated tuple of ints in 0..6.
        wd_set = set(self.publication_weekdays)
        if not wd_set or any(type(d) is not int or not 0 <= d <= 6 for d in wd_set):
            raise ValueError("publication_weekdays must contain integers in 0..6.")
        wds = tuple(sorted(wd_set))
        object.__setattr__(self, "publication_weekdays", wds)

        # Precompute a 7-bool Mon-Sun mask for O(1) weekday lookups and fast calendar builds.
        mask: Weekmask = tuple(d in wd_set for d in range(7))  # type: ignore[assignment]
        object.__setattr__(self, "_weekmask", mask)

        if type(self.publication_lag_days) is not int or self.publication_lag_days < 0:
            raise ValueError("publication_lag_days must be non-negative int.")
        if (not isinstance(self.publication_lag, timedelta) or self.publication_lag < _ZERO_TIMEDELTA):
            raise ValueError("publication_lag must be non-negative timedelta.")

        # Avoid copying if holidays is already a frozenset.
        hols = (self.holidays if type(self.holidays) is frozenset else frozenset(self.holidays))
        if any(type(d) is not date for d in hols):
            raise TypeError("holidays must contain exact datetime.date items.")
        object.__setattr__(self, "holidays", hols)
        object.__setattr__(self, "verification_status", VerificationStatus.from_wire(self.verification_status),)

        if type(self.effective_from) is not date:
            raise TypeError("effective_from must be exact datetime.date.")
        if self.effective_to is not None and (type(self.effective_to) is not date or self.effective_to <= self.effective_from):
            raise ValueError("effective_to must follow effective_from.")

    def to_calendar(
        self, *, additional_holidays: frozenset[date] = frozenset()
    ) -> BusinessDayCalendar:
        """Build a concrete :class:`BusinessDayCalendar` honouring series weekdays and holidays."""
        # Fast path: lazily construct and cache the base calendar when no extra holidays are passed.
        if not additional_holidays:
            cal = self._base_calendar
            if cal is None:
                cal = BusinessDayCalendar(
                    weekmask=self._weekmask,
                    holidays=self.holidays,
                )
                object.__setattr__(self, "_base_calendar", cal)
            return cal

        extra = (
            additional_holidays
            if type(additional_holidays) is frozenset
            else frozenset(additional_holidays)
        )
        return BusinessDayCalendar(
            weekmask=self._weekmask,
            holidays=self.holidays | extra,
        )

    def is_publication_day(
        self, day: date, *, calendar: Any = None, as_of: UTCTimestamp | None = None
    ) -> bool:
        """Return True if *day* is a valid publication day for this series."""
        if calendar is not None:
            return bool(is_business_day(day, calendar, as_of=as_of))
        # O(1) direct index into _weekmask + O(1) frozenset membership test.
        return self._weekmask[day.weekday()] and (day not in self.holidays)

    def expected_publication_timestamp(
        self,
        reference_date: date,
        *,
        calendar: Any = None,
        as_of: UTCTimestamp | None = None,
    ) -> UTCTimestamp:
        """Compute the expected UTC publication timestamp for *reference_date*."""
        # Reuses the cached base calendar instead of rebuilding one on every call.
        cal = calendar if calendar is not None else self.to_calendar()
        return expected_publication_timestamp(
            reference_date,
            local_publication_time=self.local_publication_time,
            timezone=self.timezone,
            publication_lag_days=self.publication_lag_days,
            publication_lag=self.publication_lag,
            calendar=cal,
            as_of=as_of,
        )


@lru_cache(maxsize=1)
def _default_pra_series() -> tuple[AssessmentSeriesSpec, ...]:
    """Synthetic reference PRA series illustrating provider + series-level schedule diversity."""
    # Cached because AssessmentSeriesSpec is immutable; avoids re-validating defaults
    # when multiple registries are created (e.g., across unit tests).
    return (
        AssessmentSeriesSpec(
            provider_id="PLATTS",
            series_id="PLATTS.DATED_BRENT",
            benchmark_id="PLATTS.PCAAS00",
            timezone="Europe/London",
            local_publication_time=time(16, 30),
            publication_weekdays=(0, 1, 2, 3, 4),
            publication_lag_days=0,
            calendar_id="PRA.PLATTS.LONDON",
            description="Synthetic Platts London afternoon oil assessment convention.",
        ),
        AssessmentSeriesSpec(
            provider_id="PLATTS",
            series_id="PLATTS.JKM_DES",
            benchmark_id="PLATTS.AAOVQ00",
            timezone="Asia/Singapore",
            local_publication_time=time(16, 30),
            publication_weekdays=(0, 1, 2, 3, 4),
            publication_lag_days=0,
            calendar_id="PRA.PLATTS.SINGAPORE",
            description="Synthetic Platts Singapore LNG assessment convention (distinct TZ/holiday schedule).",
        ),
        AssessmentSeriesSpec(
            provider_id="ARGUS",
            series_id="ARGUS.TTF_DA",
            benchmark_id="ARGUS.PA001234",
            timezone="Europe/London",
            local_publication_time=time(18, 0),
            publication_weekdays=(0, 1, 2, 3, 4),
            publication_lag_days=0,
            calendar_id="PRA.ARGUS.EUROPEAN_GAS",
            description="Synthetic Argus European gas daily assessment convention.",
        ),
        AssessmentSeriesSpec(
            provider_id="ARGUS",
            series_id="ARGUS.FREIGHT_WEEKLY",
            benchmark_id="ARGUS.FR0001",
            timezone="Europe/London",
            local_publication_time=time(17, 30),
            publication_weekdays=(4,),  # Friday weekly publication only
            publication_lag_days=0,
            calendar_id="PRA.ARGUS.FREIGHT",
            description="Synthetic Argus Friday-only freight series convention.",
        ),
        AssessmentSeriesSpec(
            provider_id="ICIS",
            series_id="ICIS.TTF_HEREN",
            benchmark_id="ICIS.TTF.DA",
            timezone="Europe/London",
            local_publication_time=time(17, 0),
            publication_weekdays=(0, 1, 2, 3, 4),
            publication_lag_days=0,
            calendar_id="PRA.ICIS.HEREN",
            description="Synthetic ICIS Heren natural gas closing assessment convention.",
        ),
        AssessmentSeriesSpec(
            provider_id="FASTMARKETS",
            series_id="FASTMARKETS.LITHIUM_WEEKLY",
            benchmark_id="FASTMARKETS.MB_LI_0029",
            timezone="Europe/London",
            local_publication_time=time(16, 0),
            publication_weekdays=(3,),  # Thursday weekly publication
            publication_lag_days=0,
            calendar_id="PRA.FASTMARKETS.METALS",
            description="Synthetic Fastmarkets Thursday battery metals assessment convention.",
        ),
    )


class AssessmentSeriesRegistry:
    """Thread-safe registry indexing PRA assessment schedules by (provider_id, series_id)."""

    def __init__(self, *, load_defaults: bool = True) -> None:
        self._lock = RLock()
        self._by_series: dict[tuple[str, str], AssessmentSeriesSpec] = {}
        self._by_id_only: dict[str, AssessmentSeriesSpec] = {}
        # Secondary index and lazily populated sorted tuple caches for O(1) reads.
        self._by_provider: dict[str, dict[str, AssessmentSeriesSpec]] = {}
        self._provider_tuple_cache: dict[str, tuple[AssessmentSeriesSpec, ...]] = {}
        self._all_tuple_cache: tuple[AssessmentSeriesSpec, ...] | None = None

        if load_defaults:
            for item in _default_pra_series():
                self.register(item, overwrite=True)

    def register(
        self, spec: AssessmentSeriesSpec, *, overwrite: bool = False
    ) -> AssessmentSeriesSpec:
        """Register an assessment series spec, invalidating affected read caches."""
        if not isinstance(spec, AssessmentSeriesSpec):
            raise TypeError("Expected AssessmentSeriesSpec.")
        key = (spec.provider_id, spec.series_id)
        with self._lock:
            if not overwrite and key in self._by_series:
                raise ValueError(f"Duplicate assessment series registration {key}.")
            self._by_series[key] = spec
            self._by_id_only[spec.series_id] = spec

            # Update per-provider index and invalidate only the affected caches.
            prov_bucket = self._by_provider.get(spec.provider_id)
            if prov_bucket is None:
                self._by_provider[spec.provider_id] = {spec.series_id: spec}
            else:
                prov_bucket[spec.series_id] = spec
            self._provider_tuple_cache.pop(spec.provider_id, None)
            self._all_tuple_cache = None
            return spec

    def get(
        self,
        series_id: str,
        *,
        provider_id: str | None = None,
        on_date: date | None = None,
    ) -> AssessmentSeriesSpec:
        """Look up a series by ID (and optional provider), optionally checking effective dates."""
        if type(series_id) is not str or not series_id.strip():
            raise MissingMarketCalendarError("series_id must be a non-empty string.")
        sid = series_id.strip().upper()
        pid = provider_id.strip().upper() if provider_id is not None else None

        # Hold the lock only for the dictionary lookup; spec itself is immutable.
        with self._lock:
            if pid is not None:
                spec = self._by_series.get((pid, sid))
            else:
                spec = self._by_id_only.get(sid)

        if spec is None:
            raise MissingMarketCalendarError(
                f"Unknown PRA assessment series {series_id!r} (provider={provider_id!r})."
            )
        if on_date is not None and not (
            spec.effective_from <= on_date
            and (spec.effective_to is None or on_date < spec.effective_to)
        ):
            raise MissingMarketCalendarError(
                f"Assessment series {series_id!r} is not effective on {on_date.isoformat()}."
            )
        return spec

    def list_provider_series(
        self, provider_id: str
    ) -> tuple[AssessmentSeriesSpec, ...]:
        """Return all registered series for *provider_id*, sorted by series_id."""
        pid = provider_id.strip().upper()
        with self._lock:
            cached = self._provider_tuple_cache.get(pid)
            if cached is not None:
                return cached
            bucket = self._by_provider.get(pid)
            if not bucket:
                return ()
            result = tuple(bucket[sid] for sid in sorted(bucket))
            self._provider_tuple_cache[pid] = result
            return result

    def list_all(self) -> tuple[AssessmentSeriesSpec, ...]:
        """Return all registered series across all providers, sorted by (provider_id, series_id)."""
        with self._lock:
            if self._all_tuple_cache is None:
                self._all_tuple_cache = tuple(
                    self._by_series[k] for k in sorted(self._by_series)
                )
            return self._all_tuple_cache


_DEFAULT_ASSESSMENT_REGISTRY: AssessmentSeriesRegistry | None = None
_DEFAULT_ASSESSMENT_LOCK = RLock()


def default_assessment_series_registry() -> AssessmentSeriesRegistry:
    """Return the process-wide default registry using double-checked locking."""
    global _DEFAULT_ASSESSMENT_REGISTRY
    # Lock-free fast path once the singleton has been initialised.
    reg = _DEFAULT_ASSESSMENT_REGISTRY
    if reg is not None:
        return reg
    with _DEFAULT_ASSESSMENT_LOCK:
        if _DEFAULT_ASSESSMENT_REGISTRY is None:
            _DEFAULT_ASSESSMENT_REGISTRY = AssessmentSeriesRegistry(load_defaults=True)
        return _DEFAULT_ASSESSMENT_REGISTRY


def register_assessment_series(
    spec: AssessmentSeriesSpec,
    *,
    registry: AssessmentSeriesRegistry | None = None,
    overwrite: bool = False,
) -> AssessmentSeriesSpec:
    reg = default_assessment_series_registry() if registry is None else registry
    return reg.register(spec, overwrite=overwrite)


def get_assessment_series(
    series_id: str,
    *,
    provider_id: str | None = None,
    on_date: date | None = None,
    registry: AssessmentSeriesRegistry | None = None,
) -> AssessmentSeriesSpec:
    reg = default_assessment_series_registry() if registry is None else registry
    return reg.get(series_id, provider_id=provider_id, on_date=on_date)


def list_provider_series(
    provider_id: str, *, registry: AssessmentSeriesRegistry | None = None
) -> tuple[AssessmentSeriesSpec, ...]:
    reg = default_assessment_series_registry() if registry is None else registry
    return reg.list_provider_series(provider_id)


def list_assessment_series(
    *, registry: AssessmentSeriesRegistry | None = None
) -> tuple[AssessmentSeriesSpec, ...]:
    reg = default_assessment_series_registry() if registry is None else registry
    return reg.list_all()


__all__ = (
    "AssessmentSeriesRegistry",
    "AssessmentSeriesSpec",
    "default_assessment_series_registry",
    "get_assessment_series",
    "list_assessment_series",
    "list_provider_series",
    "register_assessment_series",
)