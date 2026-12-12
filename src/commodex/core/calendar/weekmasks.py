"""Seven-day working weeks, publication-aware histories and dated exceptions.

WeekMaskVersion effective windows are half-open [effective_from, effective_to).
No wall-clock 'now' is inferred. Historical lookups reject unpublished definitions
unless explicitly authorised. Version labels are opaque, never chronological.
Dated working-week overrides do NOT rewrite recurring masks. Holiday precedence
and session-amendment precedence belong to the enclosing calendar's own policy;
their records cannot be passed off as WorkingDayOverride records here.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from itertools import islice
from threading import RLock
from types import MappingProxyType

from .constants import WEEKDAY_TOKEN_TO_PYTHON
from .exceptions import (
    ConflictingOverrideError,
    DateOutOfRangeError,
    HistoricalDataUnavailableError,
)
from .types import UTCTimestamp, WeekMask

WEEKDAYS = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)
PRESETS = MappingProxyType(
    {
        "MON_FRI": WeekMask.MON_FRI,
        "SUN_THU": WeekMask.SUN_THU,
        "MON_SAT": WeekMask.MON_SAT,
        "ALL_DAYS": WeekMask.ALL_DAYS,
        "WEEKEND_ONLY": WeekMask.from_spec("0000011"),
        "ALL_CLOSED": WeekMask.from_spec("0000000"),
    }
)


def _text(value):
    if type(value) is not str or not value.strip() or len(value) > 4096:
        raise ValueError(
            "Weekmask identifiers and version pins require nonempty strings."
        )
    return value.strip()


def _date(value):
    if type(value) is not date:
        raise TypeError("Weekmask dates must be exact Gregorian dates.")
    return value


def _instant(value):
    if value is None:
        return None
    return (value if isinstance(value, UTCTimestamp) else UTCTimestamp(value)).value


def _bounded(values, maximum):
    if isinstance(values, (str, bytes, Mapping)) or not isinstance(values, Iterable):
        raise TypeError("Supply an explicit iterable of records/flags.")
    result = tuple(islice(iter(values), maximum + 1))
    if len(result) > maximum:
        raise ValueError("Weekmask input exceeds its resource limit.")
    return result


def create_weekmask(*flags, **weekdays):
    """Create from seven flags or named bools; omitted named weekdays are closed.

    create_weekmask() intentionally creates an all-closed mask. This module has
    no implicit global Monday-Friday working week.
    """
    if flags and weekdays:
        raise ValueError("Supply positional flags or named weekdays, not both.")
    if weekdays or not flags:
        if set(weekdays) - set(WEEKDAYS) or any(
            type(value) is not bool for value in weekdays.values()
        ):
            raise ValueError(
                "Named weekday settings must be recognised names with bool values."
            )
        return WeekMask(tuple(weekdays.get(name, False) for name in WEEKDAYS))
    return parse_weekmask(flags[0] if len(flags) == 1 else flags)


def parse_weekmask(value):
    if isinstance(value, WeekMaskVersion):
        return value.weekmask
    if isinstance(value, WeekMask):
        return value
    if isinstance(value, Mapping):
        if (
            len(value) != 7
            or set(value) != set(WEEKDAYS)
            or any(type(flag) is not bool for flag in value.values())
        ):
            raise ValueError(
                "Mapping masks require all seven weekday names and boolean values."
            )
        return WeekMask(tuple(value[name] for name in WEEKDAYS))
    if type(value) is str:
        if len(value) > 4096:
            raise ValueError("Weekmask text exceeds the parser resource limit.")
        alias = value.strip().upper().replace("-", "_").replace(" ", "_")
        if alias in PRESETS:
            return PRESETS[alias]
        return WeekMask.from_spec(value)
    flags = _bounded(value, 7)
    if len(flags) != 7 or any(
        type(flag) not in (bool, int) or flag not in (0, 1) for flag in flags
    ):
        raise ValueError("A mask requires exactly seven bool/0/1 flags, Monday first.")
    return WeekMask(tuple(bool(flag) for flag in flags))


def validate_weekmask(value):
    """Validate or raise; return the immutable parsed mask without requiring openings."""
    return parse_weekmask(value)


@dataclass(frozen=True, slots=True)
class WeekMaskVersion:
    weekmask_id: str
    monday: bool
    tuesday: bool
    wednesday: bool
    thursday: bool
    friday: bool
    saturday: bool
    sunday: bool
    effective_from: date
    effective_to: date | None
    published_at: datetime | None
    version: str

    def __post_init__(self):
        object.__setattr__(self, "weekmask_id", _text(self.weekmask_id))
        object.__setattr__(self, "version", _text(self.version))
        if any(type(getattr(self, day)) is not bool for day in WEEKDAYS):
            raise TypeError("Versioned weekday flags must be bools.")
        _date(self.effective_from)
        if (
            self.effective_to is not None
            and _date(self.effective_to) <= self.effective_from
        ):
            raise ValueError(
                "Weekmask effective windows must be nonempty and half-open."
            )
        object.__setattr__(self, "published_at", _instant(self.published_at))

    @property
    def weekmask(self):
        return WeekMask(tuple(getattr(self, day) for day in WEEKDAYS))


@dataclass(frozen=True, slots=True)
class WeekMaskHistory:
    records: tuple[WeekMaskVersion, ...] = ()

    def __post_init__(self):
        records = _bounded(self.records, 100000)
        if any(not isinstance(record, WeekMaskVersion) for record in records):
            raise TypeError("Weekmask histories require WeekMaskVersion records.")
        if len({(record.weekmask_id, record.version) for record in records}) != len(
            records
        ):
            raise ValueError(
                "Duplicate weekmask identity/version; historical records cannot be overwritten."
            )
        object.__setattr__(self, "records", records)


class WeekMaskRegistry:
    """Independent append-only registries with atomic registration and immutable snapshots."""

    def __init__(self):
        self._history, self._lock = WeekMaskHistory(), RLock()

    def register(self, record):
        with self._lock:
            history = WeekMaskHistory((*self._history.records, record))
            self._history = history
            return record

    def snapshot(self):
        with self._lock:
            return self._history


def _select(source, on_date, weekmask_id, version, as_of, include_unpublished):
    if type(include_unpublished) is not bool:
        raise TypeError("include_unpublished must be a bool.")
    if isinstance(source, WeekMaskRegistry):
        source = source.snapshot()
    if isinstance(source, WeekMaskVersion):
        source = WeekMaskHistory((source,))
    if not isinstance(source, WeekMaskHistory):
        source = WeekMaskHistory(source)
    day, cutoff = _date(on_date), _instant(as_of)
    identifiers = {record.weekmask_id for record in source.records}
    if weekmask_id is None:
        if len(identifiers) != 1:
            raise ValueError(
                "Supply weekmask_id when history does not contain exactly one identity."
            )
        weekmask_id = next(iter(identifiers))
    weekmask_id = _text(weekmask_id)
    if version is not None:
        version = _text(version)
    candidates = [
        record
        for record in source.records
        if record.weekmask_id == weekmask_id
        and (version is None or record.version == version)
        and record.effective_from <= day
        and (record.effective_to is None or day < record.effective_to)
        and (
            cutoff is None
            or record.published_at is not None
            and record.published_at <= cutoff
            or cutoff is not None
            and include_unpublished
            and record.published_at is None
        )
    ]
    if not candidates:
        raise HistoricalDataUnavailableError(
            "No effective weekmask version is available under the requested publication cutoff."
        )

    def rank(record):
        return record.published_at or datetime.min.replace(
            tzinfo=UTC
        ), record.effective_from

    best = max(map(rank, candidates))
    selected = [record for record in candidates if rank(record) == best]
    if len(selected) != 1:
        raise ConflictingOverrideError(
            "Equally applicable weekmask revisions require an explicit version pin."
        )
    return selected[0]


def get_weekmask(
    source, on_date, *, weekmask_id=None, version=None, return_version=False
):
    if type(return_version) is not bool:
        raise TypeError("return_version must be a bool.")
    record = _select(source, on_date, weekmask_id, version, None, False)
    return record if return_version else record.weekmask


def get_weekmask_as_of(
    source,
    on_date,
    as_of,
    *,
    weekmask_id=None,
    version=None,
    include_unpublished=False,
    return_version=False,
):
    if as_of is None:
        raise ValueError(
            "Point-in-time lookup requires an explicit aware as_of timestamp."
        )
    if type(return_version) is not bool:
        raise TypeError("return_version must be a bool.")
    record = _select(source, on_date, weekmask_id, version, as_of, include_unpublished)
    return record if return_version else record.weekmask


def _weekday(value):
    if type(value) is date:
        return value.weekday()
    if type(value) is str:
        key = value.strip().lower()
        if key in WEEKDAY_TOKEN_TO_PYTHON:
            return WEEKDAY_TOKEN_TO_PYTHON[key]
    if type(value) is not int or not 0 <= value <= 6:
        raise ValueError(
            "Weekdays require a date, recognised name or integer in 0..6, Monday first."
        )
    return value


def _coverage(mask, start, end=None):
    if isinstance(mask, WeekMaskVersion) and (
        start < mask.effective_from
        or mask.effective_to is not None
        and (start >= mask.effective_to if end is None else end > mask.effective_to)
    ):
        raise DateOutOfRangeError(
            "Weekmask version does not cover the requested date/range."
        )


def is_working_weekday(weekday, weekmask):
    if type(weekday) is date:
        _coverage(weekmask, weekday)
    return parse_weekmask(weekmask).days[_weekday(weekday)]


def is_non_working_weekday(weekday, weekmask):
    return not is_working_weekday(weekday, weekmask)


def count_working_weekdays(weekmask, start=None, end=None):
    """Nominal weekly count, or O(7) eligible date count over [start,end)."""
    mask = parse_weekmask(weekmask)
    if start is None and end is None:
        return sum(mask.days)
    start, end = _date(start), _date(end)
    if start > end:
        raise ValueError("Working-weekday ranges must be ordered.")
    _coverage(weekmask, start, end)
    weeks, tail = divmod((end - start).days, 7)
    return weeks * sum(mask.days) + sum(
        mask.days[(start.weekday() + offset) % 7] for offset in range(tail)
    )


def _masks(first, additional):
    if additional:
        if len(additional) >= 128:
            raise ValueError("Combining masks supports at most 128 operands.")
        return tuple(parse_weekmask(value) for value in (first, *additional))
    if isinstance(first, (WeekMask, WeekMaskVersion, str, Mapping)):
        return (parse_weekmask(first),)
    values = _bounded(first, 128)
    if len(values) == 7 and all(type(value) in (bool, int) for value in values):
        return (parse_weekmask(values),)
    if not values:
        raise ValueError("Combining masks requires at least one operand.")
    return tuple(parse_weekmask(value) for value in values)


def combine_weekmasks(first, *additional):
    masks = _masks(first, additional)
    return WeekMask(tuple(any(mask.days[day] for mask in masks) for day in range(7)))


def intersect_weekmasks(first, *additional):
    masks = _masks(first, additional)
    return WeekMask(tuple(all(mask.days[day] for mask in masks) for day in range(7)))


def invert_weekmask(weekmask):
    return WeekMask(tuple(not flag for flag in parse_weekmask(weekmask).days))


@dataclass(frozen=True, slots=True)
class WorkingDayOverride:
    day: date
    eligible: bool
    override_id: str
    published_at: datetime | None = None
    priority: int = 0

    def __post_init__(self):
        _date(self.day)
        if type(self.eligible) is not bool or type(self.priority) is not int:
            raise TypeError(
                "Dated override eligibility is bool and priority is integer."
            )
        object.__setattr__(self, "override_id", _text(self.override_id))
        object.__setattr__(self, "published_at", _instant(self.published_at))


@dataclass(frozen=True, slots=True)
class WeekMaskOverridePolicy:
    precedence: str = "override"
    conflicts: str = "raise"

    def __post_init__(self):
        if self.precedence not in ("override", "recurring", "reject_conflict"):
            raise ValueError("precedence must be override/recurring/reject_conflict.")
        if self.conflicts not in ("raise", "priority", "latest_publication"):
            raise ValueError("conflicts must be raise/priority/latest_publication.")


@dataclass(frozen=True, slots=True)
class WorkingDayDecision:
    day: date
    eligible: bool
    recurring_eligible: bool
    weekmask: WeekMask
    weekmask_version: str | None
    applied_overrides: tuple[str, ...]
    rejected_overrides: tuple[str, ...]
    policy: WeekMaskOverridePolicy


def apply_weekmask_override(
    weekmask, day, overrides=(), *, policy=None, as_of=None, return_details=False
):
    """Resolve dated working-week exceptions only, leaving the recurring mask intact.

    Conflicts default to rejection. Priority or publication precedence must be
    explicitly selected; tied contradictory winners always raise. Holiday and
    session amendment objects are rejected rather than given a guessed priority.
    """
    day, cutoff = _date(day), _instant(as_of)
    policy = WeekMaskOverridePolicy() if policy is None else policy
    if (
        not isinstance(policy, WeekMaskOverridePolicy)
        or type(return_details) is not bool
    ):
        raise TypeError("Expected WeekMaskOverridePolicy and a boolean return_details.")
    if (
        isinstance(weekmask, WeekMaskVersion)
        and cutoff is not None
        and (weekmask.published_at is None or weekmask.published_at > cutoff)
    ):
        raise HistoricalDataUnavailableError(
            "The supplied recurring mask was not published by as_of."
        )
    recurring = is_working_weekday(day, weekmask)
    records = (
        (overrides,)
        if isinstance(overrides, WorkingDayOverride)
        else _bounded(overrides, 100000)
    )
    if any(not isinstance(record, WorkingDayOverride) for record in records):
        raise TypeError(
            "Working-week exceptions require WorkingDayOverride; resolve other calendar layers separately."
        )
    if len({record.override_id for record in records}) != len(records):
        raise ConflictingOverrideError(
            "Duplicate dated working-week override identity."
        )
    visible = tuple(
        record
        for record in records
        if record.day == day
        and (
            cutoff is None
            or record.published_at is not None
            and record.published_at <= cutoff
        )
    )
    selected = visible
    if len({record.eligible for record in selected}) > 1:
        if policy.conflicts == "raise":
            raise ConflictingOverrideError(
                "Contradictory working-week overrides require explicit conflict precedence."
            )
        if policy.conflicts == "latest_publication" and any(
            record.published_at is None for record in selected
        ):
            raise ConflictingOverrideError(
                "Publication precedence cannot rank an unpublished override."
            )
        rank = (
            (lambda record: record.priority)
            if policy.conflicts == "priority"
            else (lambda record: record.published_at)
        )
        best = max(map(rank, selected))
        selected = tuple(record for record in selected if rank(record) == best)
        if len({record.eligible for record in selected}) > 1:
            raise ConflictingOverrideError(
                "Conflicting working-week overrides remain tied under the selected policy."
            )
    eligible = recurring
    if selected and policy.precedence != "recurring":
        eligible = selected[0].eligible
        if policy.precedence == "reject_conflict" and eligible != recurring:
            raise ConflictingOverrideError(
                "Dated override conflicts with recurring eligibility under the calendar policy."
            )
    applied = (
        ()
        if policy.precedence == "recurring"
        else tuple(sorted(record.override_id for record in selected))
    )
    rejected = tuple(
        sorted(
            record.override_id
            for record in visible
            if record.override_id not in applied
        )
    )
    result = WorkingDayDecision(
        day,
        eligible,
        recurring,
        parse_weekmask(weekmask),
        weekmask.version if isinstance(weekmask, WeekMaskVersion) else None,
        applied,
        rejected,
        policy,
    )
    return result if return_details else result.eligible


@dataclass(frozen=True, slots=True)
class WeekMaskComparison:
    before: WeekMaskVersion
    after: WeekMaskVersion
    opened_weekdays: tuple[int, ...]
    closed_weekdays: tuple[int, ...]
    effective_window_changed: bool
    publication_changed: bool


def compare_weekmask_versions(before, after):
    if not isinstance(before, WeekMaskVersion) or not isinstance(
        after, WeekMaskVersion
    ):
        raise TypeError("Weekmask comparison requires two WeekMaskVersion records.")
    a, b = before.weekmask.days, after.weekmask.days
    return WeekMaskComparison(
        before,
        after,
        tuple(day for day in range(7) if not a[day] and b[day]),
        tuple(day for day in range(7) if a[day] and not b[day]),
        (before.effective_from, before.effective_to)
        != (after.effective_from, after.effective_to),
        before.published_at != after.published_at,
    )


@dataclass(frozen=True, slots=True)
class WeekMaskCalendar:
    """Business-day protocol adapter for an immutable history and dated exceptions.

    This is a working-week layer, not a public-holiday or trading-session
    calendar. Compose those layers under their own declared calendar policies.
    """

    calendar_id: str
    history: WeekMaskHistory
    weekmask_id: str
    overrides: tuple[WorkingDayOverride, ...] = ()
    override_policy: WeekMaskOverridePolicy = field(
        default_factory=WeekMaskOverridePolicy
    )
    as_of: datetime | None = None
    version: str = "1"
    valid_from: date = date.min
    valid_to: date = date.max

    def __post_init__(self):
        for name in ("calendar_id", "weekmask_id", "version"):
            object.__setattr__(self, name, _text(getattr(self, name)))
        if not isinstance(self.history, WeekMaskHistory) or not isinstance(
            self.override_policy, WeekMaskOverridePolicy
        ):
            raise TypeError(
                "WeekMaskCalendar requires immutable history and explicit override policy data."
            )
        object.__setattr__(self, "overrides", _bounded(self.overrides, 100000))
        if any(not isinstance(record, WorkingDayOverride) for record in self.overrides):
            raise TypeError("Expected WorkingDayOverride records.")
        if len({record.override_id for record in self.overrides}) != len(
            self.overrides
        ):
            raise ConflictingOverrideError("Duplicate working-week override identity.")
        object.__setattr__(self, "as_of", _instant(self.as_of))
        if _date(self.valid_from) > _date(self.valid_to):
            raise ValueError("Calendar coverage is reversed.")

    def _version(self, day):
        if not self.valid_from <= _date(day) <= self.valid_to:
            raise DateOutOfRangeError("Date is outside working-week calendar coverage.")
        if self.as_of is None:
            return get_weekmask(
                self.history, day, weekmask_id=self.weekmask_id, return_version=True
            )
        return get_weekmask_as_of(
            self.history,
            day,
            self.as_of,
            weekmask_id=self.weekmask_id,
            return_version=True,
        )

    def weekmask_for_date(self, day):
        return self._version(day).weekmask

    def explain(self, day):
        return apply_weekmask_override(
            self._version(day),
            day,
            self.overrides,
            policy=self.override_policy,
            as_of=self.as_of,
            return_details=True,
        )

    def is_business_day(self, day):
        return self.explain(day).eligible

    def is_holiday(self, day):
        self._version(day)
        return False  # Working-week closures are not relabelled public holidays.


__all__ = [
    "PRESETS",
    "WEEKDAYS",
    "WeekMask",
    "WeekMaskCalendar",
    "WeekMaskComparison",
    "WeekMaskHistory",
    "WeekMaskOverridePolicy",
    "WeekMaskRegistry",
    "WeekMaskVersion",
    "WorkingDayDecision",
    "WorkingDayOverride",
    "apply_weekmask_override",
    "combine_weekmasks",
    "compare_weekmask_versions",
    "count_working_weekdays",
    "create_weekmask",
    "get_weekmask",
    "get_weekmask_as_of",
    "intersect_weekmasks",
    "invert_weekmask",
    "is_non_working_weekday",
    "is_working_weekday",
    "parse_weekmask",
    "validate_weekmask",
]
