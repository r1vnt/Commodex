"""Core immutable types and vocabularies for multi-series observation alignment (Section 38)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..types import ObservationWindow

__all__ = (
    "AlignmentMethod",
    "AlignmentStatus",
    "AlignableObservation",
    "AlignmentMatch",
    "AlignmentDiagnostics",
    "AlignmentResult",
)


class AlignmentMethod(StrEnum):
    """Supported alignment methodologies (Section 38.1)."""

    EXACT = "exact"
    PREVIOUS = "previous"
    NEXT = "next"
    NEAREST = "nearest"
    AS_OF = "as_of"
    INTERVAL_OVERLAP = "interval_overlap"
    CALENDAR = "calendar"
    DELIVERY_PERIOD = "delivery_period"


class AlignmentStatus(StrEnum):
    """Outcome of aligning a single target key against a series of observations."""

    MATCHED = "matched"
    UNMATCHED = "unmatched"
    EXCLUDED_LOOKAHEAD = "excluded_lookahead"
    TOLERANCE_EXCEEDED = "tolerance_exceeded"
    AMBIGUOUS = "ambiguous"


def _exact_decimal(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not float)")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    return dec


def _opt_text(value: str | None, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _req_utc(value: datetime | UTCTimestamp, name: str) -> datetime:
    if isinstance(value, UTCTimestamp):
        return value.value
    if isinstance(value, datetime):
        return UTCTimestamp(value).value
    raise TypeError(f"{name} must be a timezone-aware datetime or UTCTimestamp")


def _opt_utc(value: datetime | UTCTimestamp | None, name: str) -> datetime | None:
    if value is None:
        return None
    return _req_utc(value, name)


def _opt_date(value: date | None, name: str) -> date | None:
    if value is None:
        return None
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact civil date or None")
    return value


def _normalize_currency(code: str | None, name: str = "currency") -> str | None:
    if code is None:
        return None
    txt = _text(code, name).upper()
    if len(txt) != 3 or not txt.isalpha():
        raise ValueError(f"{name} must be a 3-letter ISO currency code (got {code!r})")
    return txt


def _non_negative_timedelta(value: timedelta, name: str) -> timedelta:
    if not isinstance(value, timedelta):
        raise TypeError(f"{name} must be a timedelta")
    if value < timedelta(0):
        raise ValueError(f"{name} must be non-negative")
    return value


def _timedelta_seconds(delta: timedelta) -> Decimal:
    us = (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds
    return Decimal(us) / Decimal(1_000_000)


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


@dataclass(frozen=True, slots=True, kw_only=True)
class AlignableObservation:
    """Immutable observation record carrying independent observation, knowledge, and delivery times."""

    observation_id: str
    observable_reference: str
    value: Decimal
    unit: str
    currency: str | None = None
    observed_at: datetime
    available_at: datetime | None = None
    published_at: datetime | None = None
    reference_date: date | None = None
    delivery_start: datetime | None = None
    delivery_end: datetime | None = None
    interval: ObservationWindow | None = None
    session_id: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "observation_id", _text(self.observation_id, "observation_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        obs_ts = _req_utc(self.observed_at, "observed_at")
        object.__setattr__(self, "observed_at", obs_ts)
        object.__setattr__(self, "available_at", _opt_utc(self.available_at, "available_at"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        ref_d = _opt_date(self.reference_date, "reference_date")
        object.__setattr__(self, "reference_date", ref_d if ref_d is not None else obs_ts.date())
        d_start = _opt_utc(self.delivery_start, "delivery_start")
        d_end = _opt_utc(self.delivery_end, "delivery_end")
        if (d_start is None) != (d_end is None):
            raise ValueError("delivery_start and delivery_end must either both be provided or both be None")
        if d_start is not None and d_end is not None and d_end <= d_start:
            raise ValueError("delivery_end must be strictly after delivery_start")
        object.__setattr__(self, "delivery_start", d_start)
        object.__setattr__(self, "delivery_end", d_end)
        if self.interval is not None and not isinstance(self.interval, ObservationWindow):
            raise TypeError("interval must be an ObservationWindow or None")
        object.__setattr__(self, "session_id", _opt_text(self.session_id, "session_id"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def knowledge_time(self) -> datetime:
        """Earliest confirmed availability timestamp (``available_at`` -> ``published_at`` -> ``observed_at``)."""
        if self.available_at is not None:
            return self.available_at
        if self.published_at is not None:
            return self.published_at
        return self.observed_at

    def is_known_as_of(self, as_of: datetime | UTCTimestamp) -> bool:
        cutoff = _req_utc(as_of, "as_of")
        return self.knowledge_time <= cutoff


@dataclass(frozen=True, slots=True, kw_only=True)
class AlignmentMatch:
    """Single target-to-observation alignment outcome."""

    target_key: str
    target_timestamp: datetime | None = None
    target_date: date | None = None
    matched_observation: AlignableObservation | None = None
    status: AlignmentStatus
    method: AlignmentMethod
    time_difference: timedelta | None = None
    time_difference_seconds: Decimal | None = None
    overlap_ratio: Decimal | None = None
    reason: str = ""

    @property
    def is_matched(self) -> bool:
        return self.status is AlignmentStatus.MATCHED and self.matched_observation is not None


@dataclass(frozen=True, slots=True, kw_only=True)
class AlignmentDiagnostics:
    """Summary diagnostics for an alignment operation."""

    method: AlignmentMethod
    total_targets: int
    matched_count: int
    unmatched_count: int
    lookahead_excluded_count: int
    tolerance_exceeded_count: int
    max_time_difference: timedelta | None
    has_timing_mismatch: bool
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class AlignmentResult:
    """Complete immutable outcome of aligning a single series against target keys."""

    method: AlignmentMethod
    as_of: datetime | None
    matches: tuple[AlignmentMatch, ...]
    unmatched_target_keys: tuple[str, ...]
    diagnostics: AlignmentDiagnostics


def _build_diagnostics(
    method: AlignmentMethod,
    matches: tuple[AlignmentMatch, ...],
    warnings: tuple[str, ...] = (),
) -> AlignmentDiagnostics:
    matched = sum(1 for m in matches if m.is_matched)
    lookahead = sum(1 for m in matches if m.status is AlignmentStatus.EXCLUDED_LOOKAHEAD)
    tol_exc = sum(1 for m in matches if m.status is AlignmentStatus.TOLERANCE_EXCEEDED)
    unmatched = len(matches) - matched
    diffs = [abs(m.time_difference) for m in matches if m.is_matched and m.time_difference is not None]
    max_diff = max(diffs) if diffs else None
    return AlignmentDiagnostics(
        method=method,
        total_targets=len(matches),
        matched_count=matched,
        unmatched_count=unmatched,
        lookahead_excluded_count=lookahead,
        tolerance_exceeded_count=tol_exc,
        max_time_difference=max_diff,
        has_timing_mismatch=max_diff is not None and max_diff > timedelta(0),
        warnings=warnings,
    )
