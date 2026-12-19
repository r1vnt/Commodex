"""Operational laytime counting built on Core calendar durations and Logistics observables (Section 23.2).

Enforces explicit laytime commencement, exclusions, interruptions, reversibility, and
"once on demurrage, always on demurrage" semantics — never assuming raw elapsed voyage
time equals chargeable laytime.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from ....core.calendar.durations import elapsed_hours
from ....core.calendar.types import UTCTimestamp
from ...observables.logistics.laytime import (
    LaytimeExceptionPeriod,
    LaytimeObservation,
    compute_laytime_outcome,
)
from ...observables.logistics.types import LaytimeBasis
from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from .base import LaytimeTimeUnit, convert_time_duration

__all__ = (
    "LaytimePortSpec",
    "LaytimeEvaluation",
    "evaluate_laytime_port",
    "evaluate_laytime_ports",
)

_ZERO = Decimal("0")


def _req_utc(dt: datetime | UTCTimestamp, name: str) -> datetime:
    if isinstance(dt, UTCTimestamp):
        return dt.value
    if isinstance(dt, datetime):
        return UTCTimestamp(dt).value
    raise TypeError(f"{name} must be a timezone-aware datetime or UTCTimestamp")


@dataclass(frozen=True, slots=True, kw_only=True)
class LaytimePortSpec:
    """Explicit contractual laytime statement for a single port call (load or discharge).

    Supply EITHER:
    - ``observation``: a validated :class:`LaytimeObservation` from ``observables/logistics/laytime.py``, OR
    - ``commenced_at`` (or ``nor_tendered_at`` + ``notice_time_hours``) and ``completed_at`` plus
      explicit ``exceptions`` (e.g. weather, SHEX weekends/holidays, shifting), OR
    - ``counted_laytime`` with ``is_chargeable_laytime=True`` confirming exclusions/commencement have
      already been applied.
    """

    port_id: str
    allowed_laytime: Decimal | None = None
    time_unit: LaytimeTimeUnit = LaytimeTimeUnit.HOURS
    laytime_basis: LaytimeBasis = LaytimeBasis.SHINC
    observation: LaytimeObservation | None = None
    nor_tendered_at: datetime | None = None
    notice_time_hours: Decimal = _ZERO  # e.g. 6 hours NOR turn-time before laytime commences
    commenced_at: datetime | None = None
    completed_at: datetime | None = None
    exceptions: tuple[LaytimeExceptionPeriod, ...] = ()
    counted_laytime: Decimal | None = None
    is_chargeable_laytime: bool = True  # Must be True; rejects raw voyage elapsed duration
    once_on_demurrage_always_on_demurrage: bool = True
    all_time_saved_excluded_hours: Decimal = _ZERO  # Additional excluded hours saved (for ATS despatch)

    def __post_init__(self) -> None:
        object.__setattr__(self, "port_id", _text(self.port_id, "port_id"))
        tu = self.time_unit if isinstance(self.time_unit, LaytimeTimeUnit) else LaytimeTimeUnit(str(self.time_unit))
        object.__setattr__(self, "time_unit", tu)
        lb = self.laytime_basis if isinstance(self.laytime_basis, LaytimeBasis) else LaytimeBasis(str(self.laytime_basis))
        object.__setattr__(self, "laytime_basis", lb)
        if not self.is_chargeable_laytime:
            raise ValueError(
                "LaytimePortSpec requires chargeable laytime reflecting exclusions and commencement rules; "
                "raw elapsed voyage time cannot be used directly as laytime"
            )
        if self.allowed_laytime is not None:
            al = _exact_decimal(self.allowed_laytime, "allowed_laytime")
            if al < _ZERO:
                raise ValueError("allowed_laytime must be >= 0")
            object.__setattr__(self, "allowed_laytime", al)
        nth = _exact_decimal(self.notice_time_hours, "notice_time_hours")
        if nth < _ZERO:
            raise ValueError("notice_time_hours must be >= 0")
        object.__setattr__(self, "notice_time_hours", nth)
        if self.nor_tendered_at is not None:
            object.__setattr__(self, "nor_tendered_at", _req_utc(self.nor_tendered_at, "nor_tendered_at"))
        if self.commenced_at is not None:
            object.__setattr__(self, "commenced_at", _req_utc(self.commenced_at, "commenced_at"))
        if self.completed_at is not None:
            object.__setattr__(self, "completed_at", _req_utc(self.completed_at, "completed_at"))
        if self.counted_laytime is not None:
            cl = _exact_decimal(self.counted_laytime, "counted_laytime")
            if cl < _ZERO:
                raise ValueError("counted_laytime must be >= 0")
            object.__setattr__(self, "counted_laytime", cl)
        excs = tuple(self.exceptions)
        for exc in excs:
            if not isinstance(exc, LaytimeExceptionPeriod):
                raise TypeError("exceptions must contain LaytimeExceptionPeriod instances")
        object.__setattr__(self, "exceptions", excs)
        ats = _exact_decimal(self.all_time_saved_excluded_hours, "all_time_saved_excluded_hours")
        if ats < _ZERO:
            raise ValueError("all_time_saved_excluded_hours must be >= 0")
        object.__setattr__(self, "all_time_saved_excluded_hours", ats)
        if self.observation is not None and not isinstance(self.observation, LaytimeObservation):
            raise TypeError("observation must be a LaytimeObservation or None")

        has_obs = self.observation is not None
        has_counted = self.counted_laytime is not None
        has_window = self.completed_at is not None and (self.commenced_at is not None or self.nor_tendered_at is not None)
        if not (has_obs or has_counted or has_window):
            raise ValueError(
                f"LaytimePortSpec {self.port_id!r} requires observation, counted_laytime, or commencement/completion window"
            )


@dataclass(frozen=True, slots=True, kw_only=True)
class LaytimeEvaluation:
    """Exact evaluated laytime balance in hours (and convertible to days) across one or more ports."""

    allowed_hours: Decimal
    counted_hours: Decimal
    excluded_hours: Decimal
    ignored_post_demurrage_exception_hours: Decimal
    demurrage_hours: Decimal
    despatch_working_hours: Decimal
    despatch_all_time_hours: Decimal
    reversible: bool = False
    port_ids: tuple[str, ...] = ()

    def demurrage_duration(self, unit: LaytimeTimeUnit) -> Decimal:
        return convert_time_duration(self.demurrage_hours, LaytimeTimeUnit.HOURS, unit)

    def despatch_duration(self, unit: LaytimeTimeUnit, *, all_time_saved: bool = False) -> Decimal:
        hrs = self.despatch_all_time_hours if all_time_saved else self.despatch_working_hours
        return convert_time_duration(hrs, LaytimeTimeUnit.HOURS, unit)


def _compute_window_counted_hours(
    commenced_at: datetime,
    completed_at: datetime,
    allowed_hours: Decimal,
    exceptions: tuple[LaytimeExceptionPeriod, ...],
    *,
    once_on_demurrage_always_on_demurrage: bool,
) -> tuple[Decimal, Decimal, Decimal]:
    """Chronologically apply exceptions, enforcing once-on-demurrage-always-on-demurrage when enabled.

    Returns ``(counted_hours, applied_excluded_hours, ignored_post_demurrage_exception_hours)``.
    """
    if completed_at < commenced_at:
        raise ValueError("completed_at cannot precede commenced_at")
    gross_hrs = elapsed_hours(commenced_at, completed_at, as_decimal=True)
    assert isinstance(gross_hrs, Decimal)

    # Clamp and sort exceptions within [commenced_at, completed_at]
    clamped: list[tuple[datetime, datetime, Decimal]] = []
    for exc in exceptions:
        s = max(exc.start_at, commenced_at)
        e = min(exc.end_at, completed_at)
        if e > s:
            clamped.append((s, e, exc.deduction_fraction))
    clamped.sort(key=lambda item: (item[0], item[1]))

    if not once_on_demurrage_always_on_demurrage:
        excluded = sum(
            (elapsed_hours(s, e, as_decimal=True) * frac for s, e, frac in clamped),
            _ZERO,
        )
        assert isinstance(excluded, Decimal)
        if excluded > gross_hrs:
            raise ValueError(f"Excluded laytime hours ({excluded}) exceed gross laytime window ({gross_hrs})")
        return gross_hrs - excluded, excluded, _ZERO

    # Chronological walk: exceptions count only while cumulative counted laytime < allowed_hours
    cursor = commenced_at
    counted = _ZERO
    applied_excl = _ZERO
    ignored_excl = _ZERO

    for s, e, frac in clamped:
        if s > cursor:
            seg = elapsed_hours(cursor, s, as_decimal=True)
            assert isinstance(seg, Decimal)
            counted += seg
            cursor = s
        if e <= cursor:
            continue
        seg_dur = elapsed_hours(cursor, e, as_decimal=True)
        assert isinstance(seg_dur, Decimal)
        if counted >= allowed_hours:
            # Already on demurrage: exception does NOT interrupt demurrage ("once on demurrage, always on demurrage")
            counted += seg_dur
            ignored_excl += seg_dur * frac
        else:
            # Effective counting rate during partial exception is (1 - frac)
            rate = Decimal("1") - frac
            if rate == _ZERO:
                applied_excl += seg_dur
            else:
                remaining_allowed = allowed_hours - counted
                max_counted_in_seg = seg_dur * rate
                if max_counted_in_seg <= remaining_allowed:
                    counted += max_counted_in_seg
                    applied_excl += seg_dur * frac
                else:
                    # Vessel enters demurrage mid-exception; time before expiry gets deduction, time after does not
                    hours_until_dem = remaining_allowed / rate
                    post_dem_hours = seg_dur - hours_until_dem
                    applied_excl += hours_until_dem * frac
                    ignored_excl += post_dem_hours * frac
                    counted = allowed_hours + post_dem_hours
        cursor = e

    if completed_at > cursor:
        tail = elapsed_hours(cursor, completed_at, as_decimal=True)
        assert isinstance(tail, Decimal)
        counted += tail

    return counted, applied_excl, ignored_excl


def evaluate_laytime_port(spec: LaytimePortSpec) -> LaytimeEvaluation:
    """Evaluate a single port's operational laytime statement."""
    if not isinstance(spec, LaytimePortSpec):
        raise TypeError("spec must be a LaytimePortSpec")

    if spec.observation is not None:
        obs = spec.observation
        allowed_hrs = (
            convert_time_duration(spec.allowed_laytime, spec.time_unit, LaytimeTimeUnit.HOURS)
            if spec.allowed_laytime is not None
            else obs.laytime_allowed_hours
        )
        if allowed_hrs is None:
            raise ValueError(f"Port {spec.port_id!r}: allowed_laytime required on LaytimePortSpec or LaytimeObservation")
        if obs.laytime_allowed_hours is not None and spec.allowed_laytime is None:
            outcome = compute_laytime_outcome(obs)
            counted_hrs = outcome.laytime_used_hours
            excl_hrs = outcome.excluded_hours
            dem_hrs = outcome.demurrage_hours
            desp_wts = outcome.despatch_hours
        else:
            counted_hrs = obs.laytime_used_hours
            excl_hrs = sum((e.excluded_hours for e in obs.exceptions), _ZERO)
            diff = counted_hrs - allowed_hrs
            dem_hrs = diff if diff > _ZERO else _ZERO
            desp_wts = -diff if diff < _ZERO else _ZERO
        desp_ats = (desp_wts + spec.all_time_saved_excluded_hours) if desp_wts > _ZERO else _ZERO
        return LaytimeEvaluation(
            allowed_hours=allowed_hrs,
            counted_hours=counted_hrs,
            excluded_hours=excl_hrs,
            ignored_post_demurrage_exception_hours=_ZERO,
            demurrage_hours=dem_hrs,
            despatch_working_hours=desp_wts,
            despatch_all_time_hours=desp_ats,
            reversible=False,
            port_ids=(spec.port_id,),
        )

    if spec.allowed_laytime is None:
        raise ValueError(f"Port {spec.port_id!r}: allowed_laytime is required")
    allowed_hrs = convert_time_duration(spec.allowed_laytime, spec.time_unit, LaytimeTimeUnit.HOURS)

    if spec.counted_laytime is not None:
        counted_hrs = convert_time_duration(spec.counted_laytime, spec.time_unit, LaytimeTimeUnit.HOURS)
        excl_hrs = sum((e.excluded_hours for e in spec.exceptions), _ZERO)
        ignored_hrs = _ZERO
    else:
        assert spec.completed_at is not None
        if spec.commenced_at is not None:
            start = spec.commenced_at
        else:
            assert spec.nor_tendered_at is not None
            # Exact microsecond offset from NOR tender + contractual turn-time
            turn_us = int(spec.notice_time_hours * Decimal("3600000000"))
            start = spec.nor_tendered_at + timedelta(microseconds=turn_us)
        counted_hrs, excl_hrs, ignored_hrs = _compute_window_counted_hours(
            start,
            spec.completed_at,
            allowed_hrs,
            spec.exceptions,
            once_on_demurrage_always_on_demurrage=spec.once_on_demurrage_always_on_demurrage,
        )

    diff = counted_hrs - allowed_hrs
    dem_hrs = diff if diff > _ZERO else _ZERO
    desp_wts = -diff if diff < _ZERO else _ZERO
    desp_ats = (desp_wts + spec.all_time_saved_excluded_hours) if desp_wts > _ZERO else _ZERO
    return LaytimeEvaluation(
        allowed_hours=allowed_hrs,
        counted_hours=counted_hrs,
        excluded_hours=excl_hrs,
        ignored_post_demurrage_exception_hours=ignored_hrs,
        demurrage_hours=dem_hrs,
        despatch_working_hours=desp_wts,
        despatch_all_time_hours=desp_ats,
        reversible=False,
        port_ids=(spec.port_id,),
    )


def evaluate_laytime_ports(
    ports: Sequence[LaytimePortSpec],
    *,
    reversible: bool = False,
) -> LaytimeEvaluation:
    """Evaluate laytime across one or more ports under reversible (pooled) or non-reversible (per-port) rules."""
    if not ports:
        raise ValueError("evaluate_laytime_ports requires at least one LaytimePortSpec")
    per_port = [evaluate_laytime_port(p) for p in ports]
    port_ids = tuple(p.port_id for p in ports)
    total_allowed = sum((e.allowed_hours for e in per_port), _ZERO)
    total_counted = sum((e.counted_hours for e in per_port), _ZERO)
    total_excluded = sum((e.excluded_hours for e in per_port), _ZERO)
    total_ignored = sum((e.ignored_post_demurrage_exception_hours for e in per_port), _ZERO)

    if reversible:
        diff = total_counted - total_allowed
        dem_hrs = diff if diff > _ZERO else _ZERO
        desp_wts = -diff if diff < _ZERO else _ZERO
        extra_ats = sum((p.all_time_saved_excluded_hours for p in ports), _ZERO)
        desp_ats = (desp_wts + extra_ats) if desp_wts > _ZERO else _ZERO
    else:
        dem_hrs = sum((e.demurrage_hours for e in per_port), _ZERO)
        desp_wts = sum((e.despatch_working_hours for e in per_port), _ZERO)
        desp_ats = sum((e.despatch_all_time_hours for e in per_port), _ZERO)

    return LaytimeEvaluation(
        allowed_hours=total_allowed,
        counted_hours=total_counted,
        excluded_hours=total_excluded,
        ignored_post_demurrage_exception_hours=total_ignored,
        demurrage_hours=dem_hrs,
        despatch_working_hours=desp_wts,
        despatch_all_time_hours=desp_ats,
        reversible=reversible,
        port_ids=port_ids,
    )
