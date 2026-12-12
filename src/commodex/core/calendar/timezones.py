"""IANA timezone infrastructure, DST transition discovery, and UTC-normalised elapsed durations.

All elapsed-duration calculations explicitly normalise endpoints to UTC before subtraction
to avoid Python's intra-zone ``datetime.__sub__`` wall-clock pitfall across offset changes.
No function in this module assumes that timezone offsets or DST transitions are multiples
of one hour.
"""

from __future__ import annotations

import hashlib
import importlib.resources
import zoneinfo
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from commodex.core.calendar.constants import (
    CANONICAL_UTC_NAME,
    ONE_MICROSECOND,
    SECONDS_PER_HOUR,
    UTC_ALIASES,
    UTC_TZ,
    UTC_ZONEINFO,
)
from commodex.core.calendar.enums import AmbiguousTimePolicy, NonexistentTimePolicy
from commodex.core.calendar.exceptions import (
    AmbiguousLocalTimeError,
    InvalidDateError,
    InvalidIntervalError,
    NaiveDatetimeError,
    NonexistentLocalTimeError,
    TimezoneVersionMismatchError,
    UnknownTimezoneError,
)
from commodex.core.calendar.types import LocalTimestamp, TimeInterval, UTCTimestamp

# ---------------------------------------------------------------------------
# Data structures for transition inspection & ruleset provenance
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TimezoneTransition:
    """Single UTC offset, DST, or abbreviation transition in an IANA timezone."""

    timezone: str
    instant_utc: UTCTimestamp
    local_wall_before: datetime
    local_wall_after: datetime
    offset_before: timedelta
    offset_after: timedelta
    dst_before: timedelta
    dst_after: timedelta
    abbrev_before: str | None
    abbrev_after: str | None

    @property
    def offset_delta(self) -> timedelta:
        """Signed change in UTC offset (``offset_after - offset_before``)."""
        return self.offset_after - self.offset_before

    @property
    def is_gap(self) -> bool:
        """``True`` when clocks jump forward (creating nonexistent local wall times)."""
        return self.offset_delta > timedelta(0)

    @property
    def is_fold(self) -> bool:
        """``True`` when clocks fall back (creating ambiguous repeated local wall times)."""
        return self.offset_delta < timedelta(0)


@dataclass(frozen=True, slots=True)
class TimezoneSnapshot:
    """Immutable provenance identity of an IANA timezone's active ruleset."""

    key: str
    iana_version: str
    ruleset_sha256: str


# ---------------------------------------------------------------------------
# 1. Timezone Resolution, Validation, Version & Snapshot
# ---------------------------------------------------------------------------


@lru_cache(maxsize=512)
def _cached_zoneinfo(cleaned_key: str) -> ZoneInfo:
    if cleaned_key.upper() in UTC_ALIASES:
        return UTC_ZONEINFO
    try:
        return ZoneInfo(cleaned_key)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise UnknownTimezoneError(
            f"Unknown or unavailable IANA timezone {cleaned_key!r}.",
            cause=exc,
            details={"timezone": cleaned_key},
        ) from exc


def get_timezone(tz: str | ZoneInfo) -> ZoneInfo:
    """Resolve an IANA timezone identifier or ``ZoneInfo`` into a canonical ``ZoneInfo``."""
    if isinstance(tz, ZoneInfo):
        if tz.key and tz.key.upper() in UTC_ALIASES:
            return UTC_ZONEINFO
        return tz
    if not isinstance(tz, str):
        raise UnknownTimezoneError(
            f"Timezone must be an IANA string or ZoneInfo, got {type(tz).__name__}.",
            details={"timezone": repr(tz)},
        )
    cleaned = tz.strip()
    if not cleaned:
        raise UnknownTimezoneError(
            "Timezone identifier must be non-empty.", details={"timezone": tz}
        )
    return _cached_zoneinfo(cleaned)


def timezone_data_version() -> str:
    """Retrieve the installed IANA timezone database version (e.g. ``'2025b'``)."""
    try:
        import tzdata  # type: ignore[import-not-found]

        iana_ver = getattr(tzdata, "IANA_VERSION", None)
        if isinstance(iana_ver, str) and iana_ver.strip():
            return iana_ver.strip()
    except ImportError:
        pass

    for root in zoneinfo.TZPATH:
        base = Path(root)
        plus_ver = base / "+VERSION"
        if plus_ver.is_file():
            text = plus_ver.read_text(encoding="utf-8", errors="replace").strip()
            if text:
                return text
        zi_file = base / "tzdata.zi"
        if zi_file.is_file():
            with zi_file.open("r", encoding="utf-8", errors="replace") as handle:
                first_line = handle.readline().strip()
            if first_line.startswith("# version "):
                return first_line.removeprefix("# version ").strip()
    return "system-zoneinfo"


def validate_timezone(
    tz: Any,
    *,
    required_version: str | None = None,
) -> ZoneInfo:
    """Validate an IANA timezone identifier and optional IANA ``tzdata`` version."""
    zone = get_timezone(tz)
    if required_version is not None:
        actual = timezone_data_version()
        if actual != required_version:
            raise TimezoneVersionMismatchError(
                f"Timezone database version mismatch: required {required_version!r}, active {actual!r}.",
                version=actual,
                details={
                    "required_version": required_version,
                    "active_version": actual,
                },
            )
    return zone


def _load_tzif_bytes(key: str) -> bytes | None:
    if key == CANONICAL_UTC_NAME:
        key_candidates = ("UTC", "Etc/UTC")
    else:
        key_candidates = (key,)

    for cand in key_candidates:
        for root in zoneinfo.TZPATH:
            candidate_path = Path(root) / cand
            if candidate_path.is_file():
                return candidate_path.read_bytes()
        try:
            parts = cand.split("/")
            resource = importlib.resources.files("tzdata.zoneinfo")
            for part in parts:
                resource = resource.joinpath(part)
            return resource.read_bytes()
        except (ModuleNotFoundError, FileNotFoundError, NotADirectoryError):
            continue
    return None


def timezone_snapshot(tz: str | ZoneInfo) -> TimezoneSnapshot:
    """Capture the canonical key, IANA database version, and SHA-256 ruleset digest of ``tz``."""
    zone = get_timezone(tz)
    key = zone.key or CANONICAL_UTC_NAME
    ver = timezone_data_version()
    raw_bytes = _load_tzif_bytes(key)
    if raw_bytes is not None:
        digest = hashlib.sha256(raw_bytes).hexdigest()
    else:
        probe = f"{key}:{ver}:{zone.utcoffset(datetime(2026, 1, 1, tzinfo=UTC_TZ))}:{zone.utcoffset(datetime(2026, 7, 1, tzinfo=UTC_TZ))}"
        digest = hashlib.sha256(probe.encode("utf-8")).hexdigest()
    return TimezoneSnapshot(key=key, iana_version=ver, ruleset_sha256=digest)


def list_available_timezones() -> frozenset[str]:
    """Return all available IANA timezone identifiers in the active environment."""
    return frozenset(available_timezones() | {CANONICAL_UTC_NAME})


# ---------------------------------------------------------------------------
# 2. Ambiguous & Nonexistent Local Wall-Time Detection and Resolution
# ---------------------------------------------------------------------------


def _extract_naive_and_zone(
    dt: datetime | LocalTimestamp,
    tz: str | ZoneInfo | None,
) -> tuple[datetime, ZoneInfo, int]:
    if isinstance(dt, LocalTimestamp):
        if tz is not None:
            passed_zone = get_timezone(tz)
            own_zone = get_timezone(dt.timezone)
            if (passed_zone.key or "") != (own_zone.key or ""):
                raise InvalidDateError(
                    f"LocalTimestamp timezone {dt.timezone!r} conflicts with explicit tz={tz!r}.",
                    requested_date=dt.naive,
                )
            return dt.naive, passed_zone, dt.fold
        return dt.naive, get_timezone(dt.timezone), dt.fold

    if type(dt) is not datetime:
        raise InvalidDateError(
            f"Expected datetime or LocalTimestamp, got {type(dt).__name__}.",
            requested_date=dt,
        )

    if dt.tzinfo is not None:
        if tz is not None:
            raise InvalidDateError(
                "Do not pass a separate tz when supplying an already timezone-attached datetime.",
                requested_date=dt,
            )
        if not isinstance(dt.tzinfo, ZoneInfo):
            if dt.utcoffset() == timedelta(0):
                return dt.replace(tzinfo=None), UTC_ZONEINFO, dt.fold
            raise InvalidDateError(
                "Expected a ZoneInfo-attached or naive wall-clock datetime.",
                requested_date=dt,
            )
        return dt.replace(tzinfo=None), dt.tzinfo, dt.fold

    if tz is None:
        raise NaiveDatetimeError(
            "Timezone identifier is required when inspecting or localising a naive datetime.",
            requested_date=dt,
        )
    return dt, get_timezone(tz), dt.fold


def is_nonexistent(
    dt: datetime | LocalTimestamp, tz: str | ZoneInfo | None = None
) -> bool:
    """Return ``True`` if local wall time ``dt`` falls inside a forward-offset gap of any size."""
    naive, zone, _ = _extract_naive_and_zone(dt, tz)
    probe = naive.replace(tzinfo=zone, fold=0)
    roundtripped = probe.astimezone(UTC_TZ).astimezone(zone)
    return roundtripped.replace(tzinfo=None) != naive


def is_ambiguous(
    dt: datetime | LocalTimestamp, tz: str | ZoneInfo | None = None
) -> bool:
    """Return ``True`` if local wall time ``dt`` occurs twice during a backward-offset fold."""
    naive, zone, _ = _extract_naive_and_zone(dt, tz)
    if is_nonexistent(naive, zone):
        return False
    dt0 = naive.replace(tzinfo=zone, fold=0)
    dt1 = naive.replace(tzinfo=zone, fold=1)
    return dt0.utcoffset() != dt1.utcoffset()


def _bisect_gap_transition_utc(naive: datetime, zone: ZoneInfo) -> datetime:
    """Find the exact UTC instant ``t_trans`` where a forward offset jump skipped ``naive``.

    By PEP 495, for any skipped wall time ``naive`` across any positive offset jump
    ``offset_after - offset_before > 0`` (whether 30 minutes, 45 minutes, 1 hour,
    or 24 hours across the International Date Line):
      * ``lo = naive.replace(tzinfo=zone, fold=1).astimezone(UTC)`` lies strictly before ``t_trans``
      * ``hi = naive.replace(tzinfo=zone, fold=0).astimezone(UTC)`` lies at or after ``t_trans``
    """
    lo = naive.replace(tzinfo=zone, fold=1).astimezone(UTC_TZ)
    hi = naive.replace(tzinfo=zone, fold=0).astimezone(UTC_TZ)
    pre_state = (lo.astimezone(zone).utcoffset(), lo.astimezone(zone).dst())
    # Bisect to 1-microsecond precision
    while (hi - lo) > ONE_MICROSECOND:
        mid = lo + (hi - lo) / 2
        # Normalize mid to whole microseconds
        mid = mid.replace(microsecond=mid.microsecond)
        if mid <= lo or mid >= hi:
            break
        mid_local = mid.astimezone(zone)
        if (mid_local.utcoffset(), mid_local.dst()) == pre_state:
            lo = mid
        else:
            hi = mid
    return hi


def resolve_nonexistent(
    dt: datetime | LocalTimestamp,
    tz: str | ZoneInfo | None = None,
    *,
    policy: NonexistentTimePolicy | str = NonexistentTimePolicy.RAISE,
) -> datetime:
    """Resolve a potentially nonexistent local wall time using ``policy``."""
    resolved_policy = NonexistentTimePolicy.from_wire(policy)
    naive, zone, fold = _extract_naive_and_zone(dt, tz)
    if not is_nonexistent(naive, zone):
        return naive.replace(tzinfo=zone, fold=fold)

    tz_label = zone.key or CANONICAL_UTC_NAME
    if resolved_policy == NonexistentTimePolicy.RAISE:
        raise NonexistentLocalTimeError(
            f"Nonexistent local wall time {naive.isoformat()} in timezone {tz_label!r}.",
            requested_date=naive,
            details={"timezone": tz_label},
        )

    trans_utc = _bisect_gap_transition_utc(naive, zone)
    if resolved_policy == NonexistentTimePolicy.SHIFT_FORWARD:
        return trans_utc.astimezone(zone)
    # SHIFT_BACKWARD: latest valid instant immediately preceding the gap
    return (trans_utc - ONE_MICROSECOND).astimezone(zone)


def resolve_ambiguous(
    dt: datetime | LocalTimestamp,
    tz: str | ZoneInfo | None = None,
    *,
    policy: AmbiguousTimePolicy | str = AmbiguousTimePolicy.RAISE,
) -> datetime:
    """Resolve a potentially ambiguous repeated local wall time using ``policy``."""
    resolved_policy = AmbiguousTimePolicy.from_wire(policy)
    naive, zone, fold = _extract_naive_and_zone(dt, tz)
    if not is_ambiguous(naive, zone):
        return naive.replace(tzinfo=zone, fold=fold)

    tz_label = zone.key or CANONICAL_UTC_NAME
    if resolved_policy == AmbiguousTimePolicy.RAISE:
        raise AmbiguousLocalTimeError(
            f"Ambiguous repeated local wall time {naive.isoformat()} in timezone {tz_label!r}.",
            requested_date=naive,
            details={"timezone": tz_label},
        )
    chosen_fold = 0 if resolved_policy == AmbiguousTimePolicy.EARLIER else 1
    return naive.replace(tzinfo=zone, fold=chosen_fold)


# ---------------------------------------------------------------------------
# 3. Localisation, UTC Conversion, Cross-Zone Conversion & Offsets
# ---------------------------------------------------------------------------


def localise(
    dt: datetime | LocalTimestamp,
    tz: str | ZoneInfo | None = None,
    *,
    ambiguous: AmbiguousTimePolicy | str = AmbiguousTimePolicy.RAISE,
    nonexistent: NonexistentTimePolicy | str = NonexistentTimePolicy.RAISE,
) -> UTCTimestamp:
    """Convert a local wall-clock time into an unambiguous :class:`UTCTimestamp`.

    Rejects both nonexistent (gap) and ambiguous (fold) wall times by default unless
    explicit resolution policies are supplied.
    """
    if type(dt) is datetime and dt.tzinfo is not None:
        raise InvalidDateError(
            "localise() expects a naive local datetime or LocalTimestamp; use to_utc() for aware datetimes.",
            requested_date=dt,
        )
    naive, zone, _ = _extract_naive_and_zone(dt, tz)
    if is_nonexistent(naive, zone):
        aware = resolve_nonexistent(naive, zone, policy=nonexistent)
    elif is_ambiguous(naive, zone):
        aware = resolve_ambiguous(naive, zone, policy=ambiguous)
    else:
        aware = naive.replace(tzinfo=zone, fold=0)
    return UTCTimestamp(aware.astimezone(UTC_TZ))


def to_utc(
    ts: UTCTimestamp | LocalTimestamp | datetime,
    *,
    tz: str | ZoneInfo | None = None,
    ambiguous: AmbiguousTimePolicy | str = AmbiguousTimePolicy.RAISE,
    nonexistent: NonexistentTimePolicy | str = NonexistentTimePolicy.RAISE,
) -> UTCTimestamp:
    """Convert an aware ``datetime``, ``UTCTimestamp``, or localised wall time to ``UTCTimestamp``."""
    if isinstance(ts, UTCTimestamp):
        if tz is not None:
            raise InvalidDateError(
                "Do not supply tz when passing an already-UTC UTCTimestamp."
            )
        return ts
    if isinstance(ts, LocalTimestamp):
        return localise(ts, tz=tz, ambiguous=ambiguous, nonexistent=nonexistent)
    if type(ts) is not datetime:
        raise InvalidDateError(
            f"Expected UTCTimestamp, LocalTimestamp, or datetime, got {type(ts).__name__}."
        )
    if ts.tzinfo is None or ts.utcoffset() is None:
        if tz is None:
            raise NaiveDatetimeError(
                "Cannot convert naive datetime to UTC without an explicit timezone.",
                requested_date=ts,
            )
        return localise(ts, tz, ambiguous=ambiguous, nonexistent=nonexistent)
    if tz is not None:
        raise InvalidDateError(
            "Do not supply tz when passing a timezone-aware datetime."
        )
    return UTCTimestamp(ts.astimezone(UTC_TZ))


def from_utc(ts: UTCTimestamp | datetime, tz: str | ZoneInfo) -> LocalTimestamp:
    """Convert an unambiguous UTC instant into a :class:`LocalTimestamp` in ``tz``."""
    utc_inst = to_utc(ts)
    zone = get_timezone(tz)
    tz_key = zone.key or CANONICAL_UTC_NAME
    localized = utc_inst.value.astimezone(zone)
    return LocalTimestamp(
        naive=localized.replace(tzinfo=None),
        timezone=tz_key,
        fold=localized.fold,
    )


def convert_timezone(
    ts: UTCTimestamp | LocalTimestamp | datetime,
    target_tz: str | ZoneInfo,
    *,
    source_tz: str | ZoneInfo | None = None,
    ambiguous: AmbiguousTimePolicy | str = AmbiguousTimePolicy.RAISE,
    nonexistent: NonexistentTimePolicy | str = NonexistentTimePolicy.RAISE,
) -> datetime:
    """Convert a timestamp into an aware ``datetime`` in ``target_tz`` via UTC."""
    target_zone = get_timezone(target_tz)
    utc_inst = to_utc(ts, tz=source_tz, ambiguous=ambiguous, nonexistent=nonexistent)
    return utc_inst.value.astimezone(target_zone)


def utc_offset(
    ts: UTCTimestamp | LocalTimestamp | datetime,
    tz: str | ZoneInfo | None = None,
    *,
    ambiguous: AmbiguousTimePolicy | str = AmbiguousTimePolicy.RAISE,
    nonexistent: NonexistentTimePolicy | str = NonexistentTimePolicy.RAISE,
) -> timedelta:
    """Return the effective UTC offset ``timedelta`` at ``ts`` in ``tz``."""
    if isinstance(ts, UTCTimestamp):
        if tz is None:
            return timedelta(0)
        zone = get_timezone(tz)
        off = ts.value.astimezone(zone).utcoffset()
        return off if off is not None else timedelta(0)

    if (
        type(ts) is datetime
        and ts.tzinfo is not None
        and ts.utcoffset() is not None
        and tz is None
    ):
        return ts.utcoffset() or timedelta(0)

    target_zone = get_timezone(tz if tz is not None else ts.timezone)  # type: ignore[union-attr]
    utc_inst = to_utc(
        ts,
        tz=tz if not isinstance(ts, LocalTimestamp) else None,
        ambiguous=ambiguous,
        nonexistent=nonexistent,
    )
    off = utc_inst.value.astimezone(target_zone).utcoffset()
    return off if off is not None else timedelta(0)


def dst_offset(
    ts: UTCTimestamp | LocalTimestamp | datetime,
    tz: str | ZoneInfo | None = None,
    *,
    ambiguous: AmbiguousTimePolicy | str = AmbiguousTimePolicy.RAISE,
    nonexistent: NonexistentTimePolicy | str = NonexistentTimePolicy.RAISE,
) -> timedelta:
    """Return the active daylight-saving shift ``timedelta`` at ``ts`` in ``tz``."""
    if isinstance(ts, UTCTimestamp):
        if tz is None:
            return timedelta(0)
        zone = get_timezone(tz)
        d_off = ts.value.astimezone(zone).dst()
        return d_off if d_off is not None else timedelta(0)

    if (
        type(ts) is datetime
        and ts.tzinfo is not None
        and ts.utcoffset() is not None
        and tz is None
    ):
        return ts.dst() or timedelta(0)

    target_zone = get_timezone(tz if tz is not None else ts.timezone)  # type: ignore[union-attr]
    utc_inst = to_utc(
        ts,
        tz=tz if not isinstance(ts, LocalTimestamp) else None,
        ambiguous=ambiguous,
        nonexistent=nonexistent,
    )
    d_off = utc_inst.value.astimezone(target_zone).dst()
    return d_off if d_off is not None else timedelta(0)


# ---------------------------------------------------------------------------
# 4. Transition Discovery Within Any Range
# ---------------------------------------------------------------------------


def _zone_signature(
    utc_dt: datetime, zone: ZoneInfo
) -> tuple[timedelta, timedelta, str | None]:
    loc = utc_dt.astimezone(zone)
    return (
        loc.utcoffset() or timedelta(0),
        loc.dst() or timedelta(0),
        loc.tzname(),
    )


def _bisect_transition_between(
    lo_utc: datetime,
    hi_utc: datetime,
    zone: ZoneInfo,
    tz_key: str,
) -> TimezoneTransition:
    sig_lo = _zone_signature(lo_utc, zone)
    lo = lo_utc
    hi = hi_utc
    one_sec = timedelta(seconds=1)
    while (hi - lo) > one_sec:
        mid_s = int((hi - lo).total_seconds()) // 2
        mid = lo + timedelta(seconds=mid_s)
        if mid <= lo or mid >= hi:
            break
        if _zone_signature(mid, zone) == sig_lo:
            lo = mid
        else:
            hi = mid

    sig_after = _zone_signature(hi, zone)
    off_before, dst_before, abbr_before = sig_lo
    off_after, dst_after, abbr_after = sig_after
    wall_before = (hi + off_before).replace(tzinfo=None)
    wall_after = (hi + off_after).replace(tzinfo=None)
    return TimezoneTransition(
        timezone=tz_key,
        instant_utc=UTCTimestamp(hi),
        local_wall_before=wall_before,
        local_wall_after=wall_after,
        offset_before=off_before,
        offset_after=off_after,
        dst_before=dst_before,
        dst_after=dst_after,
        abbrev_before=abbr_before,
        abbrev_after=abbr_after,
    )


def _coerce_transition_bound(
    bound: UTCTimestamp | datetime | date, zone: ZoneInfo
) -> datetime:
    if isinstance(bound, UTCTimestamp):
        return bound.value
    if type(bound) is datetime:
        return to_utc(bound).value
    if type(bound) is date:
        return resolve_nonexistent(
            datetime.combine(bound, time(0, 0)),
            zone,
            policy=NonexistentTimePolicy.SHIFT_FORWARD,
        ).astimezone(UTC_TZ)
    raise InvalidDateError(
        f"Transition bound must be UTCTimestamp, aware datetime, or date, got {type(bound).__name__}."
    )


def transitions(
    tz: str | ZoneInfo,
    start: UTCTimestamp | datetime | date,
    end: UTCTimestamp | datetime | date,
) -> tuple[TimezoneTransition, ...]:
    """Retrieve all timezone offset/DST transitions in half-open ``[start, end)``."""
    zone = get_timezone(tz)
    tz_key = zone.key or CANONICAL_UTC_NAME
    start_utc = _coerce_transition_bound(start, zone).replace(microsecond=0)
    end_utc = _coerce_transition_bound(end, zone).replace(microsecond=0)
    if start_utc > end_utc:
        raise InvalidIntervalError("transitions() requires start <= end.")
    if start_utc == end_utc or tz_key == CANONICAL_UTC_NAME:
        return ()

    # Step in 6-hour increments (safe for all historical & modern IANA rules, where transitions are >= 12h apart)
    step = timedelta(hours=6)
    found: list[TimezoneTransition] = []
    cursor = start_utc
    prev_sig = _zone_signature(cursor, zone)

    while cursor < end_utc:
        nxt = min(cursor + step, end_utc)
        nxt_sig = _zone_signature(nxt, zone)
        if nxt_sig != prev_sig:
            tr = _bisect_transition_between(cursor, nxt, zone, tz_key)
            if start_utc <= tr.instant_utc.value < end_utc and (
                not found or found[-1].instant_utc != tr.instant_utc
            ):
                found.append(tr)
            # Re-anchor right at the discovered transition in case another change occurs in the remainder
            cursor = tr.instant_utc.value
            prev_sig = _zone_signature(cursor, zone)
        else:
            cursor = nxt
            prev_sig = nxt_sig

    return tuple(found)


# ---------------------------------------------------------------------------
# 5. Elapsed Duration vs. Wall-Clock Duration & Local Day Bounds/Hours
# ---------------------------------------------------------------------------


def elapsed_duration(
    start: UTCTimestamp | LocalTimestamp | datetime,
    end: UTCTimestamp | LocalTimestamp | datetime,
    *,
    tz: str | ZoneInfo | None = None,
    ambiguous: AmbiguousTimePolicy | str = AmbiguousTimePolicy.RAISE,
    nonexistent: NonexistentTimePolicy | str = NonexistentTimePolicy.RAISE,
) -> timedelta:
    """Compute true physical elapsed time by normalising both endpoints to UTC.

    Python's ``datetime.__sub__`` ignores DST offset changes when subtracting two
    datetimes sharing the same ``ZoneInfo`` instance; normalising to UTC first
    guarantees physically exact elapsed seconds for power and gas-flow delivery.
    """
    start_utc = to_utc(start, tz=tz, ambiguous=ambiguous, nonexistent=nonexistent)
    end_utc = to_utc(end, tz=tz, ambiguous=ambiguous, nonexistent=nonexistent)
    return end_utc.value - start_utc.value


def wall_clock_duration(
    start: LocalTimestamp | datetime,
    end: LocalTimestamp | datetime,
    *,
    tz: str | ZoneInfo | None = None,
) -> timedelta:
    """Compute nominal local clock difference ``end_wall - start_wall`` without DST adjustment."""

    def _wall_parts(val: LocalTimestamp | datetime) -> tuple[datetime, str | None]:
        if isinstance(val, LocalTimestamp):
            z = get_timezone(val.timezone)
            return val.naive, z.key or CANONICAL_UTC_NAME
        if type(val) is datetime:
            if val.tzinfo is None:
                z_key = (
                    (get_timezone(tz).key or CANONICAL_UTC_NAME)
                    if tz is not None
                    else None
                )
                return val, z_key
            if isinstance(val.tzinfo, ZoneInfo):
                return val.replace(tzinfo=None), val.tzinfo.key or CANONICAL_UTC_NAME
            if val.utcoffset() == timedelta(0):
                return val.replace(tzinfo=None), CANONICAL_UTC_NAME
        raise InvalidDateError(
            f"Expected LocalTimestamp or datetime for wall_clock_duration, got {type(val).__name__}."
        )

    s_naive, s_key = _wall_parts(start)
    e_naive, e_key = _wall_parts(end)
    if s_key is not None and e_key is not None and s_key != e_key:
        raise InvalidIntervalError(
            f"wall_clock_duration requires both timestamps to share the same local timezone ({s_key!r} vs {e_key!r}).",
        )
    return e_naive - s_naive


def local_day_bounds(
    target_date: date,
    tz: str | ZoneInfo,
    *,
    day_start: time = time(0, 0),
    ambiguous: AmbiguousTimePolicy | str = AmbiguousTimePolicy.EARLIER,
    nonexistent: NonexistentTimePolicy | str = NonexistentTimePolicy.SHIFT_FORWARD,
    reject_skipped_day: bool = True,
) -> TimeInterval:
    """Return the actual UTC :class:`TimeInterval` ``[start, end)`` of ``target_date`` in ``tz``.

    Handles 30-minute, 45-minute, and 1-hour DST transitions, midnight transitions
    (e.g. historical ``America/Sao_Paulo``), and completely skipped calendar dates
    across the International Date Line (e.g. ``Pacific/Apia`` on ``2011-12-30``).
    """
    if type(target_date) is not date:
        raise InvalidDateError(
            f"target_date must be an exact datetime.date, got {type(target_date).__name__}."
        )
    if type(day_start) is not time or day_start.tzinfo is not None:
        raise InvalidDateError("day_start must be a timezone-naive datetime.time.")

    zone = get_timezone(tz)
    next_date = target_date + timedelta(days=1)

    start_local = datetime.combine(target_date, day_start)
    end_local = datetime.combine(next_date, day_start)

    start_utc = localise(
        start_local, zone, ambiguous=ambiguous, nonexistent=nonexistent
    )
    end_utc = localise(end_local, zone, ambiguous=ambiguous, nonexistent=nonexistent)

    if start_utc == end_utc and reject_skipped_day:
        tz_label = zone.key or CANONICAL_UTC_NAME
        raise NonexistentLocalTimeError(
            f"Calendar date {target_date.isoformat()} was completely skipped in timezone {tz_label!r}.",
            requested_date=target_date,
            details={"timezone": tz_label},
        )
    return TimeInterval(start_utc, end_utc)


def local_day_hours(
    target_date: date,
    tz: str | ZoneInfo,
    *,
    day_start: time = time(0, 0),
    reject_skipped_day: bool = True,
) -> float:
    """Calculate the actual physical elapsed hours in ``target_date`` for ``tz``."""
    bounds = local_day_bounds(
        target_date,
        tz,
        day_start=day_start,
        reject_skipped_day=reject_skipped_day,
    )
    return bounds.duration_seconds() / SECONDS_PER_HOUR


__all__ = (
    "TimezoneSnapshot",
    "TimezoneTransition",
    "convert_timezone",
    "dst_offset",
    "elapsed_duration",
    "from_utc",
    "get_timezone",
    "is_ambiguous",
    "is_nonexistent",
    "list_available_timezones",
    "local_day_bounds",
    "local_day_hours",
    "localise",
    "resolve_ambiguous",
    "resolve_nonexistent",
    "timezone_data_version",
    "timezone_snapshot",
    "to_utc",
    "transitions",
    "utc_offset",
    "validate_timezone",
    "wall_clock_duration",
)
