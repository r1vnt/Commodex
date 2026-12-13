"""Benchmark publication timing, calendar links, and point-in-time rules."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time

from .enums import PublicationTimingType

__all__ = [
    "BenchmarkPublicationConvention",
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_time(value: object, name: str) -> time:
    if type(value) is not time:
        raise TypeError(f"{name} must be an exact datetime.time")
    if value.tzinfo is not None:
        raise ValueError(f"{name} must be a naive wall-clock time; supply timezone separately")
    return value


@dataclass(frozen=True, slots=True)
class BenchmarkPublicationConvention:
    """Contractual relationship between benchmark assessment and publication calendars."""

    assessment_calendar_id: str
    publication_calendar_id: str
    timing_type: PublicationTimingType = PublicationTimingType.SAME_DAY
    publication_lag_days: int = 0
    publication_lag_is_business_days: bool = True
    expected_publication_time: time | None = None
    timezone: str | None = None
    publishes_preliminary: bool = False
    point_in_time_eligible_only: bool = True
    late_publication_grace_hours: int | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        timing = PublicationTimingType(self.timing_type)
        if isinstance(self.publication_lag_days, bool) or not isinstance(
            self.publication_lag_days, int
        ):
            raise TypeError("publication_lag_days must be an int")
        if self.publication_lag_days < 0:
            raise ValueError("publication_lag_days must be non-negative")
        for flag_name in (
            "publication_lag_is_business_days",
            "publishes_preliminary",
            "point_in_time_eligible_only",
        ):
            if type(getattr(self, flag_name)) is not bool:
                raise TypeError(f"{flag_name} must be bool")
        if self.expected_publication_time is not None:
            _exact_time(self.expected_publication_time, "expected_publication_time")
        if self.late_publication_grace_hours is not None:
            if (
                isinstance(self.late_publication_grace_hours, bool)
                or not isinstance(self.late_publication_grace_hours, int)
            ):
                raise TypeError("late_publication_grace_hours must be an int")
            if self.late_publication_grace_hours < 0:
                raise ValueError("late_publication_grace_hours must be non-negative")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(
            self,
            "assessment_calendar_id",
            _text(self.assessment_calendar_id, "assessment_calendar_id"),
        )
        object.__setattr__(
            self,
            "publication_calendar_id",
            _text(self.publication_calendar_id, "publication_calendar_id"),
        )
        object.__setattr__(self, "timing_type", timing)
        object.__setattr__(self, "timezone", _opt_text(self.timezone, "timezone"))
