"""Fundamental immutable temporal data structures for Commodex calendars and schedules.

All date intervals and timestamp intervals follow the half-open convention ``[start, end)``
so consecutive delivery, pricing, and session periods compose without boundary double-counting.
"""

from __future__ import annotations

import hashlib
import itertools
import json
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from datetime import date as _Date
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, ClassVar, cast, overload
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from commodex.core.calendar.constants import (
    DAYS_PER_WEEK,
    MAX_SUPPORTED_YEAR,
    MIN_SUPPORTED_YEAR,
    UTC_ZONEINFO,
    WEEKDAY_TOKEN_TO_PYTHON,
    WEEKMASK_ALL_DAYS,
    WEEKMASK_MONDAY_FRIDAY,
)
from commodex.core.calendar.enums import (
    AmbiguousTimePolicy,
    BusinessDayConvention,
    CalculationPolicy,
    CalendarStatus,
    CalendarType,
    DateRuleType,
    HolidayType,
    MissingDataPolicy,
    NonexistentTimePolicy,
    ObservancePolicy,
    OverrideType,
    SessionState,
    TenorType,
    VerificationStatus,
)
from commodex.core.calendar.exceptions import (
    AmbiguousLocalTimeError,
    DateOutOfRangeError,
    IncompatibleIntervalError,
    InvalidCalendarError,
    InvalidDateRangeError,
    InvalidDateRuleError,
    InvalidHolidayRuleError,
    InvalidIntervalError,
    InvalidSessionError,
    InvalidSessionIntervalError,
    NaiveDatetimeError,
    SessionOverlapError,
    UnknownTimezoneError,
)

if TYPE_CHECKING:
    from .prompts.enums import FuturesMonthCode


# ---------------------------------------------------------------------------
# Internal strict validation helpers
# ---------------------------------------------------------------------------


def _require_exact_date(value: Any, label: str = "date") -> date:
    """Require an exact ``datetime.date`` instance (rejecting ``datetime`` subclasses)."""
    if type(value) is not date:
        raise TypeError(
            f"{label} must be an exact datetime.date (not {type(value).__name__})."
        )
    return value


def _require_exact_time(value: Any, label: str = "time") -> time:
    """Require a naive wall-clock ``datetime.time`` without ``tzinfo``."""
    if type(value) is not time:
        raise TypeError(
            f"{label} must be an exact datetime.time, got {type(value).__name__}."
        )
    if value.tzinfo is not None:
        raise ValueError(f"{label} must be a naive wall-clock time without tzinfo.")
    return value


def _require_non_empty_str(value: Any, label: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{label} must be a str, got {type(value).__name__}.")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{label} must be a non-empty string.")
    return cleaned


def _require_optional_str(value: Any, label: str) -> str | None:
    if value is None:
        return None
    return _require_non_empty_str(value, label)


def _require_int(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{label} must be an int, got {type(value).__name__}.")
    return value


def _validate_iana_timezone(tz_name: str) -> ZoneInfo:
    cleaned = _require_non_empty_str(tz_name, "timezone")
    if cleaned.upper() == "UTC":
        return UTC_ZONEINFO
    try:
        return ZoneInfo(cleaned)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise UnknownTimezoneError(
            f"Unknown or invalid IANA timezone {tz_name!r}.",
            cause=exc,
            details={"timezone": tz_name},
        ) from exc


def _days_in_month(year: int, month: int) -> int:
    if month == 12:
        return (date(year + 1, 1, 1) - date(year, 12, 1)).days
    return (date(year, month + 1, 1) - date(year, month, 1)).days


def _gregorian_easter(year: int) -> date:
    """Anonymous Gregorian algorithm (Meeus/Jones/Butcher) for Western Easter Sunday."""
    if year < MIN_SUPPORTED_YEAR or year > MAX_SUPPORTED_YEAR:
        raise ValueError(
            f"Gregorian Easter requires year in [{MIN_SUPPORTED_YEAR}, {MAX_SUPPORTED_YEAR}], got {year}."
        )
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    ell = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * ell) // 451
    month, day_zero = divmod(h + ell - 7 * m + 114, 31)
    return date(year, month, day_zero + 1)


def _nth_weekday_of_month(year: int, month: int, weekday: int, occurrence: int) -> date:
    """Resolve the nth (1..5) or last (-1..-5) weekday (0=Mon..6=Sun) in ``(year, month)``."""
    if not (0 <= weekday <= 6):
        raise ValueError(f"weekday must be in 0..6 (Mon=0..Sun=6), got {weekday}.")
    if occurrence == 0 or abs(occurrence) > 5:
        raise ValueError(f"occurrence must be in 1..5 or -5..-1, got {occurrence}.")
    if occurrence > 0:
        first = date(year, month, 1)
        delta = (weekday - first.weekday()) % 7
        day_num = 1 + delta + 7 * (occurrence - 1)
        if day_num > _days_in_month(year, month):
            raise ValueError(
                f"No {occurrence}th weekday={weekday} in {year:04d}-{month:02d}."
            )
        return date(year, month, day_num)
    last_day = _days_in_month(year, month)
    last = date(year, month, last_day)
    delta = (last.weekday() - weekday) % 7
    day_num = last_day - delta - 7 * (abs(occurrence) - 1)
    if day_num < 1:
        raise ValueError(
            f"No {occurrence}th weekday={weekday} in {year:04d}-{month:02d}."
        )
    return date(year, month, day_num)


# ---------------------------------------------------------------------------
# 1. Identifiers, WeekMask, and Provenance
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, order=True)
class CalendarID:
    """Canonical immutable calendar identifier (e.g. ``'ICE_IFEU'``, ``'CME_NYMEX'``, ``'TARGET2'``)."""

    value: str

    def __post_init__(self) -> None:
        cleaned = _require_non_empty_str(self.value, "CalendarID.value")
        object.__setattr__(self, "value", cleaned)

    @classmethod
    def coerce(cls, value: CalendarID | str) -> CalendarID:
        return value if isinstance(value, CalendarID) else cls(value)

    def __str__(self) -> str:
        return self.value


def _require_aware_utc_datetime(value: Any, label: str) -> datetime:
    if isinstance(value, UTCTimestamp):
        return value.value
    if type(value) is not datetime:
        raise TypeError(
            f"{label} must be a timezone-aware datetime.datetime, got {type(value).__name__}."
        )
    if value.tzinfo is None or value.utcoffset() is None:
        raise NaiveDatetimeError(
            f"{label} must be timezone-aware.",
            requested_date=value,
        )
    return value.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class CalendarVersion:
    """Bitemporal + publication-time calendar version record.

    Separates:
      * Effective period (``effective_from`` .. ``effective_to``)
      * Public announcement timestamp (``published_at``)
      * System-recorded transaction window (``recorded_at`` .. ``superseded_at``)
    """

    calendar_id: str
    version_id: str
    effective_from: date
    effective_to: date | None
    published_at: datetime | None
    recorded_at: datetime
    superseded_at: datetime | None
    status: CalendarStatus
    content_hash: str

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "calendar_id",
            _require_non_empty_str(self.calendar_id, "CalendarVersion.calendar_id"),
        )
        object.__setattr__(
            self,
            "version_id",
            _require_non_empty_str(self.version_id, "CalendarVersion.version_id"),
        )
        _require_exact_date(self.effective_from, "CalendarVersion.effective_from")
        if self.effective_to is not None:
            _require_exact_date(self.effective_to, "CalendarVersion.effective_to")
            if self.effective_from > self.effective_to:
                raise InvalidCalendarError(
                    f"CalendarVersion effective_from ({self.effective_from}) > effective_to ({self.effective_to}).",
                    calendar_id=self.calendar_id,
                    version=self.version_id,
                )
        pub_dt = (
            _require_aware_utc_datetime(self.published_at, "published_at")
            if self.published_at is not None
            else None
        )
        rec_dt = _require_aware_utc_datetime(self.recorded_at, "recorded_at")
        sup_dt = (
            _require_aware_utc_datetime(self.superseded_at, "superseded_at")
            if self.superseded_at is not None
            else None
        )
        if sup_dt is not None and rec_dt > sup_dt:
            raise InvalidCalendarError(
                f"CalendarVersion recorded_at ({rec_dt.isoformat()}) > superseded_at ({sup_dt.isoformat()}).",
                calendar_id=self.calendar_id,
                version=self.version_id,
            )
        object.__setattr__(self, "published_at", pub_dt)
        object.__setattr__(self, "recorded_at", rec_dt)
        object.__setattr__(self, "superseded_at", sup_dt)
        object.__setattr__(self, "status", CalendarStatus.from_wire(self.status))
        object.__setattr__(
            self,
            "content_hash",
            _require_non_empty_str(self.content_hash, "CalendarVersion.content_hash"),
        )

    @classmethod
    def from_definition(
        cls,
        definition: CalendarDefinition,
        *,
        recorded_at: datetime | UTCTimestamp,
        published_at: datetime | UTCTimestamp | None = None,
        superseded_at: datetime | UTCTimestamp | None = None,
        status: CalendarStatus | str | None = None,
    ) -> CalendarVersion:
        resolved_pub = (
            published_at
            if published_at is not None
            else definition.provenance.published_at
        )
        return cls(
            calendar_id=definition.calendar_id,
            version_id=definition.version,
            effective_from=definition.valid_from,
            effective_to=definition.valid_to,
            published_at=resolved_pub.value
            if isinstance(resolved_pub, UTCTimestamp)
            else resolved_pub,
            recorded_at=recorded_at.value
            if isinstance(recorded_at, UTCTimestamp)
            else recorded_at,
            superseded_at=superseded_at.value
            if isinstance(superseded_at, UTCTimestamp)
            else superseded_at,
            status=CalendarStatus.from_wire(status)
            if status is not None
            else definition.provenance.status,
            content_hash=definition.definition_hash(),
        )

    def __str__(self) -> str:
        return self.version_id


@dataclass(frozen=True, slots=True)
class WeekMask:
    """Immutable 7-day Monday..Sunday working-day mask."""

    days: tuple[bool, bool, bool, bool, bool, bool, bool] = WEEKMASK_MONDAY_FRIDAY

    MON_FRI: ClassVar[WeekMask]
    SUN_THU: ClassVar[WeekMask]
    MON_SAT: ClassVar[WeekMask]
    ALL_DAYS: ClassVar[WeekMask]

    def __post_init__(self) -> None:
        raw = tuple(self.days)
        if len(raw) != DAYS_PER_WEEK or not all(isinstance(flag, bool) for flag in raw):
            raise ValueError("WeekMask.days must be a 7-tuple of booleans (Mon..Sun).")
        object.__setattr__(self, "days", raw)

    @classmethod
    def from_spec(cls, spec: WeekMask | str | Iterable[bool | int]) -> WeekMask:
        """Construct from a bitstring (``'1111100'``), day names (``'Mon Tue Wed Thu Fri'``), or 7-iterable."""
        if isinstance(spec, WeekMask):
            return spec
        if isinstance(spec, str):
            stripped = spec.strip()
            if len(stripped) == DAYS_PER_WEEK and set(stripped) <= {"0", "1"}:
                return cls(tuple(ch == "1" for ch in stripped))  # type: ignore[arg-type]
            tokens = [tok.lower() for tok in stripped.replace(",", " ").split() if tok]
            if not tokens or any(tok not in WEEKDAY_TOKEN_TO_PYTHON for tok in tokens):
                raise ValueError(f"Invalid WeekMask string specification: {spec!r}.")
            active = {WEEKDAY_TOKEN_TO_PYTHON[tok] for tok in tokens}
            return cls(tuple(i in active for i in range(DAYS_PER_WEEK)))  # type: ignore[arg-type]
        items = list(spec)
        if len(items) == DAYS_PER_WEEK and all(
            isinstance(x, (bool, int)) and x in (0, 1, False, True) for x in items
        ):
            return cls(tuple(bool(x) for x in items))  # type: ignore[arg-type]
        raise ValueError(
            "WeekMask iterable must have 7 boolean/0-1 entries (Mon..Sun)."
        )

    def is_working_weekday(self, weekday: int) -> bool:
        idx = _require_int(weekday, "weekday")
        if not (0 <= idx < DAYS_PER_WEEK):
            raise ValueError(f"weekday must be in 0..6 (Mon=0..Sun=6), got {idx}.")
        return self.days[idx]

    @property
    def working_weekdays(self) -> tuple[int, ...]:
        return tuple(idx for idx, active in enumerate(self.days) if active)

    def to_bitstring(self) -> str:
        return "".join("1" if flag else "0" for flag in self.days)


WeekMask.MON_FRI = WeekMask(WEEKMASK_MONDAY_FRIDAY)
WeekMask.SUN_THU = WeekMask((True, True, True, True, False, False, True))
WeekMask.MON_SAT = WeekMask((True, True, True, True, True, True, False))
WeekMask.ALL_DAYS = WeekMask(WEEKMASK_ALL_DAYS)


# ---------------------------------------------------------------------------
# 2. Timestamps: UTCTimestamp & LocalTimestamp
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, order=True)
class UTCTimestamp:
    """Unambiguous instant normalized to UTC."""

    value: datetime

    def __post_init__(self) -> None:
        if type(self.value) is not datetime:
            raise TypeError(
                f"UTCTimestamp.value must be an exact datetime.datetime, got {type(self.value).__name__}."
            )
        if self.value.tzinfo is None or self.value.utcoffset() is None:
            raise NaiveDatetimeError(
                "UTCTimestamp requires a timezone-aware datetime; use LocalTimestamp for wall-clock times.",
                requested_date=self.value,
            )
        object.__setattr__(self, "value", self.value.astimezone(UTC))

    @classmethod
    def from_iso(cls, text: str) -> UTCTimestamp:
        cleaned = _require_non_empty_str(text, "iso_timestamp")
        if cleaned.endswith("Z"):
            cleaned = cleaned[:-1] + "+00:00"
        return cls(datetime.fromisoformat(cleaned))

    @classmethod
    def from_epoch_seconds(cls, seconds: float) -> UTCTimestamp:
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
            raise TypeError("seconds must be an int or float.")
        return cls(datetime.fromtimestamp(seconds, tz=UTC))

    def epoch_seconds(self) -> float:
        return self.value.timestamp()

    def isoformat(self) -> str:
        return self.value.isoformat().replace("+00:00", "Z")

    def to_local(self, tz_name: str) -> LocalTimestamp:
        zone = _validate_iana_timezone(tz_name)
        localized = self.value.astimezone(zone)
        return LocalTimestamp(
            naive=localized.replace(tzinfo=None),
            timezone=tz_name.strip(),
            fold=localized.fold,
        )

    def __add__(self, delta: timedelta) -> UTCTimestamp:
        if not isinstance(delta, timedelta):
            return NotImplemented
        return UTCTimestamp(self.value + delta)

    @overload
    def __sub__(self, other: UTCTimestamp) -> timedelta: ...

    @overload
    def __sub__(self, other: timedelta) -> UTCTimestamp: ...

    def __sub__(self, other: UTCTimestamp | timedelta) -> timedelta | UTCTimestamp:
        if isinstance(other, timedelta):
            return UTCTimestamp(self.value - other)
        if isinstance(other, UTCTimestamp):
            return self.value - other.value
        return NotImplemented


@dataclass(frozen=True, slots=True)
class LocalTimestamp:
    """IANA-qualified local wall-clock timestamp with explicit DST ``fold``."""

    naive: datetime
    timezone: str
    fold: int = 0

    def __post_init__(self) -> None:
        if type(self.naive) is not datetime:
            raise TypeError(
                f"LocalTimestamp.naive must be a datetime.datetime, got {type(self.naive).__name__}."
            )
        if self.naive.tzinfo is not None:
            raise ValueError(
                "LocalTimestamp.naive must be timezone-naive; pass timezone name separately."
            )
        tz_clean = _require_non_empty_str(self.timezone, "timezone")
        _validate_iana_timezone(tz_clean)
        fold_int = _require_int(self.fold, "fold")
        if fold_int not in (0, 1):
            raise ValueError(f"LocalTimestamp.fold must be 0 or 1, got {fold_int}.")
        object.__setattr__(self, "timezone", tz_clean)
        object.__setattr__(self, "fold", fold_int)

    @classmethod
    def from_parts(
        cls,
        d: date,
        t: time,
        tz_name: str,
        *,
        fold: int = 0,
    ) -> LocalTimestamp:
        _require_exact_date(d, "date")
        _require_exact_time(t, "time")
        return cls(datetime.combine(d, t), tz_name, fold=fold)

    def is_nonexistent(self) -> bool:
        """Return ``True`` if this local wall time falls inside a spring-forward DST gap."""
        zone = _validate_iana_timezone(self.timezone)
        dt0 = self.naive.replace(tzinfo=zone, fold=0)
        roundtripped = dt0.astimezone(UTC).astimezone(zone)
        return roundtripped.replace(tzinfo=None) != self.naive

    def is_ambiguous(self) -> bool:
        """Return ``True`` if this local wall time occurs twice during a DST fall-back transition."""
        if self.is_nonexistent():
            return False
        zone = _validate_iana_timezone(self.timezone)
        dt0 = self.naive.replace(tzinfo=zone, fold=0)
        dt1 = self.naive.replace(tzinfo=zone, fold=1)
        return dt0.utcoffset() != dt1.utcoffset()

    def aware_datetime(
        self,
        *,
        nonexistent: NonexistentTimePolicy | str = NonexistentTimePolicy.RAISE,
        ambiguous: AmbiguousTimePolicy | str | None = None,
    ) -> datetime:
        ne_pol = NonexistentTimePolicy.from_wire(nonexistent)
        zone = _validate_iana_timezone(self.timezone)
        if self.is_nonexistent():
            from commodex.core.calendar.timezones import resolve_nonexistent

            return resolve_nonexistent(self.naive, zone, policy=ne_pol)
        resolved_fold = self.fold
        if ambiguous is not None:
            amb_pol = AmbiguousTimePolicy.from_wire(ambiguous)
            if self.is_ambiguous():
                if amb_pol == AmbiguousTimePolicy.RAISE:
                    raise AmbiguousLocalTimeError(
                        f"Ambiguous local wall time {self.naive.isoformat()} in {self.timezone!r} (DST fall-back).",
                        requested_date=self.naive,
                        details={"timezone": self.timezone},
                    )
                resolved_fold = 0 if amb_pol == AmbiguousTimePolicy.EARLIER else 1
        return self.naive.replace(tzinfo=zone, fold=resolved_fold)

    def to_utc(
        self,
        *,
        nonexistent: NonexistentTimePolicy | str | None = None,
        ambiguous: AmbiguousTimePolicy | str | None = None,
        strict_dst: bool = True,
        reject_ambiguous: bool = False,
    ) -> UTCTimestamp:
        ne_pol = (
            NonexistentTimePolicy.from_wire(nonexistent)
            if nonexistent is not None
            else (
                NonexistentTimePolicy.RAISE
                if strict_dst
                else NonexistentTimePolicy.SHIFT_FORWARD
            )
        )
        amb_pol: AmbiguousTimePolicy | None = (
            AmbiguousTimePolicy.from_wire(ambiguous)
            if ambiguous is not None
            else (AmbiguousTimePolicy.RAISE if reject_ambiguous else None)
        )
        return UTCTimestamp(self.aware_datetime(nonexistent=ne_pol, ambiguous=amb_pol))


class _ProvenanceUnset:
    """Typed marker distinguishing an omitted provenance alias from explicit None."""


_PROVENANCE_UNSET = _ProvenanceUnset()


@dataclass(frozen=True, slots=True, init=False)
class CalendarProvenance:
    """Audit provenance describing the authoritative rulebook or schedule behind a calendar."""

    source: str | None = None
    source_version: str | None = None
    published_at: UTCTimestamp | None = None
    effective_as_of: date | None = None
    authority: str | None = None
    status: CalendarStatus = CalendarStatus.CONFIRMED
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    checksum: str | None = None
    notes: tuple[str, ...] = ()
    source_id: str | None = None
    source_name: str | None = None
    source_url: str | None = None
    document_title: str | None = None
    document_version: str | None = None
    document_section: str | None = None
    retrieved_at: datetime | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    content_hash: str | None = None

    def __init__(
        self,
        source: str | None = None,
        source_version: str | None | _ProvenanceUnset = _PROVENANCE_UNSET,
        published_at: UTCTimestamp | datetime | None = None,
        effective_as_of: date | None = None,
        authority: str | None = None,
        status: CalendarStatus | str = CalendarStatus.CONFIRMED,
        verification_status: VerificationStatus | str = VerificationStatus.UNVERIFIED,
        checksum: str | None = None,
        notes: Iterable[str] = (),
        *,
        source_id: str | None = None,
        source_name: str | None = None,
        source_url: str | None = None,
        document_title: str | None = None,
        document_version: str | None | _ProvenanceUnset = _PROVENANCE_UNSET,
        document_section: str | None = None,
        retrieved_at: datetime | UTCTimestamp | None = None,
        effective_from: date | None = None,
        effective_to: date | None = None,
        content_hash: str | None = None,
    ) -> None:
        # An omitted alias can inherit its counterpart. Explicit None remains
        # unknown, including during dataclasses.replace and JSON reconstruction.
        version = (
            (None if document_version is _PROVENANCE_UNSET else document_version)
            if source_version is _PROVENANCE_UNSET
            else source_version
        )
        edition = version if document_version is _PROVENANCE_UNSET else document_version
        values = {
            "source": source,
            "source_version": version,
            "published_at": published_at,
            "effective_as_of": effective_as_of,
            "authority": authority,
            "status": status,
            "verification_status": verification_status,
            "checksum": checksum,
            "notes": notes,
            "source_id": source_id,
            "source_name": source_name,
            "source_url": source_url,
            "document_title": document_title,
            "document_version": edition,
            "document_section": document_section,
            "retrieved_at": retrieved_at,
            "effective_from": effective_from,
            "effective_to": effective_to,
            "content_hash": content_hash,
        }
        for attribute, value in values.items():
            object.__setattr__(self, attribute, value)
        self.__post_init__()

    def __post_init__(self) -> None:
        label = (
            self.source
            if self.source is not None
            else self.source_url or self.source_name
        )
        label = _require_non_empty_str(label, "CalendarProvenance.source/source_name")
        object.__setattr__(self, "source", label)
        name = label if self.source_name is None else self.source_name
        object.__setattr__(
            self, "source_name", _require_non_empty_str(name, "source_name")
        )
        identifier = (
            "source:" + hashlib.sha256(label.encode("utf-8")).hexdigest()[:24]
            if self.source_id is None
            else self.source_id
        )
        object.__setattr__(
            self, "source_id", _require_non_empty_str(identifier, "source_id")
        )
        if self.source_url is None and label.startswith(("https://", "http://")):
            object.__setattr__(self, "source_url", label)
        for attribute in ("source_url", "document_title", "document_section"):
            object.__setattr__(
                self,
                attribute,
                _require_optional_str(getattr(self, attribute), attribute),
            )
        version = self.source_version
        object.__setattr__(
            self, "source_version", _require_optional_str(version, "source_version")
        )
        document_version = self.document_version
        object.__setattr__(
            self,
            "document_version",
            _require_optional_str(document_version, "document_version"),
        )
        if self.published_at is not None:
            published = (
                self.published_at
                if isinstance(self.published_at, UTCTimestamp)
                else UTCTimestamp(self.published_at)
            )
            object.__setattr__(self, "published_at", published)
        if self.retrieved_at is not None:
            object.__setattr__(
                self,
                "retrieved_at",
                _require_aware_utc_datetime(self.retrieved_at, "retrieved_at"),
            )
        if self.effective_from is not None:
            _require_exact_date(self.effective_from, "effective_from")
        if self.effective_to is not None:
            _require_exact_date(self.effective_to, "effective_to")
        if (
            self.effective_from is not None
            and self.effective_to is not None
            and self.effective_from >= self.effective_to
        ):
            raise ValueError(
                "Provenance effective range must be nonempty and half-open."
            )
        if self.content_hash is not None:
            digest = _require_non_empty_str(self.content_hash, "content_hash")
            if len(digest) != 64 or any(
                character not in "0123456789abcdef" for character in digest
            ):
                raise ValueError("content_hash must be a lowercase SHA-256 digest.")
            if self.checksum is None:
                object.__setattr__(self, "checksum", digest)
            elif len(self.checksum) == 64 and self.checksum != digest:
                raise ValueError("checksum and content_hash disagree.")
        if self.effective_as_of is not None:
            _require_exact_date(self.effective_as_of, "effective_as_of")
        object.__setattr__(
            self, "authority", _require_optional_str(self.authority, "authority")
        )
        object.__setattr__(self, "status", CalendarStatus.from_wire(self.status))
        object.__setattr__(
            self,
            "verification_status",
            VerificationStatus.from_wire(self.verification_status),
        )
        object.__setattr__(
            self, "checksum", _require_optional_str(self.checksum, "checksum")
        )
        notes_tuple = tuple(_require_non_empty_str(n, "note") for n in self.notes)
        object.__setattr__(self, "notes", notes_tuple)


# ---------------------------------------------------------------------------
# 3. Semantic Calendar Dates
# ---------------------------------------------------------------------------


def _compare_same_semantic_date(
    lhs: Any, rhs: Any
) -> tuple[tuple[date, str], tuple[date, str]]:
    if type(lhs) is not type(rhs):
        raise TypeError(
            f"Cannot order distinct semantic date types {type(lhs).__name__} and {type(rhs).__name__}; "
            "compare .value explicitly when intentional."
        )
    lhs_cal = getattr(lhs, "calendar_id", None) or ""
    rhs_cal = getattr(rhs, "calendar_id", None) or ""
    if lhs_cal and rhs_cal and lhs_cal != rhs_cal:
        raise ValueError(
            f"Cannot order {type(lhs).__name__} across different calendars ({lhs_cal!r} vs {rhs_cal!r})."
        )
    return (lhs.value, lhs_cal), (rhs.value, rhs_cal)


class _SemanticDateMixin:
    """Shared date accessors and strict same-type ordering for semantic dates."""

    __slots__ = ()
    value: date

    @property
    def year(self) -> int:
        return self.value.year

    @property
    def month(self) -> int:
        return self.value.month

    @property
    def day(self) -> int:
        return self.value.day

    def weekday(self) -> int:
        return self.value.weekday()

    def isoweekday(self) -> int:
        return self.value.isoweekday()

    def isoformat(self) -> str:
        return self.value.isoformat()

    def to_date(self) -> date:
        return self.value

    def __lt__(self, other: object) -> bool:
        a, b = _compare_same_semantic_date(self, other)
        return a < b

    def __le__(self, other: object) -> bool:
        a, b = _compare_same_semantic_date(self, other)
        return a <= b

    def __gt__(self, other: object) -> bool:
        a, b = _compare_same_semantic_date(self, other)
        return a > b

    def __ge__(self, other: object) -> bool:
        a, b = _compare_same_semantic_date(self, other)
        return a >= b


@dataclass(frozen=True, slots=True)
class CalendarDate(_SemanticDateMixin):
    """Generic calendar-associated Gregorian date."""

    value: date
    calendar_id: str | None = None

    def __post_init__(self) -> None:
        _require_exact_date(self.value, "CalendarDate.value")
        object.__setattr__(
            self, "calendar_id", _require_optional_str(self.calendar_id, "calendar_id")
        )


@dataclass(frozen=True, slots=True)
class TradeDate(_SemanticDateMixin):
    """Assigned exchange trading date (may differ from wall-clock date on overnight sessions)."""

    value: date
    calendar_id: str | None = None
    session_name: str | None = None

    def __post_init__(self) -> None:
        _require_exact_date(self.value, "TradeDate.value")
        object.__setattr__(
            self, "calendar_id", _require_optional_str(self.calendar_id, "calendar_id")
        )
        object.__setattr__(
            self,
            "session_name",
            _require_optional_str(self.session_name, "session_name"),
        )


@dataclass(frozen=True, slots=True)
class BusinessDate(_SemanticDateMixin):
    """Date explicitly qualified against a named business calendar."""

    value: date
    calendar_id: str

    def __post_init__(self) -> None:
        _require_exact_date(self.value, "BusinessDate.value")
        object.__setattr__(
            self,
            "calendar_id",
            _require_non_empty_str(self.calendar_id, "BusinessDate.calendar_id"),
        )


@dataclass(frozen=True, slots=True)
class DeliveryDate(_SemanticDateMixin):
    """Physical commodity delivery date (e.g. pipeline gas day or power delivery date)."""

    value: date
    calendar_id: str | None = None
    location: str | None = None

    def __post_init__(self) -> None:
        _require_exact_date(self.value, "DeliveryDate.value")
        object.__setattr__(
            self, "calendar_id", _require_optional_str(self.calendar_id, "calendar_id")
        )
        object.__setattr__(
            self, "location", _require_optional_str(self.location, "location")
        )


@dataclass(frozen=True, slots=True)
class SettlementDate(_SemanticDateMixin):
    """Financial cash, variation-margin, or invoice settlement date."""

    value: date
    calendar_id: str | None = None
    currency: str | None = None

    def __post_init__(self) -> None:
        _require_exact_date(self.value, "SettlementDate.value")
        object.__setattr__(
            self, "calendar_id", _require_optional_str(self.calendar_id, "calendar_id")
        )
        object.__setattr__(
            self, "currency", _require_optional_str(self.currency, "currency")
        )


@dataclass(frozen=True, slots=True)
class FixingDate(_SemanticDateMixin):
    """Price observation or benchmark index fixing date."""

    value: date
    calendar_id: str | None = None
    benchmark: str | None = None

    def __post_init__(self) -> None:
        _require_exact_date(self.value, "FixingDate.value")
        object.__setattr__(
            self, "calendar_id", _require_optional_str(self.calendar_id, "calendar_id")
        )
        object.__setattr__(
            self, "benchmark", _require_optional_str(self.benchmark, "benchmark")
        )


@dataclass(frozen=True, slots=True)
class PublicationDate(_SemanticDateMixin):
    """Official statistical, inventory, or PRA assessment publication date."""

    value: date
    calendar_id: str | None = None
    agency: str | None = None

    def __post_init__(self) -> None:
        _require_exact_date(self.value, "PublicationDate.value")
        object.__setattr__(
            self, "calendar_id", _require_optional_str(self.calendar_id, "calendar_id")
        )
        object.__setattr__(self, "agency", _require_optional_str(self.agency, "agency"))


# ---------------------------------------------------------------------------
# 4. Displacements: CalendarDayOffset & BusinessDayOffset
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, order=True)
class CalendarDayOffset:
    """Signed calendar-day displacement."""

    days: int

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "days", _require_int(self.days, "CalendarDayOffset.days")
        )

    def as_timedelta(self) -> timedelta:
        return timedelta(days=self.days)

    def apply(self, target: date) -> date:
        _require_exact_date(target, "target")
        return target + timedelta(days=self.days)

    def __neg__(self) -> CalendarDayOffset:
        return CalendarDayOffset(-self.days)

    def __add__(self, other: CalendarDayOffset) -> CalendarDayOffset:
        if not isinstance(other, CalendarDayOffset):
            return NotImplemented
        return CalendarDayOffset(self.days + other.days)

    def __sub__(self, other: CalendarDayOffset) -> CalendarDayOffset:
        if not isinstance(other, CalendarDayOffset):
            return NotImplemented
        return CalendarDayOffset(self.days - other.days)


@dataclass(frozen=True, slots=True)
class BusinessDayOffset:
    """Signed business-day displacement with typed :class:`BusinessDayConvention`."""

    days: int
    roll_convention: BusinessDayConvention = BusinessDayConvention.FOLLOWING
    calendar_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "days", _require_int(self.days, "BusinessDayOffset.days")
        )
        object.__setattr__(
            self,
            "roll_convention",
            BusinessDayConvention.from_wire(self.roll_convention),
        )
        object.__setattr__(
            self, "calendar_id", _require_optional_str(self.calendar_id, "calendar_id")
        )

    def __neg__(self) -> BusinessDayOffset:
        inverted = {
            BusinessDayConvention.FOLLOWING: BusinessDayConvention.PRECEDING,
            BusinessDayConvention.PRECEDING: BusinessDayConvention.FOLLOWING,
            BusinessDayConvention.MODIFIED_FOLLOWING: BusinessDayConvention.MODIFIED_PRECEDING,
            BusinessDayConvention.MODIFIED_PRECEDING: BusinessDayConvention.MODIFIED_FOLLOWING,
            BusinessDayConvention.HALF_MONTH_MODIFIED_FOLLOWING: BusinessDayConvention.MODIFIED_PRECEDING,
            BusinessDayConvention.NEAREST: BusinessDayConvention.NEAREST,
            BusinessDayConvention.UNADJUSTED: BusinessDayConvention.UNADJUSTED,
        }[self.roll_convention]
        return BusinessDayOffset(
            -self.days, roll_convention=inverted, calendar_id=self.calendar_id
        )


# ---------------------------------------------------------------------------
# 5. Half-Open Intervals: DateRange, TimeInterval, IntervalSet
# ---------------------------------------------------------------------------


def _resolve_business_day_predicate(
    calendar: CalendarDefinition | CalendarSnapshot | Callable[[date], bool] | None,
    weekmask: WeekMask | None,
    holidays: Collection[date],
) -> Callable[[date], bool]:
    holiday_set = {_require_exact_date(h, "holiday") for h in holidays}
    if calendar is None:
        mask = weekmask if weekmask is not None else WeekMask.MON_FRI
        return lambda d: mask.is_working_weekday(d.weekday()) and d not in holiday_set
    if callable(getattr(calendar, "is_business_day", None)):
        if weekmask is not None:
            raise ValueError("Do not supply both calendar and weekmask.")
        return lambda d: bool(calendar.is_business_day(d)) and d not in holiday_set  # type: ignore[union-attr]
    if callable(calendar):
        if weekmask is not None:
            raise ValueError("Do not supply both a callable predicate and weekmask.")
        return lambda d: bool(calendar(d)) and d not in holiday_set
    raise TypeError(
        f"Unsupported calendar argument {type(calendar).__name__}; expected CalendarDefinition, CalendarSnapshot, callable, or None."
    )


@dataclass(frozen=True, slots=True, order=True)
class DateRange:
    """Half-open range of calendar dates ``[start, end)``.

    When ``start == end``, the range is empty (``calendar_days() == 0``).
    Consecutive non-empty periods ``[a, b)`` and ``[b, c)`` satisfy
    ``overlaps() == False`` and ``is_adjacent() == True``.
    """

    start: date
    end: date

    def __post_init__(self) -> None:
        _require_exact_date(self.start, "DateRange.start")
        _require_exact_date(self.end, "DateRange.end")
        if self.start > self.end:
            raise InvalidDateRangeError(
                f"Invalid half-open DateRange: start ({self.start.isoformat()}) > end ({self.end.isoformat()}).",
                requested_date=(self.start, self.end),
            )

    @classmethod
    def empty(cls, anchor: date = date(1970, 1, 1)) -> DateRange:
        _require_exact_date(anchor, "anchor")
        return cls(anchor, anchor)

    @classmethod
    def from_inclusive(cls, start: date, inclusive_end: date) -> DateRange:
        _require_exact_date(start, "start")
        _require_exact_date(inclusive_end, "inclusive_end")
        if start > inclusive_end:
            raise ValueError(f"start ({start}) > inclusive_end ({inclusive_end}).")
        return cls(start, inclusive_end + timedelta(days=1))

    def is_empty(self) -> bool:
        return self.start == self.end

    def contains(self, target: date | _SemanticDateMixin | DateRange) -> bool:
        if isinstance(target, DateRange):
            if target.is_empty():
                return True
            if self.is_empty():
                return False
            return self.start <= target.start and target.end <= self.end
        if isinstance(target, _SemanticDateMixin):
            d = target.value
        else:
            d = _require_exact_date(target, "target")
        return self.start <= d < self.end

    def overlaps(self, other: DateRange) -> bool:
        if not isinstance(other, DateRange):
            raise TypeError(f"Expected DateRange, got {type(other).__name__}.")
        if self.is_empty() or other.is_empty():
            return False
        return self.start < other.end and other.start < self.end

    def is_adjacent(self, other: DateRange) -> bool:
        if not isinstance(other, DateRange):
            raise TypeError(f"Expected DateRange, got {type(other).__name__}.")
        if self.is_empty() or other.is_empty():
            return False
        return self.end == other.start or other.end == self.start

    def intersection(self, other: DateRange) -> DateRange:
        if not isinstance(other, DateRange):
            raise TypeError(f"Expected DateRange, got {type(other).__name__}.")
        if not self.overlaps(other):
            hi = max(self.start, other.start)
            return DateRange(hi, hi)
        return DateRange(max(self.start, other.start), min(self.end, other.end))

    def union(self, other: DateRange) -> DateRange:
        if not isinstance(other, DateRange):
            raise TypeError(f"Expected DateRange, got {type(other).__name__}.")
        if self.is_empty():
            return other
        if other.is_empty():
            return self
        if not (self.overlaps(other) or self.is_adjacent(other)):
            raise InvalidDateRangeError(
                f"Cannot merge disjoint non-adjacent DateRanges [{self.start}, {self.end}) and "
                f"[{other.start}, {other.end}) into a single DateRange; use IntervalSet.",
                requested_date=(self.start, self.end, other.start, other.end),
            )
        return DateRange(min(self.start, other.start), max(self.end, other.end))

    def difference(self, other: DateRange) -> tuple[DateRange, ...]:
        if not isinstance(other, DateRange):
            raise TypeError(f"Expected DateRange, got {type(other).__name__}.")
        if self.is_empty():
            return ()
        if not self.overlaps(other):
            return (self,)
        pieces: list[DateRange] = []
        if self.start < other.start:
            pieces.append(DateRange(self.start, other.start))
        if other.end < self.end:
            pieces.append(DateRange(other.end, self.end))
        return tuple(pieces)

    def split(self, cut_points: date | Iterable[date]) -> tuple[DateRange, ...]:
        if type(cut_points) is date:
            cuts = [cut_points]
        elif isinstance(cut_points, Iterable) and not isinstance(
            cut_points, (str, bytes)
        ):
            cuts = [_require_exact_date(c, "cut_point") for c in cut_points]
        else:
            raise TypeError(
                "cut_points must be a datetime.date or an iterable of datetime.date."
            )
        if self.is_empty():
            return ()
        interior = sorted({c for c in cuts if self.start < c < self.end})
        boundaries = [self.start, *interior, self.end]
        return tuple(DateRange(a, b) for a, b in itertools.pairwise(boundaries))

    def shift(self, days: int | CalendarDayOffset) -> DateRange:
        delta_days = (
            days.days
            if isinstance(days, CalendarDayOffset)
            else _require_int(days, "days")
        )
        delta = timedelta(days=delta_days)
        return DateRange(self.start + delta, self.end + delta)

    def iter_dates(self) -> Iterator[date]:
        current = self.start
        step = timedelta(days=1)
        while current < self.end:
            yield current
            current += step

    def calendar_days(self) -> int:
        return (self.end - self.start).days

    def business_days(
        self,
        calendar: CalendarDefinition
        | CalendarSnapshot
        | Callable[[date], bool]
        | None = None,
        *,
        weekmask: WeekMask | None = None,
        holidays: Collection[date] = (),
    ) -> tuple[date, ...]:
        predicate = _resolve_business_day_predicate(calendar, weekmask, holidays)
        return tuple(d for d in self.iter_dates() if predicate(d))

    def __contains__(self, item: date | _SemanticDateMixin | DateRange) -> bool:
        return self.contains(item)


def _coerce_utc_timestamp(value: UTCTimestamp | datetime, label: str) -> UTCTimestamp:
    if isinstance(value, UTCTimestamp):
        return value
    if type(value) is datetime:
        return UTCTimestamp(value)
    raise TypeError(
        f"{label} must be a UTCTimestamp or timezone-aware datetime, got {type(value).__name__}."
    )


@dataclass(frozen=True, slots=True, order=True)
class TimeInterval:
    """Half-open interval between two unambiguous UTC instants ``[start, end)``."""

    start: UTCTimestamp
    end: UTCTimestamp

    def __init__(
        self, start: UTCTimestamp | datetime, end: UTCTimestamp | datetime
    ) -> None:
        s = _coerce_utc_timestamp(start, "TimeInterval.start")
        e = _coerce_utc_timestamp(end, "TimeInterval.end")
        if s > e:
            raise InvalidIntervalError(
                f"Invalid half-open TimeInterval: start ({s.isoformat()}) > end ({e.isoformat()}).",
                requested_date=(s, e),
            )
        object.__setattr__(self, "start", s)
        object.__setattr__(self, "end", e)

    def is_empty(self) -> bool:
        return self.start == self.end

    @property
    def duration(self) -> timedelta:
        return self.end - self.start

    def duration_seconds(self) -> float:
        return self.duration.total_seconds()

    def duration_hours(self) -> float:
        return self.duration.total_seconds() / 3600.0

    def contains(self, target: UTCTimestamp | datetime | TimeInterval) -> bool:
        if isinstance(target, TimeInterval):
            if target.is_empty():
                return True
            if self.is_empty():
                return False
            return self.start <= target.start and target.end <= self.end
        ts = _coerce_utc_timestamp(target, "target")
        return self.start <= ts < self.end

    def overlaps(self, other: TimeInterval) -> bool:
        if not isinstance(other, TimeInterval):
            raise TypeError(f"Expected TimeInterval, got {type(other).__name__}.")
        if self.is_empty() or other.is_empty():
            return False
        return self.start < other.end and other.start < self.end

    def is_adjacent(self, other: TimeInterval) -> bool:
        if not isinstance(other, TimeInterval):
            raise TypeError(f"Expected TimeInterval, got {type(other).__name__}.")
        if self.is_empty() or other.is_empty():
            return False
        return self.end == other.start or other.end == self.start

    def intersection(self, other: TimeInterval) -> TimeInterval:
        if not isinstance(other, TimeInterval):
            raise TypeError(f"Expected TimeInterval, got {type(other).__name__}.")
        if not self.overlaps(other):
            hi = max(self.start, other.start)
            return TimeInterval(hi, hi)
        return TimeInterval(max(self.start, other.start), min(self.end, other.end))

    def union(self, other: TimeInterval) -> TimeInterval:
        if not isinstance(other, TimeInterval):
            raise TypeError(f"Expected TimeInterval, got {type(other).__name__}.")
        if self.is_empty():
            return other
        if other.is_empty():
            return self
        if not (self.overlaps(other) or self.is_adjacent(other)):
            raise InvalidIntervalError(
                "Cannot merge disjoint non-adjacent TimeIntervals; use IntervalSet."
            )
        return TimeInterval(min(self.start, other.start), max(self.end, other.end))

    def difference(self, other: TimeInterval) -> tuple[TimeInterval, ...]:
        if not isinstance(other, TimeInterval):
            raise TypeError(f"Expected TimeInterval, got {type(other).__name__}.")
        if self.is_empty():
            return ()
        if not self.overlaps(other):
            return (self,)
        pieces: list[TimeInterval] = []
        if self.start < other.start:
            pieces.append(TimeInterval(self.start, other.start))
        if other.end < self.end:
            pieces.append(TimeInterval(other.end, self.end))
        return tuple(pieces)

    def split(
        self, cut_points: UTCTimestamp | datetime | Iterable[UTCTimestamp | datetime]
    ) -> tuple[TimeInterval, ...]:
        if isinstance(cut_points, (UTCTimestamp, datetime)):
            cuts = [_coerce_utc_timestamp(cut_points, "cut_point")]
        elif isinstance(cut_points, Iterable) and not isinstance(
            cut_points, (str, bytes)
        ):
            cuts = [_coerce_utc_timestamp(c, "cut_point") for c in cut_points]
        else:
            raise TypeError(
                "cut_points must be a UTCTimestamp/datetime or iterable thereof."
            )
        if self.is_empty():
            return ()
        interior = sorted({c for c in cuts if self.start < c < self.end})
        boundaries = [self.start, *interior, self.end]
        return tuple(TimeInterval(a, b) for a, b in itertools.pairwise(boundaries))

    def shift(self, delta: timedelta) -> TimeInterval:
        if not isinstance(delta, timedelta):
            raise TypeError(f"Expected timedelta, got {type(delta).__name__}.")
        return TimeInterval(self.start + delta, self.end + delta)


def _normalize_intervals(items: Iterable[DateRange | TimeInterval]) -> tuple[Any, ...]:
    non_empty: list[Any] = []
    elem_type: type | None = None
    for item in items:
        if not isinstance(item, (DateRange, TimeInterval)):
            raise TypeError(
                f"IntervalSet elements must be DateRange or TimeInterval, got {type(item).__name__}."
            )
        if elem_type is None:
            elem_type = type(item)
        elif type(item) is not elem_type:
            raise IncompatibleIntervalError(
                "IntervalSet cannot mix DateRange and TimeInterval elements."
            )
        if not item.is_empty():
            non_empty.append(item)
    if not non_empty:
        return ()
    non_empty.sort(key=lambda iv: (iv.start, iv.end))
    merged = [non_empty[0]]
    for current in non_empty[1:]:
        prev = merged[-1]
        if prev.overlaps(current) or prev.is_adjacent(current):
            merged[-1] = prev.union(current)
        else:
            merged.append(current)
    return tuple(merged)


@dataclass(frozen=True, slots=True)
class IntervalSet:
    """Canonical sorted, disjoint, non-adjacent set of ``DateRange`` or ``TimeInterval`` items."""

    intervals: tuple[DateRange | TimeInterval, ...] = ()

    def __init__(self, intervals: Iterable[DateRange | TimeInterval] = ()) -> None:
        object.__setattr__(self, "intervals", _normalize_intervals(intervals))

    def is_empty(self) -> bool:
        return len(self.intervals) == 0

    def span(self) -> DateRange | TimeInterval | None:
        if not self.intervals:
            return None
        first = self.intervals[0]
        if isinstance(first, DateRange):
            return DateRange(first.start, self._date_intervals()[-1].end)
        return TimeInterval(first.start, self._time_intervals()[-1].end)

    def contains(self, target: Any) -> bool:
        if isinstance(target, (DateRange, TimeInterval)) and target.is_empty():
            return True
        return any(iv.contains(target) for iv in self.intervals)

    def _date_intervals(self) -> tuple[DateRange, ...]:
        # _normalize_intervals enforces one element type for the entire tuple.
        if self.intervals and not isinstance(self.intervals[0], DateRange):
            raise TypeError(
                f"Expected DateRange, got {type(self.intervals[0]).__name__}."
            )
        return cast(tuple[DateRange, ...], self.intervals)

    def _time_intervals(self) -> tuple[TimeInterval, ...]:
        if self.intervals and not isinstance(self.intervals[0], TimeInterval):
            raise TypeError(
                f"Expected TimeInterval, got {type(self.intervals[0]).__name__}."
            )
        return cast(tuple[TimeInterval, ...], self.intervals)

    def overlaps(self, other: IntervalSet | DateRange | TimeInterval) -> bool:
        rhs = other if isinstance(other, IntervalSet) else IntervalSet((other,))
        if not self.intervals or not rhs.intervals:
            return False
        if isinstance(self.intervals[0], DateRange):
            return any(
                a.overlaps(b)
                for a in self._date_intervals()
                for b in rhs._date_intervals()
            )
        return any(
            a.overlaps(b) for a in self._time_intervals() for b in rhs._time_intervals()
        )

    def union(self, other: IntervalSet | DateRange | TimeInterval) -> IntervalSet:
        rhs = other if isinstance(other, IntervalSet) else IntervalSet((other,))
        return IntervalSet((*self.intervals, *rhs.intervals))

    def intersection(
        self, other: IntervalSet | DateRange | TimeInterval
    ) -> IntervalSet:
        rhs = other if isinstance(other, IntervalSet) else IntervalSet((other,))
        if not self.intervals or not rhs.intervals:
            return IntervalSet()
        if isinstance(self.intervals[0], DateRange):
            return IntervalSet(
                a.intersection(b)
                for a in self._date_intervals()
                for b in rhs._date_intervals()
                if a.overlaps(b)
            )
        return IntervalSet(
            a.intersection(b)
            for a in self._time_intervals()
            for b in rhs._time_intervals()
            if a.overlaps(b)
        )

    def difference(self, other: IntervalSet | DateRange | TimeInterval) -> IntervalSet:
        rhs = other if isinstance(other, IntervalSet) else IntervalSet((other,))
        if not self.intervals or not rhs.intervals:
            return IntervalSet(self.intervals)
        if isinstance(self.intervals[0], DateRange):
            date_remaining = list(self._date_intervals())
            for date_cut in rhs._date_intervals():
                date_remaining = [
                    part
                    for segment in date_remaining
                    for part in segment.difference(date_cut)
                ]
            return IntervalSet(date_remaining)
        time_remaining = list(self._time_intervals())
        for time_cut in rhs._time_intervals():
            time_remaining = [
                part
                for segment in time_remaining
                for part in segment.difference(time_cut)
            ]
        return IntervalSet(time_remaining)

    def symmetric_difference(
        self, other: IntervalSet | DateRange | TimeInterval
    ) -> IntervalSet:
        rhs = other if isinstance(other, IntervalSet) else IntervalSet((other,))
        return self.difference(rhs).union(rhs.difference(self))

    def calendar_days(self) -> int:
        if not self.intervals:
            return 0
        if not isinstance(self.intervals[0], DateRange):
            raise TypeError(
                "calendar_days() is only defined for DateRange IntervalSets."
            )
        return sum(iv.calendar_days() for iv in self._date_intervals())

    def total_duration(self) -> timedelta:
        if not self.intervals:
            return timedelta(0)
        if not isinstance(self.intervals[0], TimeInterval):
            raise TypeError(
                "total_duration() is only defined for TimeInterval IntervalSets."
            )
        return sum((iv.duration for iv in self._time_intervals()), timedelta(0))

    def __len__(self) -> int:
        return len(self.intervals)

    def __iter__(self) -> Iterator[DateRange | TimeInterval]:
        return iter(self.intervals)

    def __or__(self, other: IntervalSet | DateRange | TimeInterval) -> IntervalSet:
        return self.union(other)

    def __and__(self, other: IntervalSet | DateRange | TimeInterval) -> IntervalSet:
        return self.intersection(other)

    def __sub__(self, other: IntervalSet | DateRange | TimeInterval) -> IntervalSet:
        return self.difference(other)

    def __xor__(self, other: IntervalSet | DateRange | TimeInterval) -> IntervalSet:
        return self.symmetric_difference(other)


# ---------------------------------------------------------------------------
# 6. Contract Period Identifiers: YearMonth, YearQuarter, YearSeason
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, order=True)
class YearMonth:
    """Absolute Gregorian contract month ``(year, month)``."""

    year: int
    month: int

    def __post_init__(self) -> None:
        y = _require_int(self.year, "YearMonth.year")
        m = _require_int(self.month, "YearMonth.month")
        if not (1 <= y <= 9999):
            raise ValueError(f"YearMonth.year must be in 1..9999, got {y}.")
        if not (1 <= m <= 12):
            raise ValueError(f"YearMonth.month must be in 1..12, got {m}.")

    @classmethod
    def from_str(cls, text: str) -> YearMonth:
        cleaned = _require_non_empty_str(text, "year_month")
        if "-" in cleaned:
            parts = cleaned.split("-")
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                return cls(int(parts[0]), int(parts[1]))
        elif len(cleaned) == 6 and cleaned.isdigit():
            return cls(int(cleaned[:4]), int(cleaned[4:6]))
        raise ValueError(f"Expected 'YYYY-MM' or 'YYYYMM', got {text!r}.")

    @classmethod
    def from_date(cls, d: date) -> YearMonth:
        _require_exact_date(d, "date")
        return cls(d.year, d.month)

    @property
    def start_date(self) -> date:
        return date(self.year, self.month, 1)

    @property
    def last_calendar_day(self) -> date:
        return date(self.year, self.month, _days_in_month(self.year, self.month))

    @property
    def end_date_exclusive(self) -> date:
        next_ym = self.shift_months(1)
        return next_ym.start_date

    def to_date_range(self) -> DateRange:
        return DateRange(self.start_date, self.end_date_exclusive)

    @property
    def month_index(self) -> int:
        """Zero-based monotonic month index ``12 * (year - 1) + (month - 1)``."""
        return 12 * (self.year - 1) + (self.month - 1)

    @property
    def month_code(self) -> FuturesMonthCode:
        """Standard futures delivery :class:`FuturesMonthCode` for this calendar month."""
        from .prompts.enums import FuturesMonthCode

        return FuturesMonthCode.from_month(self.month)

    def offset(self, months: int) -> YearMonth:
        """Displace this calendar month by ``months`` using exact integer month-index arithmetic."""
        return self.shift_months(months)

    def shift_months(self, months: int) -> YearMonth:
        delta = _require_int(months, "months")
        total = self.month_index + delta
        new_year_zero, zero_month = divmod(total, 12)
        new_year = new_year_zero + 1
        if not (1 <= new_year <= 9999):
            from .exceptions import TenorOverflowError

            raise TenorOverflowError(
                f"YearMonth offset {months} overflows Gregorian bounds (1..9999), got year={new_year}.",
                requested_date=self,
            )
        return YearMonth(new_year, zero_month + 1)

    def code(self, year_digits: int = 2) -> str:
        """Format using standard futures month code plus 1-, 2-, or 4-digit year."""
        mc = self.month_code.value
        if year_digits == 1:
            return f"{mc}{self.year % 10}"
        if year_digits == 2:
            return f"{mc}{self.year % 100:02d}"
        if year_digits == 4:
            return f"{mc}{self.year:04d}"
        raise ValueError("year_digits must be 1, 2, or 4.")

    @property
    def quarter(self) -> YearQuarter:
        return YearQuarter(self.year, (self.month - 1) // 3 + 1)

    def __str__(self) -> str:
        return f"{self.year:04d}-{self.month:02d}"


@dataclass(frozen=True, slots=True, order=True)
class YearQuarter:
    """Absolute calendar quarter ``(year, quarter)`` where ``quarter in 1..4``."""

    year: int
    quarter: int

    def __post_init__(self) -> None:
        y = _require_int(self.year, "YearQuarter.year")
        q = _require_int(self.quarter, "YearQuarter.quarter")
        if not (1 <= y <= 9999):
            raise ValueError(f"YearQuarter.year must be in 1..9999, got {y}.")
        if not (1 <= q <= 4):
            raise ValueError(f"YearQuarter.quarter must be in 1..4, got {q}.")

    @classmethod
    def from_str(cls, text: str) -> YearQuarter:
        cleaned = _require_non_empty_str(text, "year_quarter").upper().replace("-", "")
        if (
            len(cleaned) == 6
            and cleaned[:4].isdigit()
            and cleaned[4] == "Q"
            and cleaned[5].isdigit()
        ):
            return cls(int(cleaned[:4]), int(cleaned[5]))
        raise ValueError(f"Expected 'YYYY-Q#' or 'YYYYQ#', got {text!r}.")

    @property
    def months(self) -> tuple[YearMonth, YearMonth, YearMonth]:
        first_m = (self.quarter - 1) * 3 + 1
        return (
            YearMonth(self.year, first_m),
            YearMonth(self.year, first_m + 1),
            YearMonth(self.year, first_m + 2),
        )

    def to_date_range(self) -> DateRange:
        m1, _, m3 = self.months
        return DateRange(m1.start_date, m3.end_date_exclusive)

    def offset(self, quarters: int) -> YearQuarter:
        """Displace this quarter by ``quarters`` using exact integer quarter-index arithmetic."""
        return self.shift_quarters(quarters)

    def shift_quarters(self, quarters: int) -> YearQuarter:
        delta = _require_int(quarters, "quarters")
        total = ((self.year - 1) * 4 + (self.quarter - 1)) + delta
        new_year_zero, zero_q = divmod(total, 4)
        new_year = new_year_zero + 1
        if not (1 <= new_year <= 9999):
            from .exceptions import TenorOverflowError

            raise TenorOverflowError(
                f"YearQuarter offset {quarters} overflows Gregorian bounds (1..9999), got year={new_year}.",
                requested_date=self,
            )
        return YearQuarter(new_year, zero_q + 1)

    def __str__(self) -> str:
        return f"{self.year:04d}-Q{self.quarter}"


@dataclass(frozen=True, slots=True)
class YearSeason:
    """Commodity-specific seasonal strip (e.g. European gas Summer Apr–Sep / Winter Oct–Mar)."""

    year: int
    season: str
    start_month: int = 4
    end_month: int = 9

    def __post_init__(self) -> None:
        y = _require_int(self.year, "YearSeason.year")
        sm = _require_int(self.start_month, "YearSeason.start_month")
        em = _require_int(self.end_month, "YearSeason.end_month")
        if not (1 <= y <= 9998):
            raise ValueError(f"YearSeason.year must be in 1..9998, got {y}.")
        if not (1 <= sm <= 12) or not (1 <= em <= 12):
            raise ValueError("start_month and end_month must lie in 1..12.")
        object.__setattr__(
            self, "season", _require_non_empty_str(self.season, "YearSeason.season")
        )

    @classmethod
    def european_gas_summer(cls, year: int) -> YearSeason:
        return cls(year=year, season="SUMMER", start_month=4, end_month=9)

    @classmethod
    def european_gas_winter(cls, year: int) -> YearSeason:
        return cls(year=year, season="WINTER", start_month=10, end_month=3)

    @classmethod
    def north_american_gas_injection(cls, year: int) -> YearSeason:
        return cls(year=year, season="INJECTION", start_month=4, end_month=10)

    @classmethod
    def north_american_gas_withdrawal(cls, year: int) -> YearSeason:
        return cls(year=year, season="WITHDRAWAL", start_month=11, end_month=3)

    @classmethod
    def crop_marketing_year(
        cls, year: int, *, start_month: int = 9, name: str = "MARKETING_YEAR"
    ) -> YearSeason:
        sm = _require_int(start_month, "start_month")
        end_m = 12 if sm == 1 else sm - 1
        return cls(year=year, season=name, start_month=sm, end_month=end_m)

    @property
    def months(self) -> tuple[YearMonth, ...]:
        start_ym = YearMonth(self.year, self.start_month)
        span = (self.end_month - self.start_month) % 12 + 1
        return tuple(start_ym.shift_months(k) for k in range(span))

    def to_date_range(self) -> DateRange:
        month_seq = self.months
        return DateRange(month_seq[0].start_date, month_seq[-1].end_date_exclusive)


# ---------------------------------------------------------------------------
# 7. Delivery Periods, Pricing Periods, and Trading Sessions
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DeliveryPeriod:
    """Physical commodity delivery period backed by a half-open ``DateRange`` or ``TimeInterval``."""

    interval: DateRange | TimeInterval
    commodity: str | None = None
    delivery_location: str | None = None
    timezone: str = "UTC"
    profile: str | None = None
    tenor_label: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.interval, (DateRange, TimeInterval)):
            raise TypeError(
                "DeliveryPeriod.interval must be a DateRange or TimeInterval."
            )
        if self.interval.is_empty():
            raise ValueError("DeliveryPeriod.interval must be non-empty.")
        tz_clean = _require_non_empty_str(self.timezone, "timezone")
        _validate_iana_timezone(tz_clean)
        object.__setattr__(self, "timezone", tz_clean)
        object.__setattr__(
            self, "commodity", _require_optional_str(self.commodity, "commodity")
        )
        object.__setattr__(
            self,
            "delivery_location",
            _require_optional_str(self.delivery_location, "delivery_location"),
        )
        object.__setattr__(
            self, "profile", _require_optional_str(self.profile, "profile")
        )
        object.__setattr__(
            self, "tenor_label", _require_optional_str(self.tenor_label, "tenor_label")
        )

    @property
    def start(self) -> date | UTCTimestamp:
        return self.interval.start

    @property
    def end(self) -> date | UTCTimestamp:
        return self.interval.end

    def to_utc_time_interval(
        self, *, day_start_time: time = time(0, 0)
    ) -> TimeInterval:
        """Project a ``DateRange`` delivery period into a DST-aware ``TimeInterval`` in ``self.timezone``."""
        if isinstance(self.interval, TimeInterval):
            return self.interval
        _require_exact_time(day_start_time, "day_start_time")
        start_utc = LocalTimestamp.from_parts(
            self.interval.start, day_start_time, self.timezone
        ).to_utc()
        end_utc = LocalTimestamp.from_parts(
            self.interval.end, day_start_time, self.timezone
        ).to_utc()
        return TimeInterval(start_utc, end_utc)


@dataclass(frozen=True, slots=True)
class PricingPeriod:
    """Commodity price-observation window over a half-open ``DateRange``."""

    date_range: DateRange
    calendar_id: str
    fixing_dates: tuple[FixingDate, ...] = ()
    convention: str = "all_business_days"

    def __post_init__(self) -> None:
        if not isinstance(self.date_range, DateRange) or self.date_range.is_empty():
            raise ValueError("PricingPeriod.date_range must be a non-empty DateRange.")
        object.__setattr__(
            self, "calendar_id", _require_non_empty_str(self.calendar_id, "calendar_id")
        )
        object.__setattr__(
            self, "convention", _require_non_empty_str(self.convention, "convention")
        )
        fix_tuple = tuple(self.fixing_dates)
        for fd in fix_tuple:
            if not isinstance(fd, FixingDate):
                raise TypeError(
                    "PricingPeriod.fixing_dates must contain FixingDate instances."
                )
            if not self.date_range.contains(fd.value):
                raise ValueError(
                    f"FixingDate {fd.value.isoformat()} lies outside half-open PricingPeriod [{self.date_range.start}, {self.date_range.end})."
                )
        raw_dates = [fd.value for fd in fix_tuple]
        if raw_dates != sorted(raw_dates) or len(raw_dates) != len(set(raw_dates)):
            raise ValueError(
                "PricingPeriod.fixing_dates must be strictly ascending without duplicates."
            )
        object.__setattr__(self, "fixing_dates", fix_tuple)


@dataclass(frozen=True, slots=True)
class SessionInterval:
    """Single non-empty intraday trading segment ``[start, end)``."""

    start: UTCTimestamp
    end: UTCTimestamp
    state: SessionState = SessionState.TRADING
    segment: str = "continuous"
    is_settlement_window: bool = False
    execution_allowed: bool | None = None
    order_entry_allowed: bool | None = None
    order_cancel_allowed: bool | None = None

    def __post_init__(self) -> None:
        for attribute in ("start", "end"):
            value = getattr(self, attribute)
            object.__setattr__(
                self,
                attribute,
                value if isinstance(value, UTCTimestamp) else UTCTimestamp(value),
            )
        if self.start >= self.end:
            raise InvalidSessionIntervalError(
                "SessionInterval must satisfy start < end.",
                requested_date=(self.start, self.end),
            )
        object.__setattr__(self, "state", SessionState.from_wire(self.state))
        object.__setattr__(
            self, "segment", _require_non_empty_str(self.segment, "segment")
        )
        if not isinstance(self.is_settlement_window, bool):
            raise TypeError("is_settlement_window must be a bool.")
        for attribute in (
            "execution_allowed",
            "order_entry_allowed",
            "order_cancel_allowed",
        ):
            value = getattr(self, attribute)
            if value is None:
                value = (
                    self.state == SessionState.TRADING
                    if attribute == "execution_allowed"
                    else self.state
                    in {
                        SessionState.PRE_OPEN,
                        SessionState.AUCTION,
                        SessionState.TRADING,
                    }
                )
            if type(value) is not bool:
                raise TypeError(f"{attribute} must be bool.")
            object.__setattr__(self, attribute, value)

    def to_time_interval(self) -> TimeInterval:
        return TimeInterval(self.start, self.end)

    def contains(self, timestamp: UTCTimestamp | datetime) -> bool:
        return self.to_time_interval().contains(timestamp)


@dataclass(frozen=True, slots=True, init=False)
class TradingSession:
    """Complete exchange trading session associated with an assigned ``TradeDate``."""

    trade_date: TradeDate
    exchange_id: str
    intervals: tuple[SessionInterval, ...]
    settlement_window: TimeInterval | None = None
    is_half_day: bool = False
    calendar_id: str = ""
    settlement_windows: tuple[TimeInterval, ...] = ()
    interruptions: tuple[TimeInterval, ...] = ()
    provenance: CalendarProvenance | None = None
    status: CalendarStatus = CalendarStatus.PROJECTED

    def __init__(
        self,
        trade_date: TradeDate | date,
        exchange_id: str | None = None,
        intervals: Iterable[SessionInterval] = (),
        settlement_window: TimeInterval | None = None,
        is_half_day: bool = False,
        *,
        calendar_id: str | None = None,
        settlement_windows: Iterable[TimeInterval] = (),
        interruptions: Iterable[TimeInterval] = (),
        provenance: CalendarProvenance | None = None,
        status: CalendarStatus | str | None = None,
    ) -> None:
        identifier = calendar_id if exchange_id is None else exchange_id
        if (
            exchange_id is not None
            and calendar_id is not None
            and exchange_id != calendar_id
        ):
            raise ValueError("exchange_id and calendar_id disagree.")
        assigned = (
            TradeDate(trade_date, identifier)
            if type(trade_date) is date
            else trade_date
        )
        windows = tuple(settlement_windows)
        if settlement_window is not None and settlement_window not in windows:
            windows = (settlement_window, *windows)
        source = (
            CalendarProvenance(
                "Unspecified session schedule", status=CalendarStatus.PROJECTED
            )
            if provenance is None
            else provenance
        )
        if not isinstance(source, CalendarProvenance):
            raise TypeError("provenance must be CalendarProvenance.")
        values = {
            "trade_date": assigned,
            "exchange_id": identifier,
            "calendar_id": identifier,
            "intervals": tuple(intervals),
            "settlement_window": settlement_window,
            "is_half_day": is_half_day,
            "settlement_windows": windows,
            "interruptions": tuple(interruptions),
            "provenance": source,
            "status": source.status
            if status is None
            else CalendarStatus.from_wire(status),
        }
        for attribute, value in values.items():
            object.__setattr__(self, attribute, value)
        self.__post_init__()

    def __post_init__(self) -> None:
        if not isinstance(self.trade_date, TradeDate):
            raise TypeError("TradingSession.trade_date must be a TradeDate.")
        object.__setattr__(
            self, "exchange_id", _require_non_empty_str(self.exchange_id, "exchange_id")
        )
        segs = tuple(self.intervals)
        if not segs:
            raise InvalidSessionError(
                "TradingSession requires at least one SessionInterval.",
                calendar_id=self.exchange_id,
            )
        for seg in segs:
            if not isinstance(seg, SessionInterval):
                raise TypeError(
                    "TradingSession.intervals must contain SessionInterval instances."
                )
        for prev, curr in itertools.pairwise(segs):
            if prev.end > curr.start:
                raise SessionOverlapError(
                    "TradingSession.intervals must be sorted and non-overlapping.",
                    calendar_id=self.exchange_id,
                    requested_date=self.trade_date.value,
                )
        object.__setattr__(self, "intervals", segs)
        if self.settlement_window is not None and (
            not isinstance(self.settlement_window, TimeInterval)
            or self.settlement_window.is_empty()
        ):
            raise ValueError(
                "settlement_window must be a non-empty TimeInterval when provided."
            )
        if not isinstance(self.is_half_day, bool):
            raise TypeError("is_half_day must be a bool.")
        for window in (*self.settlement_windows, *self.interruptions):
            if not isinstance(window, TimeInterval) or window.is_empty():
                raise InvalidSessionError(
                    "Session windows must be nonempty TimeIntervals."
                )
            if window.start < self.open_time or window.end > self.close_time:
                raise InvalidSessionError(
                    "Session windows must lie within the session envelope."
                )

    @property
    def open_time(self) -> UTCTimestamp:
        return self.intervals[0].start

    @property
    def close_time(self) -> UTCTimestamp:
        return self.intervals[-1].end

    def to_interval_set(self) -> IntervalSet:
        return IntervalSet(seg.to_time_interval() for seg in self.intervals)

    def contains(self, timestamp: UTCTimestamp | datetime) -> bool:
        return any(seg.contains(timestamp) for seg in self.intervals)


@dataclass(frozen=True, slots=True)
class SessionTemplate:
    """Reusable rule-based intraday or overnight session segment template."""

    name: str
    open_local: time
    close_local: time
    open_day_offset: int = 0
    close_day_offset: int = 0
    state: SessionState = SessionState.TRADING
    segment: str = "continuous"
    applicable_weekdays: WeekMask = WeekMask.MON_FRI
    is_settlement_window: bool = False
    execution_allowed: bool | None = None
    order_entry_allowed: bool | None = None
    order_cancel_allowed: bool | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "name", _require_non_empty_str(self.name, "SessionTemplate.name")
        )
        _require_exact_time(self.open_local, "open_local")
        _require_exact_time(self.close_local, "close_local")
        o_off = _require_int(self.open_day_offset, "open_day_offset")
        c_off = _require_int(self.close_day_offset, "close_day_offset")
        if (c_off, self.close_local) <= (o_off, self.open_local):
            raise ValueError(
                "SessionTemplate close offset/time must strictly follow open offset/time."
            )
        object.__setattr__(self, "state", SessionState.from_wire(self.state))
        object.__setattr__(
            self, "segment", _require_non_empty_str(self.segment, "segment")
        )
        if not isinstance(self.applicable_weekdays, WeekMask):
            raise TypeError("applicable_weekdays must be a WeekMask.")
        if not isinstance(self.is_settlement_window, bool):
            raise TypeError("is_settlement_window must be a bool.")
        for attribute in (
            "execution_allowed",
            "order_entry_allowed",
            "order_cancel_allowed",
        ):
            value = getattr(self, attribute)
            if value is not None and type(value) is not bool:
                raise TypeError(f"{attribute} must be bool or None.")

    def instantiate_interval(
        self, trade_date: date | TradeDate, tz_name: str
    ) -> SessionInterval:
        d = (
            trade_date.value
            if isinstance(trade_date, TradeDate)
            else _require_exact_date(trade_date, "trade_date")
        )
        start_utc = LocalTimestamp.from_parts(
            d + timedelta(days=self.open_day_offset),
            self.open_local,
            tz_name,
        ).to_utc(strict_dst=False)
        end_utc = LocalTimestamp.from_parts(
            d + timedelta(days=self.close_day_offset),
            self.close_local,
            tz_name,
        ).to_utc(strict_dst=False)
        return SessionInterval(
            start=start_utc,
            end=end_utc,
            state=self.state,
            segment=self.segment,
            is_settlement_window=self.is_settlement_window,
            execution_allowed=self.execution_allowed,
            order_entry_allowed=self.order_entry_allowed,
            order_cancel_allowed=self.order_cancel_allowed,
        )


# ---------------------------------------------------------------------------
# 8. Holidays, Holiday Rules, and Overrides
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, init=False)
class Holiday:
    """Provenance-bearing holiday, retaining the legacy observed ``date`` interface.

    Unattributed records default to PROJECTED. The holiday engine independently
    checks authority, publication visibility and calendar scope before accepting
    a CONFIRMED classification.
    """

    date: _Date
    name: str
    calendar_id: str | None = None
    holiday_type: HolidayType = HolidayType.NATIONAL
    is_half_day: bool = False
    early_close: time | None = None
    observed_for: _Date | None = None
    holiday_id: str | None = None
    nominal_date: _Date | None = None
    observed_date: _Date | None = None
    jurisdiction: str | None = None
    status: CalendarStatus = CalendarStatus.PROJECTED
    published_at: datetime | None = None
    provenance: CalendarProvenance | None = None
    calendar_type: CalendarType | None = None
    is_working_day: bool = False

    def __init__(
        self,
        date: _Date | None = None,
        name: str = "",
        calendar_id: str | None = None,
        holiday_type: HolidayType | str = HolidayType.NATIONAL,
        is_half_day: bool = False,
        early_close: time | None = None,
        observed_for: _Date | None = None,
        *,
        holiday_id: str | None = None,
        nominal_date: _Date | None = None,
        observed_date: _Date | None = None,
        jurisdiction: str | None = None,
        status: CalendarStatus | str = CalendarStatus.PROJECTED,
        published_at: datetime | UTCTimestamp | None = None,
        provenance: CalendarProvenance | None = None,
        calendar_type: CalendarType | str | None = None,
        is_working_day: bool = False,
    ) -> None:
        observed = observed_date if date is None else date
        if date is not None and observed_date is not None and date != observed_date:
            raise ValueError("date and observed_date disagree.")
        nominal = (
            nominal_date
            if nominal_date is not None
            else observed_for
            if observed_for is not None
            else observed
        )
        if observed_for is not None and observed_for != nominal:
            raise ValueError("observed_for and nominal_date disagree.")
        values = {
            "date": observed,
            "name": name,
            "calendar_id": calendar_id,
            "holiday_type": holiday_type,
            "is_half_day": is_half_day,
            "early_close": early_close,
            "observed_for": nominal if nominal != observed else None,
            "holiday_id": holiday_id,
            "nominal_date": nominal,
            "observed_date": observed,
            "jurisdiction": jurisdiction,
            "status": status,
            "published_at": published_at,
            "provenance": provenance,
            "calendar_type": calendar_type,
            "is_working_day": is_working_day,
        }
        for key, value in values.items():
            object.__setattr__(self, key, value)
        self.__post_init__()

    def __post_init__(self) -> None:
        _require_exact_date(self.date, "Holiday.date")
        object.__setattr__(
            self, "name", _require_non_empty_str(self.name, "Holiday.name")
        )
        object.__setattr__(
            self, "calendar_id", _require_optional_str(self.calendar_id, "calendar_id")
        )
        object.__setattr__(
            self, "holiday_type", HolidayType.from_wire(self.holiday_type)
        )
        if not isinstance(self.is_half_day, bool):
            raise TypeError("is_half_day must be a bool.")
        if self.early_close is not None:
            _require_exact_time(self.early_close, "early_close")
        if self.observed_for is not None:
            _require_exact_date(self.observed_for, "observed_for")
        nominal_date = _require_exact_date(self.nominal_date, "nominal_date")
        _require_exact_date(self.observed_date, "observed_date")
        identifier = (
            f"{self.calendar_id or 'unassigned'}:{self.name}:{nominal_date.isoformat()}"
            if self.holiday_id is None
            else self.holiday_id
        )
        object.__setattr__(
            self, "holiday_id", _require_non_empty_str(identifier, "holiday_id")
        )
        object.__setattr__(
            self,
            "jurisdiction",
            _require_optional_str(self.jurisdiction, "jurisdiction"),
        )
        object.__setattr__(self, "status", CalendarStatus.from_wire(self.status))
        if self.calendar_type is not None:
            object.__setattr__(
                self, "calendar_type", CalendarType.from_wire(self.calendar_type)
            )
        if self.published_at is not None:
            published = (
                self.published_at
                if isinstance(self.published_at, UTCTimestamp)
                else UTCTimestamp(self.published_at)
            )
            object.__setattr__(self, "published_at", published.value)
        provenance = (
            CalendarProvenance(
                "Unspecified holiday source", status=CalendarStatus.PROJECTED
            )
            if self.provenance is None
            else self.provenance
        )
        if not isinstance(provenance, CalendarProvenance):
            raise TypeError("provenance must be CalendarProvenance.")
        object.__setattr__(self, "provenance", provenance)
        if type(self.is_working_day) is not bool:
            raise TypeError("is_working_day must be bool.")


@dataclass(frozen=True, slots=True)
class HolidayRule:
    """Declarative recurring holiday specification (fixed date, nth weekday, or Easter offset)."""

    name: str
    month: int | None = None
    day: int | None = None
    weekday: int | None = None
    occurrence: int | None = None
    easter_offset_days: int | None = None
    observance: ObservancePolicy = ObservancePolicy.NONE
    start_year: int | None = None
    end_year: int | None = None
    holiday_type: HolidayType = HolidayType.NATIONAL
    is_half_day: bool = False
    early_close: time | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "name", _require_non_empty_str(self.name, "HolidayRule.name")
        )
        has_fixed = (
            self.month is not None
            and self.day is not None
            and self.weekday is None
            and self.occurrence is None
            and self.easter_offset_days is None
        )
        has_nth = (
            self.month is not None
            and self.day is None
            and self.weekday is not None
            and self.occurrence is not None
            and self.easter_offset_days is None
        )
        has_easter = (
            self.easter_offset_days is not None
            and self.month is None
            and self.day is None
            and self.weekday is None
            and self.occurrence is None
        )
        if (has_fixed + has_nth + has_easter) != 1:
            raise InvalidHolidayRuleError(
                "HolidayRule must specify exactly one rule form: (month, day), (month, weekday, occurrence), or easter_offset_days.",
                calculation_rule=self.name,
            )
        if self.month is not None:
            m = _require_int(self.month, "month")
            if not (1 <= m <= 12):
                raise ValueError(f"month must be in 1..12, got {m}.")
        if self.day is not None:
            d_val = _require_int(self.day, "day")
            if not (1 <= d_val <= 31):
                raise ValueError(f"day must be in 1..31, got {d_val}.")
        if self.weekday is not None:
            w = _require_int(self.weekday, "weekday")
            if not (0 <= w <= 6):
                raise ValueError(f"weekday must be in 0..6, got {w}.")
        if self.occurrence is not None:
            occ = _require_int(self.occurrence, "occurrence")
            if occ == 0 or abs(occ) > 5:
                raise ValueError(f"occurrence must be in 1..5 or -5..-1, got {occ}.")
        if self.easter_offset_days is not None:
            _require_int(self.easter_offset_days, "easter_offset_days")
        object.__setattr__(
            self, "observance", ObservancePolicy.from_wire(self.observance)
        )
        object.__setattr__(
            self, "holiday_type", HolidayType.from_wire(self.holiday_type)
        )
        if self.start_year is not None:
            _require_int(self.start_year, "start_year")
        if self.end_year is not None:
            _require_int(self.end_year, "end_year")
        if (
            self.start_year is not None
            and self.end_year is not None
            and self.start_year > self.end_year
        ):
            raise ValueError("HolidayRule start_year cannot exceed end_year.")
        if self.early_close is not None:
            _require_exact_time(self.early_close, "early_close")

    def resolve_year(
        self, year: int, *, calendar_id: str | None = None
    ) -> Holiday | None:
        y = _require_int(year, "year")
        if self.start_year is not None and y < self.start_year:
            return None
        if self.end_year is not None and y > self.end_year:
            return None
        if self.easter_offset_days is not None:
            raw_d = _gregorian_easter(y) + timedelta(days=self.easter_offset_days)
        elif self.day is not None:
            assert self.month is not None
            try:
                raw_d = date(y, self.month, self.day)
            except ValueError:
                return None
        else:
            assert (
                self.month is not None
                and self.weekday is not None
                and self.occurrence is not None
            )
            raw_d = _nth_weekday_of_month(y, self.month, self.weekday, self.occurrence)

        obs_d = raw_d
        wd = raw_d.weekday()
        if self.observance == ObservancePolicy.NEAREST_WEEKDAY:
            if wd == 5:
                obs_d = raw_d - timedelta(days=1)
            elif wd == 6:
                obs_d = raw_d + timedelta(days=1)
        elif self.observance in (
            ObservancePolicy.NEXT_WEEKDAY,
            ObservancePolicy.SUBSTITUTE_DAY,
        ):
            if wd == 5:
                obs_d = raw_d + timedelta(days=2)
            elif wd == 6:
                obs_d = raw_d + timedelta(days=1)
        elif self.observance == ObservancePolicy.PREVIOUS_WEEKDAY:
            if wd == 5:
                obs_d = raw_d - timedelta(days=1)
            elif wd == 6:
                obs_d = raw_d - timedelta(days=2)

        return Holiday(
            date=obs_d,
            name=self.name,
            calendar_id=calendar_id,
            holiday_type=self.holiday_type,
            is_half_day=self.is_half_day,
            early_close=self.early_close,
            observed_for=raw_d if obs_d != raw_d else None,
        )


@dataclass(frozen=True, slots=True)
class HolidayOverride:
    """Exceptional single-date holiday closure, reopening, or early/late adjustment."""

    date: date
    override_type: OverrideType
    name: str
    early_close: time | None = None
    late_open: time | None = None
    reason: str | None = None

    def __post_init__(self) -> None:
        _require_exact_date(self.date, "HolidayOverride.date")
        ot = OverrideType.from_wire(self.override_type)
        object.__setattr__(self, "override_type", ot)
        object.__setattr__(
            self, "name", _require_non_empty_str(self.name, "HolidayOverride.name")
        )
        if self.early_close is not None:
            _require_exact_time(self.early_close, "early_close")
        if self.late_open is not None:
            _require_exact_time(self.late_open, "late_open")
        if ot == OverrideType.EARLY_CLOSE and self.early_close is None:
            raise ValueError(
                "HolidayOverride with override_type='early_close' requires early_close time."
            )
        if ot == OverrideType.LATE_OPEN and self.late_open is None:
            raise ValueError(
                "HolidayOverride with override_type='late_open' requires late_open time."
            )
        object.__setattr__(self, "reason", _require_optional_str(self.reason, "reason"))


# ---------------------------------------------------------------------------
# 9. Contract Tenors, Lifecycle Events, and Declarative Date Rules
# ---------------------------------------------------------------------------


_VALID_DATE_RULE_ANCHORS = {
    "start_of_month",
    "end_of_month",
    "start_of_delivery",
    "end_of_delivery",
    "nth_weekday",
    "day_of_month",
}


@dataclass(frozen=True, slots=True)
class ContractTenor:
    """Contract maturity representation across monthly, quarterly, seasonal, or daily strips."""

    period: YearMonth | YearQuarter | YearSeason | DateRange | date
    tenor_type: TenorType = TenorType.MONTHLY
    prompt_offset: int | None = None
    label: str | None = None

    def __post_init__(self) -> None:
        if (
            not isinstance(self.period, (YearMonth, YearQuarter, YearSeason, DateRange))
            and type(self.period) is not date
        ):
            raise TypeError(
                f"ContractTenor.period must be YearMonth, YearQuarter, YearSeason, DateRange, or date, got {type(self.period).__name__}."
            )
        object.__setattr__(self, "tenor_type", TenorType.from_wire(self.tenor_type))
        if self.prompt_offset is not None:
            _require_int(self.prompt_offset, "prompt_offset")
        object.__setattr__(self, "label", _require_optional_str(self.label, "label"))

    @classmethod
    def from_year_month(
        cls, ym: YearMonth | str, *, label: str | None = None
    ) -> ContractTenor:
        parsed = YearMonth.from_str(ym) if isinstance(ym, str) else ym
        return cls(
            period=parsed, tenor_type=TenorType.MONTHLY, label=label or str(parsed)
        )

    @classmethod
    def from_year_quarter(
        cls, yq: YearQuarter | str, *, label: str | None = None
    ) -> ContractTenor:
        parsed = YearQuarter.from_str(yq) if isinstance(yq, str) else yq
        return cls(
            period=parsed, tenor_type=TenorType.QUARTERLY, label=label or str(parsed)
        )

    @classmethod
    def from_year_season(
        cls, ys: YearSeason, *, label: str | None = None
    ) -> ContractTenor:
        return cls(
            period=ys,
            tenor_type=TenorType.SEASONAL,
            label=label or f"{ys.season}-{ys.year}",
        )

    def to_date_range(self) -> DateRange:
        if isinstance(self.period, DateRange):
            return self.period
        if type(self.period) is date:
            return DateRange(self.period, self.period + timedelta(days=1))
        return self.period.to_date_range()  # type: ignore[union-attr]


@dataclass(frozen=True, slots=True)
class ContractEvent:
    """Contract lifecycle event (e.g. last trade, first notice, final settlement, option expiry)."""

    event_type: str
    date: date
    timestamp: UTCTimestamp | None = None
    tenor: ContractTenor | None = None
    calendar_id: str | None = None
    description: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "event_type", _require_non_empty_str(self.event_type, "event_type")
        )
        _require_exact_date(self.date, "ContractEvent.date")
        if self.timestamp is not None and not isinstance(self.timestamp, UTCTimestamp):
            raise TypeError("ContractEvent.timestamp must be a UTCTimestamp or None.")
        if self.tenor is not None and not isinstance(self.tenor, ContractTenor):
            raise TypeError("ContractEvent.tenor must be a ContractTenor or None.")
        object.__setattr__(
            self, "calendar_id", _require_optional_str(self.calendar_id, "calendar_id")
        )
        object.__setattr__(
            self, "description", _require_optional_str(self.description, "description")
        )


@dataclass(frozen=True, slots=True)
class DateRule:
    """Declarative rule computing a contract lifecycle or fixing date relative to a delivery period."""

    name: str
    anchor: str
    rule_type: DateRuleType = DateRuleType.RELATIVE
    month_offset: int = 0
    day_of_month: int | None = None
    weekday: int | None = None
    nth_occurrence: int | None = None
    calendar_day_offset: int = 0
    business_day_offset: int = 0
    roll_convention: BusinessDayConvention = BusinessDayConvention.PRECEDING

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "name", _require_non_empty_str(self.name, "DateRule.name")
        )
        anc = _require_non_empty_str(self.anchor, "anchor").lower()
        if anc not in _VALID_DATE_RULE_ANCHORS:
            raise InvalidDateRuleError(
                f"DateRule.anchor must be one of {sorted(_VALID_DATE_RULE_ANCHORS)}, got {self.anchor!r}.",
                calculation_rule=self.name,
            )
        object.__setattr__(self, "anchor", anc)
        object.__setattr__(self, "rule_type", DateRuleType.from_wire(self.rule_type))
        _require_int(self.month_offset, "month_offset")
        _require_int(self.calendar_day_offset, "calendar_day_offset")
        _require_int(self.business_day_offset, "business_day_offset")
        if anc == "day_of_month" and (
            self.day_of_month is None
            or not (1 <= _require_int(self.day_of_month, "day_of_month") <= 31)
        ):
            raise ValueError("anchor='day_of_month' requires day_of_month in 1..31.")
        if anc == "nth_weekday":
            if self.weekday is None or self.nth_occurrence is None:
                raise ValueError(
                    "anchor='nth_weekday' requires weekday and nth_occurrence."
                )
            if not (0 <= _require_int(self.weekday, "weekday") <= 6):
                raise ValueError("weekday must lie in 0..6.")
            occ = _require_int(self.nth_occurrence, "nth_occurrence")
            if occ == 0 or abs(occ) > 5:
                raise ValueError("nth_occurrence must lie in 1..5 or -5..-1.")
        object.__setattr__(
            self,
            "roll_convention",
            BusinessDayConvention.from_wire(self.roll_convention),
        )


# ---------------------------------------------------------------------------
# 10. Calendar Overrides, Definitions, Snapshots, Queries, and Results
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CalendarOverride:
    """Versioned amendment to a calendar's holiday or trading-session schedule."""

    effective_date: date
    reason: str
    override_type: OverrideType = OverrideType.CLOSURE
    holiday_override: HolidayOverride | None = None
    session_overrides: tuple[SessionTemplate, ...] | None = None
    published_at: UTCTimestamp | None = None
    amendment_version: str | None = None

    def __post_init__(self) -> None:
        _require_exact_date(self.effective_date, "CalendarOverride.effective_date")
        object.__setattr__(
            self,
            "reason",
            _require_non_empty_str(self.reason, "CalendarOverride.reason"),
        )
        ot = OverrideType.from_wire(self.override_type)
        object.__setattr__(self, "override_type", ot)
        if self.holiday_override is not None:
            if not isinstance(self.holiday_override, HolidayOverride):
                raise TypeError("holiday_override must be a HolidayOverride or None.")
            if self.holiday_override.date != self.effective_date:
                raise ValueError(
                    "holiday_override.date must match CalendarOverride.effective_date."
                )
        if self.session_overrides is not None:
            sess = tuple(self.session_overrides)
            if not all(isinstance(t, SessionTemplate) for t in sess):
                raise TypeError(
                    "session_overrides must contain SessionTemplate instances."
                )
            object.__setattr__(self, "session_overrides", sess)
        if ot == OverrideType.SESSION_AMENDMENT and not self.session_overrides:
            raise ValueError(
                "CalendarOverride with override_type='session_amendment' requires session_overrides."
            )
        if self.published_at is not None and not isinstance(
            self.published_at, UTCTimestamp
        ):
            raise TypeError("published_at must be a UTCTimestamp or None.")
        object.__setattr__(
            self,
            "amendment_version",
            _require_optional_str(self.amendment_version, "amendment_version"),
        )


@dataclass(frozen=True, slots=True)
class CalendarDefinition:
    """Complete immutable rule-based calendar specification."""

    calendar_id: str
    name: str
    calendar_type: CalendarType
    timezone: str
    weekmask: WeekMask
    holiday_rules: tuple[HolidayRule, ...]
    session_templates: tuple[SessionTemplate, ...]
    overrides: tuple[CalendarOverride, ...]
    valid_from: date
    valid_to: date | None
    version: str
    provenance: CalendarProvenance

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "calendar_id", _require_non_empty_str(self.calendar_id, "calendar_id")
        )
        object.__setattr__(self, "name", _require_non_empty_str(self.name, "name"))
        object.__setattr__(
            self, "calendar_type", CalendarType.from_wire(self.calendar_type)
        )
        tz_clean = _require_non_empty_str(self.timezone, "timezone")
        _validate_iana_timezone(tz_clean)
        object.__setattr__(self, "timezone", tz_clean)
        if not isinstance(self.weekmask, WeekMask):
            raise TypeError("weekmask must be a WeekMask.")
        hr_tuple = tuple(self.holiday_rules)
        if not all(isinstance(r, HolidayRule) for r in hr_tuple):
            raise TypeError("holiday_rules must contain HolidayRule instances.")
        object.__setattr__(self, "holiday_rules", hr_tuple)
        st_tuple = tuple(self.session_templates)
        if not all(isinstance(s, SessionTemplate) for s in st_tuple):
            raise TypeError("session_templates must contain SessionTemplate instances.")
        object.__setattr__(self, "session_templates", st_tuple)
        ov_tuple = tuple(self.overrides)
        if not all(isinstance(o, CalendarOverride) for o in ov_tuple):
            raise TypeError("overrides must contain CalendarOverride instances.")
        object.__setattr__(self, "overrides", ov_tuple)
        _require_exact_date(self.valid_from, "valid_from")
        if self.valid_to is not None:
            _require_exact_date(self.valid_to, "valid_to")
            if self.valid_from > self.valid_to:
                raise InvalidCalendarError(
                    "CalendarDefinition valid_from cannot exceed valid_to.",
                    calendar_id=self.calendar_id,
                    version=self.version,
                )
        object.__setattr__(
            self, "version", _require_non_empty_str(self.version, "version")
        )
        if not isinstance(self.provenance, CalendarProvenance):
            raise TypeError("provenance must be a CalendarProvenance.")

    def _active_overrides(
        self, as_of: UTCTimestamp | None = None
    ) -> tuple[CalendarOverride, ...]:
        if as_of is None:
            return self.overrides
        return tuple(
            ov
            for ov in self.overrides
            if ov.published_at is None or ov.published_at <= as_of
        )

    def holidays_for_year(
        self,
        year: int,
        *,
        as_of: UTCTimestamp | None = None,
    ) -> dict[date, Holiday]:
        """Evaluate recurring ``holiday_rules`` and applicable ``overrides`` for ``year`` on demand."""
        y = _require_int(year, "year")
        resolved: dict[date, Holiday] = {}
        for candidate_year in (y - 1, y, y + 1):
            if candidate_year < 1583 or candidate_year > 9999:
                continue
            for rule in self.holiday_rules:
                hol = rule.resolve_year(candidate_year, calendar_id=self.calendar_id)
                if hol is not None and hol.date.year == y:
                    resolved[hol.date] = hol
        for ov in self._active_overrides(as_of):
            if ov.effective_date.year != y:
                continue
            if ov.override_type in (
                OverrideType.CLOSURE,
                OverrideType.HOLIDAY_REPLACEMENT,
            ):
                resolved[ov.effective_date] = Holiday(
                    date=ov.effective_date,
                    name=ov.holiday_override.name if ov.holiday_override else ov.reason,
                    calendar_id=self.calendar_id,
                    holiday_type=HolidayType.EMERGENCY,
                )
            elif ov.override_type == OverrideType.REOPENING:
                resolved.pop(ov.effective_date, None)
            elif ov.override_type == OverrideType.EARLY_CLOSE:
                resolved[ov.effective_date] = Holiday(
                    date=ov.effective_date,
                    name=ov.holiday_override.name if ov.holiday_override else ov.reason,
                    calendar_id=self.calendar_id,
                    holiday_type=HolidayType.EXCHANGE,
                    is_half_day=True,
                    early_close=ov.holiday_override.early_close
                    if ov.holiday_override
                    else None,
                )
            elif ov.holiday_override is not None:
                ho = ov.holiday_override
                if ho.override_type in (
                    OverrideType.CLOSURE,
                    OverrideType.HOLIDAY_REPLACEMENT,
                ):
                    resolved[ho.date] = Holiday(
                        date=ho.date,
                        name=ho.name,
                        calendar_id=self.calendar_id,
                        holiday_type=HolidayType.EMERGENCY,
                    )
                elif ho.override_type == OverrideType.REOPENING:
                    resolved.pop(ho.date, None)
        return resolved

    def is_holiday(self, target: date, *, as_of: UTCTimestamp | None = None) -> bool:
        d = _require_exact_date(target, "target")
        hol = self.holidays_for_year(d.year, as_of=as_of).get(d)
        return hol is not None and not hol.is_half_day

    def is_business_day(
        self, target: date, *, as_of: UTCTimestamp | None = None
    ) -> bool:
        d = _require_exact_date(target, "target")
        if d < self.valid_from or (self.valid_to is not None and d > self.valid_to):
            raise DateOutOfRangeError(
                f"Date {d.isoformat()} lies outside CalendarDefinition {self.calendar_id!r} validity "
                f"[{self.valid_from.isoformat()}, {self.valid_to.isoformat() if self.valid_to else 'open'}].",
                calendar_id=self.calendar_id,
                requested_date=d,
                version=self.version,
            )
        for ov in self._active_overrides(as_of):
            if ov.effective_date == d and ov.override_type == OverrideType.REOPENING:
                return True
            if ov.effective_date == d and ov.override_type == OverrideType.CLOSURE:
                return False
        if not self.weekmask.is_working_weekday(d.weekday()):
            return False
        return not self.is_holiday(d, as_of=as_of)

    def definition_hash(self, *, as_of: UTCTimestamp | None = None) -> str:
        """Compute a deterministic SHA-256 digest of this rule definition and active overrides."""
        payload = {
            "calendar_id": self.calendar_id,
            "name": self.name,
            "calendar_type": self.calendar_type.to_wire(),
            "timezone": self.timezone,
            "weekmask": self.weekmask.to_bitstring(),
            "valid_from": self.valid_from.isoformat(),
            "valid_to": self.valid_to.isoformat() if self.valid_to else None,
            "version": self.version,
            "holiday_rules": [
                {
                    "name": r.name,
                    "month": r.month,
                    "day": r.day,
                    "weekday": r.weekday,
                    "occurrence": r.occurrence,
                    "easter_offset_days": r.easter_offset_days,
                    "observance": r.observance.to_wire(),
                    "holiday_type": r.holiday_type.to_wire(),
                    "start_year": r.start_year,
                    "end_year": r.end_year,
                    "is_half_day": r.is_half_day,
                    "early_close": r.early_close.isoformat() if r.early_close else None,
                }
                for r in self.holiday_rules
            ],
            "session_templates": [
                {
                    "name": s.name,
                    "open_local": s.open_local.isoformat(),
                    "close_local": s.close_local.isoformat(),
                    "open_day_offset": s.open_day_offset,
                    "close_day_offset": s.close_day_offset,
                    "state": s.state.to_wire(),
                    "segment": s.segment,
                    "weekdays": s.applicable_weekdays.to_bitstring(),
                    "is_settlement_window": s.is_settlement_window,
                }
                for s in self.session_templates
            ],
            "overrides": [
                {
                    "effective_date": o.effective_date.isoformat(),
                    "reason": o.reason,
                    "override_type": o.override_type.to_wire(),
                    "amendment_version": o.amendment_version,
                    "holiday_override": (
                        {
                            "override_type": o.holiday_override.override_type.to_wire(),
                            "name": o.holiday_override.name,
                            "early_close": o.holiday_override.early_close.isoformat()
                            if o.holiday_override.early_close
                            else None,
                            "late_open": o.holiday_override.late_open.isoformat()
                            if o.holiday_override.late_open
                            else None,
                        }
                        if o.holiday_override
                        else None
                    ),
                }
                for o in self._active_overrides(as_of)
            ],
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
        return hashlib.sha256(canonical).hexdigest()

    def snapshot(self, as_of: UTCTimestamp) -> CalendarSnapshot:
        if not isinstance(as_of, UTCTimestamp):
            raise TypeError("as_of must be a UTCTimestamp.")
        active_ovs = self._active_overrides(as_of)
        return CalendarSnapshot(
            definition=self,
            as_of=as_of,
            effective_overrides=active_ovs,
            snapshot_hash=self.definition_hash(as_of=as_of),
        )


@dataclass(frozen=True, slots=True)
class CalendarSnapshot:
    """Point-in-time calendar view freezing only overrides published at or before ``as_of``."""

    definition: CalendarDefinition
    as_of: UTCTimestamp
    effective_overrides: tuple[CalendarOverride, ...]
    snapshot_hash: str

    def __post_init__(self) -> None:
        if not isinstance(self.definition, CalendarDefinition):
            raise TypeError("definition must be a CalendarDefinition.")
        if not isinstance(self.as_of, UTCTimestamp):
            raise TypeError("as_of must be a UTCTimestamp.")
        ov_tuple = tuple(self.effective_overrides)
        if not all(isinstance(o, CalendarOverride) for o in ov_tuple):
            raise TypeError(
                "effective_overrides must contain CalendarOverride instances."
            )
        object.__setattr__(self, "effective_overrides", ov_tuple)
        object.__setattr__(
            self,
            "snapshot_hash",
            _require_non_empty_str(self.snapshot_hash, "snapshot_hash"),
        )

    @property
    def calendar_id(self) -> str:
        return self.definition.calendar_id

    @property
    def version(self) -> str:
        return self.definition.version

    def is_holiday(self, target: date) -> bool:
        return self.definition.is_holiday(target, as_of=self.as_of)

    def is_business_day(self, target: date) -> bool:
        return self.definition.is_business_day(target, as_of=self.as_of)


_VALID_QUERY_OPERATIONS = {
    "is_business_day",
    "business_days",
    "shift_business_days",
    "holidays",
    "trading_session",
    "resolve_date_rule",
}


@dataclass(frozen=True, slots=True)
class CalendarQuery:
    """Immutable declarative calendar calculation request."""

    calendar_id: str
    operation: str
    target_date: date | None = None
    date_range: DateRange | None = None
    offset: BusinessDayOffset | CalendarDayOffset | None = None
    date_rule: DateRule | None = None
    as_of: UTCTimestamp | None = None
    policy: CalculationPolicy = CalculationPolicy.STRICT
    missing_data_policy: MissingDataPolicy = MissingDataPolicy.RAISE
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "calendar_id", _require_non_empty_str(self.calendar_id, "calendar_id")
        )
        op = _require_non_empty_str(self.operation, "operation").lower()
        if op not in _VALID_QUERY_OPERATIONS:
            raise ValueError(
                f"Unsupported CalendarQuery.operation {self.operation!r}; expected {sorted(_VALID_QUERY_OPERATIONS)}."
            )
        object.__setattr__(self, "operation", op)
        if self.target_date is not None:
            _require_exact_date(self.target_date, "target_date")
        if self.date_range is not None and not isinstance(self.date_range, DateRange):
            raise TypeError("date_range must be a DateRange or None.")
        if self.offset is not None and not isinstance(
            self.offset, (BusinessDayOffset, CalendarDayOffset)
        ):
            raise TypeError(
                "offset must be a BusinessDayOffset, CalendarDayOffset, or None."
            )
        if self.date_rule is not None and not isinstance(self.date_rule, DateRule):
            raise TypeError("date_rule must be a DateRule or None.")
        if self.as_of is not None and not isinstance(self.as_of, UTCTimestamp):
            raise TypeError("as_of must be a UTCTimestamp or None.")
        object.__setattr__(self, "policy", CalculationPolicy.from_wire(self.policy))
        object.__setattr__(
            self,
            "missing_data_policy",
            MissingDataPolicy.from_wire(self.missing_data_policy),
        )
        if not isinstance(self.parameters, Mapping):
            raise TypeError("parameters must be a mapping.")
        object.__setattr__(self, "parameters", MappingProxyType(dict(self.parameters)))


@dataclass(frozen=True, slots=True)
class CalculationStep:
    """An immutable, ordered explanation step with data-only inputs and outputs."""

    index: int
    method: str
    inputs: Mapping[str, Any] = field(default_factory=dict)
    parameters: Mapping[str, Any] = field(default_factory=dict)
    output: Any = None
    calendar_id: str | None = None
    calendar_version: str | None = None
    source_ids: tuple[str, ...] = ()
    status: str = "calculated"
    reason: str | None = None
    content_hash: str = field(init=False)

    def __post_init__(self) -> None:
        from .provenance import audit_content_hash, freeze_audit_value

        if type(self.index) is not int or self.index < 0:
            raise ValueError("Calculation step indices must be nonnegative integers.")
        object.__setattr__(
            self, "method", _require_non_empty_str(self.method, "method")
        )
        if self.status not in {"calculated", "applied", "rejected", "warning"}:
            raise ValueError("Unknown calculation-step status.")
        for attribute in ("inputs", "parameters"):
            if not isinstance(getattr(self, attribute), Mapping):
                raise TypeError(f"{attribute} must be a mapping.")
            object.__setattr__(
                self, attribute, freeze_audit_value(getattr(self, attribute))
            )
        object.__setattr__(self, "output", freeze_audit_value(self.output))
        for attribute in ("calendar_id", "calendar_version", "reason"):
            object.__setattr__(
                self,
                attribute,
                _require_optional_str(getattr(self, attribute), attribute),
            )
        if isinstance(self.source_ids, str):
            raise TypeError("source_ids must be a sequence.")
        object.__setattr__(
            self,
            "source_ids",
            tuple(
                _require_non_empty_str(value, "source_id") for value in self.source_ids
            ),
        )
        object.__setattr__(self, "content_hash", audit_content_hash(self))


@dataclass(frozen=True, slots=True)
class CalendarResult:
    """Auditable calendar calculation result paired with provenance metadata."""

    value: Any
    query: CalendarQuery | None = None
    calendar_id: str = ""
    calendar_version: str = ""
    definition_hash: str | None = None
    timezone: str | None = None
    as_of: UTCTimestamp | None = None
    applied_overrides: tuple[CalendarOverride, ...] = ()
    warnings: tuple[str, ...] = ()
    calculation_method: str = ""
    calculation_trace: tuple[CalculationStep, ...] = ()
    timezone_data_version: str | None = None
    is_projected: bool = False
    provenance: tuple[CalendarProvenance, ...] = ()
    policy_hash: str | None = None
    registry_hash: str | None = None
    result_hash: str = field(init=False)

    def __post_init__(self) -> None:
        from .provenance import audit_content_hash, freeze_audit_value, merge_provenance

        if self.query is not None and not isinstance(self.query, CalendarQuery):
            raise TypeError("query must be a CalendarQuery or None.")
        object.__setattr__(
            self, "calendar_id", _require_non_empty_str(self.calendar_id, "calendar_id")
        )
        object.__setattr__(
            self,
            "calendar_version",
            _require_non_empty_str(self.calendar_version, "calendar_version"),
        )
        for attribute in (
            "definition_hash",
            "policy_hash",
            "registry_hash",
            "timezone",
            "timezone_data_version",
        ):
            object.__setattr__(
                self,
                attribute,
                _require_optional_str(getattr(self, attribute), attribute),
            )
        if self.timezone is not None:
            _validate_iana_timezone(self.timezone)
        if self.as_of is not None:
            object.__setattr__(
                self,
                "as_of",
                self.as_of
                if isinstance(self.as_of, UTCTimestamp)
                else UTCTimestamp(self.as_of),
            )
        if self.query is not None and self.query.as_of is not None:
            if self.as_of is not None and self.as_of != self.query.as_of:
                raise ValueError(
                    "CalendarResult and CalendarQuery as_of contexts disagree."
                )
            object.__setattr__(self, "as_of", self.query.as_of)
        if self.query is not None:
            object.__setattr__(self, "query", freeze_audit_value(self.query))
        method = self.calculation_method or (
            self.query.operation if self.query is not None else ""
        )
        object.__setattr__(
            self,
            "calculation_method",
            _require_non_empty_str(method, "calculation_method"),
        )
        trace = tuple(self.calculation_trace)
        if any(
            not isinstance(step, CalculationStep) or step.index != index
            for index, step in enumerate(trace)
        ):
            raise ValueError(
                "Calculation trace must contain consecutively indexed CalculationStep records."
            )
        sources = merge_provenance(self.provenance)
        if self.as_of is not None and any(
            source.published_at is not None and source.published_at > self.as_of
            for source in sources
        ):
            from .exceptions import HistoricalDataUnavailableError

            raise HistoricalDataUnavailableError(
                "Audit provenance contains a source published after as_of."
            )
        identifiers = {source.source_id for source in sources}
        if any(set(step.source_ids) - identifiers for step in trace):
            raise ValueError("Trace contains an unreferenced provenance source_id.")
        if type(self.is_projected) is not bool:
            raise TypeError("is_projected must be bool.")
        object.__setattr__(
            self,
            "is_projected",
            self.is_projected
            or any(
                source.status not in {CalendarStatus.CONFIRMED, CalendarStatus.REVISED}
                for source in sources
            ),
        )
        object.__setattr__(self, "value", freeze_audit_value(self.value))
        object.__setattr__(
            self, "calculation_trace", tuple(freeze_audit_value(step) for step in trace)
        )
        object.__setattr__(self, "provenance", sources)
        ov_tuple = tuple(self.applied_overrides)
        if not all(isinstance(o, CalendarOverride) for o in ov_tuple):
            raise TypeError(
                "applied_overrides must contain CalendarOverride instances."
            )
        object.__setattr__(
            self,
            "applied_overrides",
            tuple(freeze_audit_value(override) for override in ov_tuple),
        )
        if isinstance(self.warnings, str):
            raise TypeError("warnings must be a sequence of messages.")
        warn_tuple = tuple(_require_non_empty_str(w, "warning") for w in self.warnings)
        object.__setattr__(self, "warnings", warn_tuple)
        object.__setattr__(self, "result_hash", audit_content_hash(self))

    def to_dict(self) -> dict[str, object]:
        from .provenance import result_to_dict

        return result_to_dict(self)

    def to_json(self) -> str:
        from .provenance import result_to_json

        return result_to_json(self)


__all__ = (
    "BusinessDate",
    "BusinessDayOffset",
    "CalculationStep",
    "CalendarDate",
    "CalendarDayOffset",
    "CalendarDefinition",
    "CalendarID",
    "CalendarOverride",
    "CalendarProvenance",
    "CalendarQuery",
    "CalendarResult",
    "CalendarSnapshot",
    "CalendarType",
    "CalendarVersion",
    "ContractEvent",
    "ContractTenor",
    "DateRange",
    "DateRule",
    "DeliveryDate",
    "DeliveryPeriod",
    "FixingDate",
    "Holiday",
    "HolidayOverride",
    "HolidayRule",
    "IntervalSet",
    "LocalTimestamp",
    "PricingPeriod",
    "PublicationDate",
    "SessionInterval",
    "SessionTemplate",
    "SettlementDate",
    "TimeInterval",
    "TradeDate",
    "TradingSession",
    "UTCTimestamp",
    "WeekMask",
    "YearMonth",
    "YearQuarter",
    "YearSeason",
)
