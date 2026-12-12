"""Immutable, version-pinned date indexes over half-open coverage [start,end).

Construction evaluates scalar calendar semantics once. Published indexes retain
no live calendar references: eligibility/positions are O(1), prefix counts O(1),
eligible-anchor offsets O(1), and navigation/closed-anchor offsets O(log n).
Invalidation returns a new unusable snapshot; it never mutates an old backtest.
Call verify_date_index(index, calendar=...) or registry=... at reuse boundaries
to detect amendments. No global cache or implicit current-calendar lookup exists.
"""

from __future__ import annotations

import json
from bisect import bisect_left, bisect_right
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from hashlib import sha256
from itertools import islice, pairwise
from types import MappingProxyType

from .types import DateRange, UTCTimestamp


class DateIndexError(ValueError):
    """Invalid index, stale source, or an operation outside indexed coverage."""


def _date(day):
    if type(day) is not date:
        raise TypeError("Index dates must be exact dates, without times.")
    return day


def _int(value):
    if type(value) is not int:
        raise TypeError("Index positions/offsets must be integers, excluding booleans.")
    return value


def _digest(value):
    return sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode()
    ).hexdigest()


def _policy_data(policy):
    if policy is None:
        return None
    return {
        "include_pre_open": policy.include_pre_open,
        "auctions": policy.auctions,
        "minimum_duration_us": (
            policy.minimum_duration.days * 86400 + policy.minimum_duration.seconds
        )
        * 1000000
        + policy.minimum_duration.microseconds,
        "allow_projected": policy.allow_projected,
        "missing_data": policy.missing_data,
    }


def _payload(index):
    return {
        "calendar_id": index.calendar_id,
        "calendar_version": index.calendar_version,
        "start": index.start_date.toordinal(),
        "end": index.end_date.toordinal(),
        "eligible": [day.toordinal() for day in index.eligible_dates],
        "kind": index.kind,
        "source_hash": index.source_hash,
        "registry_hash": index.registry_hash,
        "as_of": None if index.as_of is None else index.as_of.isoformat(),
        "policy": _policy_data(index.policy),
        "calendar_versions": index.calendar_versions,
        "timezone_version": index.timezone_version,
        "is_projected": index.is_projected,
        "selection_version": index.selection_version,
        "desk": index.desk,
        "warnings": index.warnings,
        "is_valid": index.is_valid,
        "invalidation_reason": index.invalidation_reason,
    }


@dataclass(frozen=True, slots=True)
class BusinessDayIndex:
    calendar_id: str
    calendar_version: str
    start_date: date
    end_date: date
    eligible_dates: tuple[date, ...]
    ordinal_positions: Mapping[date, int]
    content_hash: str = ""
    kind: str = "business"
    source_hash: str = ""
    registry_hash: str | None = None
    as_of: UTCTimestamp | None = None
    policy: object = None
    calendar_versions: tuple[tuple[str | None, str | None], ...] = ()
    timezone_version: str | None = None
    is_projected: bool = False
    warnings: tuple[str, ...] = ()
    is_valid: bool = True
    invalidation_reason: str | None = None
    selection_version: str | None = None
    desk: str | None = None
    _prefix: tuple[int, ...] = field(init=False, repr=False, compare=False)
    _ordinals: tuple[int, ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        for value in (self.calendar_id, self.calendar_version):
            if type(value) is not str or not value.strip():
                raise DateIndexError("Indexes require explicit identity and version.")
        first, last = (
            _date(self.start_date).toordinal(),
            _date(self.end_date).toordinal(),
        )
        if not 0 <= last - first <= 365250:
            raise DateIndexError(
                "Index coverage must be ordered and at most 365250 days."
            )
        if self.kind not in {"business", "trading", "calendar"}:
            raise DateIndexError("Unknown index kind.")
        if type(self.content_hash) is not str:
            raise TypeError("Index content_hash must be a string.")
        dates = tuple(islice(iter(self.eligible_dates), 365251))
        ordinals = tuple(_date(day).toordinal() for day in dates)
        if (
            len(dates) > last - first
            or any(not first <= ordinal < last for ordinal in ordinals)
            or any(a >= b for a, b in pairwise(ordinals))
        ):
            raise DateIndexError(
                "Eligible dates must be strictly increasing, unique and inside coverage."
            )
        if self.kind == "calendar" and len(dates) != last - first:
            raise DateIndexError(
                "A Gregorian calendar-day index must include every covered date."
            )
        positions = {day: position for position, day in enumerate(dates)}
        if (
            not isinstance(self.ordinal_positions, Mapping)
            or dict(self.ordinal_positions) != positions
            or any(type(value) is not int for value in self.ordinal_positions.values())
        ):
            raise DateIndexError(
                "Ordinal mapping must match zero-based eligible-date positions."
            )
        if self.as_of is not None and not isinstance(self.as_of, UTCTimestamp):
            raise TypeError("Index as_of requires UTCTimestamp.")
        if any(type(flag) is not bool for flag in (self.is_projected, self.is_valid)):
            raise TypeError("Index status flags must be bools.")
        if (
            self.is_valid
            and self.invalidation_reason is not None
            or not self.is_valid
            and (
                type(self.invalidation_reason) is not str
                or not self.invalidation_reason.strip()
            )
        ):
            raise DateIndexError("Invalidated indexes require an explicit reason.")
        from .trading_days import TradingDayPolicy

        if self.policy is not None and (
            self.kind != "trading" or not isinstance(self.policy, TradingDayPolicy)
        ):
            raise TypeError("Only trading indexes carry TradingDayPolicy.")
        for selector in (self.selection_version, self.desk):
            if selector is not None and (
                type(selector) is not str or not selector.strip()
            ):
                raise DateIndexError(
                    "Index version/desk selectors must be nonempty strings."
                )
        if self.source_hash == "":
            object.__setattr__(
                self,
                "source_hash",
                _digest(
                    {
                        "identity": self.calendar_id,
                        "version": self.calendar_version,
                        "kind": self.kind,
                    }
                ),
            )
        for fingerprint in (self.source_hash, self.registry_hash):
            if fingerprint is not None and (
                type(fingerprint) is not str
                or len(fingerprint) != 64
                or any(c not in "0123456789abcdef" for c in fingerprint)
            ):
                raise DateIndexError(
                    "Source/registry fingerprints must be SHA-256 hashes."
                )
        versions = tuple(tuple(pin) for pin in self.calendar_versions)
        if any(
            len(pin) != 2
            or any(value is not None and type(value) is not str for value in pin)
            for pin in versions
        ):
            raise DateIndexError(
                "Calendar version pins must be identity/version pairs."
            )
        warnings = tuple(self.warnings)
        if any(type(warning) is not str for warning in warnings):
            raise TypeError("Index warnings must be strings.")
        if self.timezone_version is not None and (
            type(self.timezone_version) is not str or not self.timezone_version
        ):
            raise TypeError("Timezone version must be a nonempty string or None.")
        object.__setattr__(self, "eligible_dates", dates)
        object.__setattr__(self, "ordinal_positions", MappingProxyType(positions))
        object.__setattr__(self, "_ordinals", ordinals)
        object.__setattr__(self, "calendar_versions", versions)
        object.__setattr__(self, "warnings", warnings)
        prefix, running = [0], 0
        for ordinal in range(first, last):
            running += date.fromordinal(ordinal) in positions
            prefix.append(running)
        object.__setattr__(self, "_prefix", tuple(prefix))
        checksum = _digest(_payload(self))
        if self.content_hash and self.content_hash != checksum:
            raise DateIndexError("Date-index integrity mismatch.")
        object.__setattr__(self, "content_hash", checksum)

    @property
    def prefix_sums(self):
        return self._prefix

    def is_business_day(self, day):
        if self.kind != "business":
            raise DateIndexError("This is not a business-day index.")
        return self.is_eligible(day)

    def contains(self, day):
        """Business-index compatibility entry point used by the batch engine."""
        return self.is_business_day(day)

    def is_eligible(self, day):
        _check_day(self, day)
        return day in self.ordinal_positions

    def count(self, start, end=None, **options):
        return count_indexed_days(self, start, end, **options)

    def offset(self, day, days, **options):
        return offset_indexed_days(self, day, days, **options)

    def date_range(self, start, end=None):
        """Return eligible dates in [start,end) in O(k) after O(1) prefix lookup."""
        if isinstance(start, DateRange):
            if end is not None:
                raise TypeError("DateRange already supplies endpoints.")
            start, end = start.start, start.end
        lo, hi = (
            _check_day(self, start, endpoint=True),
            _check_day(self, end, endpoint=True),
        )
        if lo > hi:
            raise DateIndexError("Range bounds are reversed.")
        first = self.start_date.toordinal()
        return self.eligible_dates[self._prefix[lo - first] : self._prefix[hi - first]]


def _active(index):
    if not isinstance(index, BusinessDayIndex):
        raise TypeError("Expected BusinessDayIndex.")
    if not index.is_valid:
        raise DateIndexError("Index has been invalidated: " + index.invalidation_reason)
    return index


def _check_day(index, day, *, endpoint=False):
    _active(index)
    _date(day)
    if (
        not index.start_date <= day <= index.end_date
        or not endpoint
        and day == index.end_date
    ):
        raise DateIndexError("Date lies outside indexed coverage.")
    return day.toordinal()


def _source(calendar, registry):
    if registry is not None:
        if calendar is not None:
            raise TypeError("Supply a calendar or registry, not both.")
        frozen = registry.snapshot()
        return None, frozen, frozen.registry_hash()
    from .serialisation import dumps, immutable_copy

    frozen = immutable_copy(calendar)
    return frozen, None, sha256(dumps(frozen).encode()).hexdigest()


def _build(
    start,
    end,
    calendar,
    kind,
    *,
    calendar_id=None,
    calendar_version=None,
    registry=None,
    version=None,
    as_of=None,
    policy=None,
    desk=None,
    max_days=365250,
):
    from .business_days import BusinessDayCalendar
    from .intervals import filter_date_range
    from .trading_days import TradingDayPolicy

    if isinstance(start, DateRange):
        if end is not None:
            raise TypeError("DateRange already supplies endpoints.")
        start, end = start.start, start.end
    span = DateRange(_date(start), _date(end))
    if (
        type(max_days) is not int
        or not 1 <= max_days <= 365250
        or span.calendar_days() > max_days
    ):
        raise DateIndexError("Index construction exceeds max_days.")
    if kind == "calendar":
        if (
            calendar is not None
            or registry is not None
            or policy is not None
            or desk is not None
            or version is not None
        ):
            raise DateIndexError(
                "Gregorian indexes do not consume business/trading definitions."
            )
        calendar = BusinessDayCalendar()
    elif calendar is None and registry is None:
        if kind == "trading":
            raise TypeError("Trading indexes require an explicit session calendar.")
        calendar = BusinessDayCalendar()
    calendar, registry, fingerprint = _source(calendar, registry)
    source = getattr(calendar, "definition", calendar)
    identity = (
        calendar_id
        or getattr(calendar, "calendar_id", None)
        or ("CALENDAR.GREGORIAN" if kind == "calendar" else "BUSINESS.CUSTOM")
    )
    declared = getattr(calendar, "version", getattr(source, "version", None))
    revision = calendar_version or (
        str(declared) if declared is not None else fingerprint
    )
    if (
        registry is None
        and calendar_id is not None
        and getattr(calendar, "calendar_id", calendar_id) != calendar_id
    ):
        raise DateIndexError("Index identity conflicts with the supplied calendar.")
    if (
        declared is not None
        and calendar_version is not None
        and str(declared) != calendar_version
    ):
        raise DateIndexError("Index version conflicts with the supplied calendar.")
    cutoff = (
        as_of
        if as_of is None or isinstance(as_of, UTCTimestamp)
        else UTCTimestamp(as_of)
    )
    context = {"as_of": cutoff, "return_result": True, "max_days": max_days}
    if registry is not None:
        if calendar_id is None:
            raise TypeError("Registry indexes require calendar_id.")
        context.update(
            registry=registry, calendar_id=calendar_id, version=version, desk=desk
        )
    elif version is not None:
        context["version"] = version
    if kind == "trading":
        policy = TradingDayPolicy() if policy is None else policy
    elif policy is not None:
        raise TypeError("Trading policies apply only to trading indexes.")
    result = filter_date_range(
        span,
        filter="all" if kind == "calendar" else kind,
        calendar=calendar,
        policy=policy,
        **context,
    )
    pins = result.metadata.calendar_versions
    if registry is not None:
        revisions = {pin[1] for pin in pins}
        inferred = (
            next(iter(revisions))
            if len(revisions) == 1 and None not in revisions
            else version or "history:" + fingerprint
        )
        if calendar_version is not None and inferred != calendar_version:
            raise DateIndexError(
                "Declared index version does not match resolved historical versions."
            )
        revision = inferred
    timezone_version = None
    if kind == "trading":
        from .timezones import timezone_data_version

        timezone_version = timezone_data_version()
    return BusinessDayIndex(
        identity,
        revision,
        span.start,
        span.end,
        result.dates,
        {day: position for position, day in enumerate(result.dates)},
        kind=kind,
        source_hash=fingerprint,
        registry_hash=None if registry is None else fingerprint,
        as_of=result.metadata.as_of,
        policy=policy,
        calendar_versions=pins,
        timezone_version=timezone_version,
        is_projected=result.metadata.is_projected,
        warnings=result.metadata.warnings,
        selection_version=version,
        desk=desk,
    )


def build_business_day_index(start, end=None, calendar=None, **options):
    return _build(start, end, calendar, "business", **options)


def build_trading_day_index(start, end=None, calendar=None, **options):
    return _build(start, end, calendar, "trading", **options)


def build_calendar_day_index(start, end=None, **options):
    return _build(start, end, None, "calendar", **options)


def get_date_ordinal(index, day, *, eligible=True):
    """Zero-based eligible position, or civil offset from start if eligible=False."""
    ordinal = _check_day(index, day)
    if type(eligible) is not bool:
        raise TypeError("eligible must be a bool.")
    if not eligible:
        return ordinal - index.start_date.toordinal()
    if day not in index.ordinal_positions:
        raise DateIndexError("Date is not eligible in this index.")
    return index.ordinal_positions[day]


def get_date_from_ordinal(index, position, *, eligible=True):
    _active(index)
    _int(position)
    if type(eligible) is not bool:
        raise TypeError("eligible must be a bool.")
    size = (
        len(index.eligible_dates)
        if eligible
        else (index.end_date - index.start_date).days
    )
    if not 0 <= position < size:
        raise DateIndexError("Ordinal lies outside indexed coverage.")
    return (
        index.eligible_dates[position]
        if eligible
        else date.fromordinal(index.start_date.toordinal() + position)
    )


def find_next_eligible_date(index, day, *, include_start=False):
    ordinal = _check_day(index, day)
    if type(include_start) is not bool:
        raise TypeError("include_start must be a bool.")
    position = (bisect_left if include_start else bisect_right)(
        index._ordinals, ordinal
    )
    return get_date_from_ordinal(index, position)


def find_previous_eligible_date(index, day, *, include_start=False):
    ordinal = _check_day(index, day)
    if type(include_start) is not bool:
        raise TypeError("include_start must be a bool.")
    position = (bisect_right if include_start else bisect_left)(
        index._ordinals, ordinal
    ) - 1
    return get_date_from_ordinal(index, position)


def count_indexed_days(
    index, start, end=None, *, include_start=True, include_end=False
):
    from .counting import _bounds

    _active(index)
    a, b, lo, hi = _bounds(start, end, include_start, include_end)
    _check_day(index, a, endpoint=True)
    _check_day(index, b, endpoint=True)
    if lo == hi:
        return 0
    first, last = index.start_date.toordinal(), index.end_date.toordinal()
    if not first <= lo <= hi <= last:
        raise DateIndexError("Count extends beyond indexed coverage.")
    return index._prefix[hi - first] - index._prefix[lo - first]


def offset_indexed_days(
    index,
    day,
    days,
    *,
    zero_policy="unadjusted",
    anchor_treatment="count",
    anchor_convention="following",
    tie_break="following",
):
    ordinal = _check_day(index, day)
    _int(days)
    conventions = {"following", "preceding", "nearest", "raise", "unadjusted"}
    if (
        zero_policy not in conventions
        or anchor_convention not in conventions - {"unadjusted"}
        or anchor_treatment not in {"count", "adjust", "reject"}
        or tie_break not in {"following", "preceding"}
    ):
        raise DateIndexError("Invalid zero-offset, anchor or nearest-tie policy.")

    def roll(convention):
        if day in index.ordinal_positions or convention == "unadjusted":
            return day
        if convention == "raise":
            raise DateIndexError("Non-eligible anchor is forbidden.")
        if convention == "following":
            return find_next_eligible_date(index, day)
        if convention == "preceding":
            return find_previous_eligible_date(index, day)
        left, right = (
            bisect_left(index._ordinals, ordinal) - 1,
            bisect_right(index._ordinals, ordinal),
        )
        # Missing either side is unknown outside coverage, not proof of nearest.
        if left < 0 or right >= len(index._ordinals):
            raise DateIndexError("Coverage cannot establish the nearest eligible date.")
        before, after = index.eligible_dates[left], index.eligible_dates[right]
        a, b = (day - before).days, (after - day).days
        return before if a < b or a == b and tie_break == "preceding" else after

    if days == 0:
        return roll(zero_policy)
    if day not in index.ordinal_positions:
        if anchor_treatment == "reject":
            raise DateIndexError("Non-eligible anchor is forbidden.")
        if anchor_treatment == "adjust":
            anchor = roll(anchor_convention)
            return get_date_from_ordinal(index, index.ordinal_positions[anchor] + days)
        position = (
            bisect_right(index._ordinals, ordinal) + days - 1
            if days > 0
            else bisect_left(index._ordinals, ordinal) + days
        )
    else:
        position = index.ordinal_positions[day] + days
    return get_date_from_ordinal(index, position)


def _copy(index, start, end, dates, **changes):
    dates = tuple(dates)
    return replace(
        index,
        start_date=start,
        end_date=end,
        eligible_dates=dates,
        ordinal_positions={day: position for position, day in enumerate(dates)},
        content_hash="",
        **changes,
    )


def slice_date_index(index, start, end=None):
    if isinstance(start, DateRange):
        if end is not None:
            raise TypeError("DateRange already supplies endpoints.")
        start, end = start.start, start.end
    dates = index.date_range(start, end)
    return _copy(index, start, end, dates)


def verify_date_index(index, *, calendar=None, registry=None):
    """Verify integrity and optionally compare a current source at the reuse boundary."""
    _active(index)
    if _digest(_payload(index)) != index.content_hash:
        raise DateIndexError("Index checksum mismatch.")
    reconstructed = replace(index)
    if (
        reconstructed._prefix != index._prefix
        or reconstructed._ordinals != index._ordinals
    ):
        raise DateIndexError("Derived index representation is corrupted.")
    if calendar is not None or registry is not None:
        _, _, current = _source(calendar, registry)
        if current != index.source_hash:
            raise DateIndexError("Calendar definitions changed; rebuild the index.")
    if index.kind == "trading":
        from .timezones import timezone_data_version

        if (
            index.timezone_version in (None, "system-zoneinfo")
            or index.timezone_version != timezone_data_version()
        ):
            raise DateIndexError(
                "Timezone rules cannot be verified; rebuild under a pinned timezone version."
            )
    return True


def invalidate_date_index(index, *, reason="Calendar definitions changed"):
    _active(index)
    return replace(index, is_valid=False, invalidation_reason=reason, content_hash="")


def extend_date_index(index, start, end, calendar=None, *, registry=None, **options):
    verify_date_index(index, calendar=calendar, registry=registry)
    if start > index.start_date or end < index.end_date:
        raise DateIndexError("Extension must contain existing coverage.")
    if index.kind != "calendar" and calendar is None and registry is None:
        raise TypeError("Extension requires the original calendar or registry.")
    builder = {
        "calendar": build_calendar_day_index,
        "business": build_business_day_index,
        "trading": build_trading_day_index,
    }[index.kind]
    if options.keys() - {"max_days"}:
        raise TypeError("Extension cannot change index policies or historical context.")
    common = dict(calendar_id=index.calendar_id, as_of=index.as_of, **options)
    if registry is None:
        common["calendar_version"] = index.calendar_version
    if index.kind != "calendar":
        common.update(version=index.selection_version, desk=index.desk)
    if index.kind != "calendar":
        common.update(calendar=calendar, registry=registry, policy=index.policy)
    result = builder(start, end, **common)
    if (
        slice_date_index(result, index.start_date, index.end_date).eligible_dates
        != index.eligible_dates
    ):
        raise DateIndexError(
            "Extended calculation changed existing indexed eligibility."
        )
    return result


def merge_date_indexes(indexes):
    """Consolidate overlapping/adjacent coverage of the same pinned calendar.

    Different sources, policies, versions or uncovered gaps are rejected. This
    operation does not silently redefine a composite calendar's eligibility.
    """
    values = tuple(islice(iter(indexes), 10001))
    if not values or len(values) > 10000:
        raise DateIndexError("Merge requires 1..10000 indexes.")
    for index in values:
        _active(index)
    ordered = sorted(values, key=lambda index: index.start_date)
    base = ordered[0]
    attributes = (
        "calendar_id",
        "calendar_version",
        "kind",
        "source_hash",
        "registry_hash",
        "as_of",
        "policy",
        "timezone_version",
        "calendar_versions",
        "selection_version",
        "desk",
    )
    dates, end = list(base.eligible_dates), base.end_date
    for index in ordered[1:]:
        if any(getattr(index, key) != getattr(base, key) for key in attributes):
            raise DateIndexError(
                "Cannot merge indexes with different version/policy pins."
            )
        if index.start_date > end:
            raise DateIndexError("Cannot infer eligibility in an uncovered gap.")
        stop = min(end, index.end_date)
        lo, hi = bisect_left(dates, index.start_date), bisect_left(dates, stop)
        other = index.eligible_dates[: bisect_left(index.eligible_dates, stop)]
        if tuple(dates[lo:hi]) != other:
            raise DateIndexError("Overlapping indexed eligibility conflicts.")
        dates.extend(index.eligible_dates[bisect_left(index.eligible_dates, end) :])
        end = max(end, index.end_date)
    return _copy(
        base,
        base.start_date,
        end,
        dates,
        is_projected=any(index.is_projected for index in values),
        warnings=tuple(
            sorted({warning for index in values for warning in index.warnings})
        ),
    )


def compare_date_indexes(first, second):
    _active(first)
    _active(second)
    start, end = (
        max(first.start_date, second.start_date),
        min(first.end_date, second.end_date),
    )
    a = (
        set()
        if start >= end
        else set(slice_date_index(first, start, end).eligible_dates)
    )
    b = (
        set()
        if start >= end
        else set(slice_date_index(second, start, end).eligible_dates)
    )
    return {
        "common": tuple(sorted(a & b)),
        "first_only": tuple(sorted(a - b)),
        "second_only": tuple(sorted(b - a)),
        "same_source": first.source_hash == second.source_hash,
        "same_coverage": (first.start_date, first.end_date)
        == (second.start_date, second.end_date),
        "same_content": first.content_hash == second.content_hash,
        "overlap": None if start >= end else DateRange(start, end),
    }


__all__ = (
    "BusinessDayIndex",
    "DateIndexError",
    "build_business_day_index",
    "build_calendar_day_index",
    "build_trading_day_index",
    "compare_date_indexes",
    "count_indexed_days",
    "extend_date_index",
    "find_next_eligible_date",
    "find_previous_eligible_date",
    "get_date_from_ordinal",
    "get_date_ordinal",
    "invalidate_date_index",
    "merge_date_indexes",
    "offset_indexed_days",
    "slice_date_index",
    "verify_date_index",
)
