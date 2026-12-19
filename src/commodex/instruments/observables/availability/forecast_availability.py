"""Forecast-specific point-in-time availability tracking (Section 36).

Forecast availability is governed by ``forecast_issued_at`` (when the forecast
was released), never by the future target timestamp being forecast, and never
equates a forecast with a realised observation.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from .types import (
    AccessStatus,
    AvailabilityRecord,
    AvailabilityStatus,
    _non_negative_timedelta,
    _opt_utc,
    _req_utc,
    _timedelta_to_seconds_decimal,
)

__all__ = (
    "ForecastAvailabilityRecord",
    "ForecastAvailabilityAssessment",
    "is_forecast_available_as_of",
    "assess_forecast_availability",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ForecastAvailabilityRecord:
    """Immutable availability metadata for an externally supplied forecast."""

    forecast_id: str
    observable_reference: str
    forecast_issued_at: datetime | None
    forecast_target_at: datetime
    available_at: datetime | None = None
    access_status: AccessStatus | str = AccessStatus.ACCESSIBLE
    provider_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "forecast_id", _text(self.forecast_id, "forecast_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        object.__setattr__(self, "forecast_issued_at", _opt_utc(self.forecast_issued_at, "forecast_issued_at"))
        object.__setattr__(self, "forecast_target_at", _req_utc(self.forecast_target_at, "forecast_target_at"))
        object.__setattr__(self, "available_at", _opt_utc(self.available_at, "available_at"))
        acc = (
            self.access_status
            if isinstance(self.access_status, AccessStatus)
            else AccessStatus(str(self.access_status))
        )
        object.__setattr__(self, "access_status", acc)

    @property
    def effective_release_time(self) -> datetime | None:
        return self.available_at or self.forecast_issued_at

    def to_availability_record(self) -> AvailabilityRecord:
        return AvailabilityRecord(
            observation_id=self.forecast_id,
            observable_reference=self.observable_reference,
            published_at=self.forecast_issued_at,
            available_at=self.effective_release_time,
            access_status=self.access_status,
            is_forecast=True,
            forecast_issued_at=self.forecast_issued_at,
            forecast_target_at=self.forecast_target_at,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ForecastAvailabilityAssessment:
    """Point-in-time availability and lead-time evaluation for a forecast."""

    forecast_id: str
    as_of: datetime
    release_time: datetime | None
    target_time: datetime
    status: AvailabilityStatus
    is_available: bool
    is_stale_forecast: bool
    issue_age: timedelta | None
    lead_time_to_target: timedelta
    lead_time_hours: Decimal
    is_realised: bool = False


def is_forecast_available_as_of(
    forecast: ForecastAvailabilityRecord,
    *,
    as_of: datetime | UTCTimestamp,
) -> bool:
    """Return True strictly when ``forecast`` was issued/available on or before ``as_of`` and is accessible."""
    if not isinstance(forecast, ForecastAvailabilityRecord):
        raise TypeError("forecast must be a ForecastAvailabilityRecord")
    eval_ts = _req_utc(as_of, "as_of")
    if forecast.access_status is not AccessStatus.ACCESSIBLE:
        return False
    release = forecast.effective_release_time
    if release is None:
        return False
    return release <= eval_ts


def assess_forecast_availability(
    forecast: ForecastAvailabilityRecord,
    *,
    as_of: datetime | UTCTimestamp,
    max_issue_age: timedelta | None = None,
) -> ForecastAvailabilityAssessment:
    """Evaluate point-in-time forecast availability, issue age, and lead time to target."""
    if not isinstance(forecast, ForecastAvailabilityRecord):
        raise TypeError("forecast must be a ForecastAvailabilityRecord")
    eval_ts = _req_utc(as_of, "as_of")
    max_age = _non_negative_timedelta(max_issue_age, "max_issue_age") if max_issue_age is not None else None

    release = forecast.effective_release_time
    lead = forecast.forecast_target_at - eval_ts
    lead_hours = _timedelta_to_seconds_decimal(lead) / Decimal("3600")

    if forecast.access_status in (AccessStatus.WITHHELD, AccessStatus.RESTRICTED, AccessStatus.EMBARGOED):
        return ForecastAvailabilityAssessment(
            forecast_id=forecast.forecast_id,
            as_of=eval_ts,
            release_time=release,
            target_time=forecast.forecast_target_at,
            status=AvailabilityStatus.WITHHELD,
            is_available=False,
            is_stale_forecast=False,
            issue_age=None,
            lead_time_to_target=lead,
            lead_time_hours=lead_hours,
        )

    if release is None:
        return ForecastAvailabilityAssessment(
            forecast_id=forecast.forecast_id,
            as_of=eval_ts,
            release_time=None,
            target_time=forecast.forecast_target_at,
            status=AvailabilityStatus.UNCERTAIN,
            is_available=False,
            is_stale_forecast=False,
            issue_age=None,
            lead_time_to_target=lead,
            lead_time_hours=lead_hours,
        )

    if release > eval_ts:
        return ForecastAvailabilityAssessment(
            forecast_id=forecast.forecast_id,
            as_of=eval_ts,
            release_time=release,
            target_time=forecast.forecast_target_at,
            status=AvailabilityStatus.PENDING,
            is_available=False,
            is_stale_forecast=False,
            issue_age=None,
            lead_time_to_target=lead,
            lead_time_hours=lead_hours,
        )

    age = eval_ts - release
    stale = max_age is not None and age > max_age
    return ForecastAvailabilityAssessment(
        forecast_id=forecast.forecast_id,
        as_of=eval_ts,
        release_time=release,
        target_time=forecast.forecast_target_at,
        status=AvailabilityStatus.AVAILABLE,
        is_available=True,
        is_stale_forecast=stale,
        issue_age=age,
        lead_time_to_target=lead,
        lead_time_hours=lead_hours,
    )
