"""Contractual exercise style and exercise method conventions."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, time
from decimal import Decimal

from .enums import ExerciseMethod, ExerciseStyle

__all__ = [
    "ExerciseStyleConvention",
    "ExerciseWindow",
    "american_exercise",
    "bermudan_exercise",
    "european_exercise",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _exact_date(value: object, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact date")
    return value


def _exact_time(value: object, name: str) -> time:
    if type(value) is not time:
        raise TypeError(f"{name} must be an exact datetime.time")
    if value.tzinfo is not None:
        raise ValueError(f"{name} must be a naive wall-clock time; supply timezone separately")
    return value


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, (int, str)):
        result = Decimal(value)
    else:
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


@dataclass(frozen=True, slots=True)
class ExerciseWindow:
    """Permitted exercise window or daily exercise cut-off window."""

    start_date: date | None = None
    end_date: date | None = None
    anchor_reference: str | None = None
    cutoff_time: time | None = None
    timezone: str | None = None
    calendar_id: str | None = None

    def __post_init__(self) -> None:
        if self.start_date is not None:
            _exact_date(self.start_date, "start_date")
        if self.end_date is not None:
            _exact_date(self.end_date, "end_date")
        if (
            self.start_date is not None
            and self.end_date is not None
            and self.start_date > self.end_date
        ):
            raise ValueError("ExerciseWindow.start_date must be <= end_date")
        if self.cutoff_time is not None:
            _exact_time(self.cutoff_time, "cutoff_time")
        object.__setattr__(
            self, "anchor_reference", _opt_text(self.anchor_reference, "anchor_reference")
        )
        object.__setattr__(self, "timezone", _opt_text(self.timezone, "timezone"))
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))

    def contains_date(self, candidate: date) -> bool:
        """Check whether ``candidate`` falls within explicit window bounds."""
        d = _exact_date(candidate, "candidate")
        if self.start_date is not None and d < self.start_date:
            return False
        if self.end_date is not None and d > self.end_date:
            return False
        return True


@dataclass(frozen=True, slots=True)
class ExerciseStyleConvention:
    """Reusable specification of option exercise style (American, European, Bermudan)
    and exercise trigger method (manual, automatic, conditional).
    """

    style: ExerciseStyle
    method: ExerciseMethod = ExerciseMethod.MANUAL
    exercise_dates: tuple[date, ...] = ()
    exercise_schedule_reference: str | None = None
    exercise_window: ExerciseWindow | None = None
    automatic_exercise_threshold: Decimal | None = None
    condition_reference: str | None = None
    partial_exercise_permitted: bool = False
    minimum_exercise_multiple: Decimal | None = None
    cutoff_time: time | None = None
    timezone: str | None = None
    calendar_id: str | None = None
    allows_abandonment: bool = True
    notes: str = ""

    def __post_init__(self) -> None:
        style = ExerciseStyle(self.style)
        method = ExerciseMethod(self.method)

        dates = tuple(sorted({_exact_date(d, "exercise_dates[]") for d in self.exercise_dates}))
        if self.exercise_window is not None and not isinstance(
            self.exercise_window, ExerciseWindow
        ):
            raise TypeError("exercise_window must be an ExerciseWindow")
        if self.automatic_exercise_threshold is not None:
            thresh = _decimal(self.automatic_exercise_threshold, "automatic_exercise_threshold")
            if thresh < 0:
                raise ValueError("automatic_exercise_threshold must be non-negative")
            object.__setattr__(self, "automatic_exercise_threshold", thresh)
        if self.minimum_exercise_multiple is not None:
            mult = _decimal(self.minimum_exercise_multiple, "minimum_exercise_multiple")
            if mult <= 0:
                raise ValueError("minimum_exercise_multiple must be positive")
            object.__setattr__(self, "minimum_exercise_multiple", mult)
        if self.cutoff_time is not None:
            _exact_time(self.cutoff_time, "cutoff_time")
        if type(self.partial_exercise_permitted) is not bool:
            raise TypeError("partial_exercise_permitted must be bool")
        if type(self.allows_abandonment) is not bool:
            raise TypeError("allows_abandonment must be bool")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "style", style)
        object.__setattr__(self, "method", method)
        object.__setattr__(self, "exercise_dates", dates)
        object.__setattr__(
            self,
            "exercise_schedule_reference",
            _opt_text(self.exercise_schedule_reference, "exercise_schedule_reference"),
        )
        object.__setattr__(
            self, "condition_reference", _opt_text(self.condition_reference, "condition_reference")
        )
        object.__setattr__(self, "timezone", _opt_text(self.timezone, "timezone"))
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))

    def is_eligible_exercise_date(self, candidate: date) -> bool:
        """Evaluate contractual eligibility of ``candidate`` against explicit dates/window."""
        d = _exact_date(candidate, "candidate")
        if self.style is ExerciseStyle.AMERICAN:
            if self.exercise_window is not None:
                return self.exercise_window.contains_date(d)
            return True
        if self.style in (ExerciseStyle.EUROPEAN, ExerciseStyle.BERMUDAN):
            if self.exercise_dates:
                return d in self.exercise_dates
            if self.exercise_window is not None:
                return self.exercise_window.contains_date(d)
            return False
        if self.exercise_dates:
            return d in self.exercise_dates
        if self.exercise_window is not None:
            return self.exercise_window.contains_date(d)
        return True


def european_exercise(
    *,
    method: ExerciseMethod = ExerciseMethod.AUTOMATIC,
    expiry_date: date | None = None,
    cutoff_time: time | None = None,
    timezone: str | None = None,
    calendar_id: str | None = None,
    automatic_exercise_threshold: Decimal | None = None,
    allows_abandonment: bool = True,
) -> ExerciseStyleConvention:
    """Convenience builder for European exercise conventions."""
    return ExerciseStyleConvention(
        style=ExerciseStyle.EUROPEAN,
        method=method,
        exercise_dates=(expiry_date,) if expiry_date is not None else (),
        cutoff_time=cutoff_time,
        timezone=timezone,
        calendar_id=calendar_id,
        automatic_exercise_threshold=automatic_exercise_threshold,
        allows_abandonment=allows_abandonment,
    )


def american_exercise(
    *,
    method: ExerciseMethod = ExerciseMethod.MANUAL,
    start_date: date | None = None,
    end_date: date | None = None,
    cutoff_time: time | None = None,
    timezone: str | None = None,
    calendar_id: str | None = None,
    partial_exercise_permitted: bool = False,
) -> ExerciseStyleConvention:
    """Convenience builder for American exercise conventions."""
    window = (
        ExerciseWindow(
            start_date=start_date,
            end_date=end_date,
            cutoff_time=cutoff_time,
            timezone=timezone,
            calendar_id=calendar_id,
        )
        if any(v is not None for v in (start_date, end_date, cutoff_time, timezone, calendar_id))
        else None
    )
    return ExerciseStyleConvention(
        style=ExerciseStyle.AMERICAN,
        method=method,
        exercise_window=window,
        cutoff_time=cutoff_time,
        timezone=timezone,
        calendar_id=calendar_id,
        partial_exercise_permitted=partial_exercise_permitted,
    )


def bermudan_exercise(
    exercise_dates: Iterable[date] = (),
    *,
    exercise_schedule_reference: str | None = None,
    method: ExerciseMethod = ExerciseMethod.MANUAL,
    cutoff_time: time | None = None,
    timezone: str | None = None,
    calendar_id: str | None = None,
) -> ExerciseStyleConvention:
    """Convenience builder for Bermudan exercise conventions."""
    return ExerciseStyleConvention(
        style=ExerciseStyle.BERMUDAN,
        method=method,
        exercise_dates=tuple(exercise_dates),
        exercise_schedule_reference=exercise_schedule_reference,
        cutoff_time=cutoff_time,
        timezone=timezone,
        calendar_id=calendar_id,
    )
