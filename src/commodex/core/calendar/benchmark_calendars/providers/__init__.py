"""Independent PRA assessment series calendars keyed by (provider_id, series_id)."""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field as field
from dataclasses import replace as replace
from datetime import date, time, timedelta
from threading import RLock
from typing import Any

from ...business_days import BusinessDayCalendar, is_business_day
from ...enums import VerificationStatus
from ...exchanges.registry import MissingMarketCalendarError
from ...timezones import get_timezone
from ...types import CalendarProvenance, UTCTimestamp
from ..publication_schedules import expected_publication_timestamp

_SUPPORTED_DEFAULT_PROVIDERS = ("PLATTS", "ARGUS", "ICIS", "FASTMARKETS")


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
    publication_lag: timedelta = timedelta()
    holidays: frozenset[date] = frozenset()
    calendar_id: str | None = None
    correction_policy: str = "accept_with_audit"
    fallback_series_id: str | None = None
    description: str = ""
    verification_status: VerificationStatus = VerificationStatus.SYNTHETIC
    effective_from: date = date(1900, 1, 1)
    effective_to: date | None = None
    provenance: CalendarProvenance | None = None

    def __post_init__(self) -> None:
        for attr in ("provider_id", "series_id", "benchmark_id"):
            val = getattr(self, attr)
            if type(val) is not str or not val.strip():
                raise ValueError(
                    f"AssessmentSeriesSpec.{attr} must be a non-empty string."
                )
        object.__setattr__(self, "provider_id", self.provider_id.strip().upper())
        object.__setattr__(self, "series_id", self.series_id.strip().upper())
        get_timezone(self.timezone)
        if (
            type(self.local_publication_time) is not time
            or self.local_publication_time.tzinfo is not None
        ):
            raise TypeError(
                "local_publication_time must be a timezone-naive datetime.time."
            )
        wds = tuple(sorted(set(self.publication_weekdays)))
        if not wds or any(type(d) is not int or not 0 <= d <= 6 for d in wds):
            raise ValueError("publication_weekdays must contain integers in 0..6.")
        object.__setattr__(self, "publication_weekdays", wds)
        if type(self.publication_lag_days) is not int or self.publication_lag_days < 0:
            raise ValueError("publication_lag_days must be non-negative int.")
        if (
            not isinstance(self.publication_lag, timedelta)
            or self.publication_lag < timedelta()
        ):
            raise ValueError("publication_lag must be non-negative timedelta.")
        hols = frozenset(self.holidays)
        if any(type(d) is not date for d in hols):
            raise TypeError("holidays must contain exact datetime.date items.")
        object.__setattr__(self, "holidays", hols)
        object.__setattr__(
            self,
            "verification_status",
            VerificationStatus.from_wire(self.verification_status),
        )
        if type(self.effective_from) is not date:
            raise TypeError("effective_from must be exact datetime.date.")
        if self.effective_to is not None and (
            type(self.effective_to) is not date
            or self.effective_to <= self.effective_from
        ):
            raise ValueError("effective_to must follow effective_from.")

    def to_calendar(
        self, *, additional_holidays: frozenset[date] = frozenset()
    ) -> BusinessDayCalendar:
        """Build a concrete :class:`BusinessDayCalendar` honoring series weekdays and holidays."""
        mask = tuple(d in self.publication_weekdays for d in range(7))
        return BusinessDayCalendar(
            weekmask=mask,
            holidays=self.holidays | frozenset(additional_holidays),
        )

    def is_publication_day(
        self, day: date, *, calendar: Any = None, as_of: UTCTimestamp | None = None
    ) -> bool:
        if calendar is not None:
            return bool(is_business_day(day, calendar, as_of=as_of))
        return (day.weekday() in self.publication_weekdays) and (
            day not in self.holidays
        )

    def expected_publication_timestamp(
        self,
        reference_date: date,
        *,
        calendar: Any = None,
        as_of: UTCTimestamp | None = None,
    ) -> UTCTimestamp:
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


def _default_pra_series() -> tuple[AssessmentSeriesSpec, ...]:
    """Synthetic reference PRA series illustrating provider + series-level schedule diversity."""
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
        if load_defaults:
            for item in _default_pra_series():
                self.register(item, overwrite=True)

    def register(
        self, spec: AssessmentSeriesSpec, *, overwrite: bool = False
    ) -> AssessmentSeriesSpec:
        if not isinstance(spec, AssessmentSeriesSpec):
            raise TypeError("Expected AssessmentSeriesSpec.")
        with self._lock:
            key = (spec.provider_id, spec.series_id)
            if not overwrite and key in self._by_series:
                raise ValueError(f"Duplicate assessment series registration {key}.")
            self._by_series[key] = spec
            self._by_id_only[spec.series_id] = spec
            return spec

    def get(
        self,
        series_id: str,
        *,
        provider_id: str | None = None,
        on_date: date | None = None,
    ) -> AssessmentSeriesSpec:
        if type(series_id) is not str or not series_id.strip():
            raise MissingMarketCalendarError("series_id must be a non-empty string.")
        sid = series_id.strip().upper()
        with self._lock:
            if provider_id is not None:
                pid = provider_id.strip().upper()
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
        pid = provider_id.strip().upper()
        with self._lock:
            return tuple(
                spec
                for (prov, _), spec in sorted(self._by_series.items())
                if prov == pid
            )

    def list_all(self) -> tuple[AssessmentSeriesSpec, ...]:
        with self._lock:
            return tuple(self._by_series[k] for k in sorted(self._by_series))


_DEFAULT_ASSESSMENT_REGISTRY: AssessmentSeriesRegistry | None = None
_DEFAULT_ASSESSMENT_LOCK = RLock()


def default_assessment_series_registry() -> AssessmentSeriesRegistry:
    global _DEFAULT_ASSESSMENT_REGISTRY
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
