"""Steps 1 and 2: the terms in force at the cutoff, and each leg's schedule.

The terms come from the swap's version history when one is supplied or
provided: the version recorded by the cutoff is the one resolved, so a
resolution at an earlier cutoff uses the terms in force then. Without a
history the instrument given is resolved as it stands.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date

from ..base import SwapInstrument, SwapLegPeriod, SwapTrade
from ..exceptions import SwapValidationError
from ..lifecycle.amendments import SwapVersion, SwapVersionHistory
from ..pricing.futures_based import PinnedSchedule
from ..results.diagnostics import ComponentStatus, Severity

__all__ = ["BenchmarkWindow", "ScheduleResult", "TermsResult", "resolve_schedules", "resolve_terms"]


@dataclass(frozen=True, slots=True, kw_only=True)
class TermsResult:
    instrument: SwapInstrument
    version: int
    history: SwapVersionHistory | None = None
    version_record: SwapVersion | None = None
    trade: SwapTrade | None = None
    status: ComponentStatus = ComponentStatus.RESOLVED


@dataclass(frozen=True, slots=True, kw_only=True)
class BenchmarkWindow:
    benchmark_id: str
    start: date
    end: date


@dataclass(frozen=True, slots=True, kw_only=True)
class ScheduleResult:
    """Every leg's periods, with each period's benchmark fixing windows and payment date."""

    periods: Mapping[str, tuple[SwapLegPeriod, ...]]
    windows: Mapping[tuple[str, str], tuple[BenchmarkWindow, ...]]
    payment_dates: tuple[date, ...]
    pinned: Mapping[tuple[str, str], PinnedSchedule] = field(default_factory=dict)  # leg and period -> contracts
    status: ComponentStatus = ComponentStatus.RESOLVED

    def period(self, leg_id: str, period_id: str) -> SwapLegPeriod:
        for p in self.periods[str(leg_id)]:
            if str(p.period_id) == str(period_id):
                return p
        raise KeyError((leg_id, period_id))


def resolve_terms(state) -> TermsResult:
    history: SwapVersionHistory | None = state.inputs.history
    if history is None:
        instrument = state.instrument
        version = getattr(instrument.version, "value", instrument.version)
        return TermsResult(instrument=instrument, version=int(version), trade=state.inputs.trade)
    try:
        record = history.in_force(state.known_at)
    except Exception as exc:
        state.diagnose("terms", "no_version", f"No version of the swap was recorded by the cutoff: {exc}",
                       Severity.UNRESOLVED)
        raise
    return TermsResult(instrument=record.instrument, version=record.version, history=history.up_to(state.known_at),
                       version_record=record, trade=state.inputs.trade or record.trade)


def resolve_schedules(state) -> ScheduleResult:
    instrument = state.terms.instrument
    calendar = state.context.calendar
    periods, windows = {}, {}
    for leg in instrument.legs:
        leg_periods = instrument.periods(leg.leg_id, calendar=calendar)
        periods[str(leg.leg_id)] = leg_periods
        rule = leg.price_rule
        for p in leg_periods:
            windows[(str(leg.leg_id), str(p.period_id))] = tuple(
                BenchmarkWindow(benchmark_id=b.benchmark_id, start=s, end=e)
                for b, s, e in (rule.benchmark_windows(p.accrual_start, p.accrual_end) if leg.benchmarks else ()))
    return ScheduleResult(periods=periods, windows=windows, pinned=_pinned(state, windows),
                          payment_dates=instrument.payment_dates(calendar=calendar))


def _pinned(state, windows) -> dict[tuple[str, str], PinnedSchedule]:
    """The pinned futures contracts for each period priced off benchmarks: supplied first, then the provider."""
    pinned = {(str(leg), str(period)): s for (leg, period), s in state.inputs.pinned.items()}
    provider = state.context.pinned_contract_provider
    if provider is None:
        return pinned
    iid = str(state.terms.instrument.instrument_id)
    for (leg_id, period_id), spans in windows.items():
        if not spans or (leg_id, period_id) in pinned:
            continue
        start, end = min(w.start for w in spans), max(w.end for w in spans)
        schedule = provider.pinned_schedule(iid, leg_id, period_id, start, end, known_at=state.known_at)
        if schedule is not None:
            if not isinstance(schedule, PinnedSchedule):
                raise SwapValidationError(f"The pinned contract provider returned {type(schedule).__name__} for "
                                          f"{leg_id} {period_id}; expected a PinnedSchedule")
            pinned[(leg_id, period_id)] = schedule
    return pinned
