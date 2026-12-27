"""What a swap needs from outside, and its schedule and lifecycle as they stand.

All three need no trade: a swap's fixings, periods and events exist whatever
parties are mapped to its roles.

* ``required_observables``: every fixing, rate, FX and volume input, with
  the days still missing and whether it is met at the cutoff.
* ``required_inputs``: every requirement a resolution still finds unmet,
  elections included.
* ``generate_schedule``: each leg's periods, fixing windows, payment dates,
  pinned futures contracts and which periods share a payment date.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ..requirements import RequirementKind, SwapRequirement, requirements_for
from ..resolution.engine import SwapResolutionEngine, SwapResolutionInputs
from ..schedules.alignment import PaymentGroup, payment_groups

__all__ = ["ObservableNeed", "SwapSchedule", "generate_schedule", "required_inputs", "required_observables"]

_OBSERVED = (RequirementKind.FIXING, RequirementKind.RATE, RequirementKind.FX, RequirementKind.VOLUME)


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservableNeed:
    kind: RequirementKind
    key: str  # benchmark id, rate id, FX pair or production key
    leg_id: str | None
    period_id: str | None
    window_start: date | None
    window_end: date | None
    needed_by: date | None
    met: bool  # known at the cutoff
    missing_days: tuple[date, ...] = ()  # fixing days still without a value at the evaluated day


def required_observables(swap, context, inputs: SwapResolutionInputs | None = None) -> tuple[ObservableNeed, ...]:
    """Observed inputs the swap needs, in requirement order, each marked met or not at the cutoff."""
    resolved = SwapResolutionEngine().resolve(swap, context, inputs)
    unmet = set(resolved.unresolved_requirements)
    periods = {(p.leg_id, p.period_id): p for p in resolved.periods}
    instrument = getattr(swap, "swap", None) or getattr(swap, "instrument", None) or swap
    needs = []
    for item in requirements_for(instrument, calendar=context.calendar).items:
        if item.kind not in _OBSERVED:
            continue
        period = periods.get((str(item.leg_id), str(item.period_id))) if item.leg_id is not None else None
        missing = period.missing_fixings.get(item.key, ()) if period is not None else ()
        needs.append(ObservableNeed(kind=item.kind, key=item.key,
                                    leg_id=None if item.leg_id is None else str(item.leg_id),
                                    period_id=None if item.period_id is None else str(item.period_id),
                                    window_start=item.window_start, window_end=item.window_end,
                                    needed_by=item.needed_by, met=item not in unmet, missing_days=tuple(missing)))
    return tuple(needs)


def required_inputs(swap, context, inputs: SwapResolutionInputs | None = None) -> tuple[SwapRequirement, ...]:
    """Every requirement still unmet at the cutoff, observations and elections alike."""
    return SwapResolutionEngine().resolve(swap, context, inputs).unresolved_requirements


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapSchedule:
    """Each leg's own periods; legs are never re-cut to match each other."""

    instrument_id: str
    version: int
    periods: dict  # leg id -> that leg's periods
    windows: dict  # (leg id, period id) -> benchmark fixing windows
    payment_dates: tuple[date, ...]
    pinned: dict  # (leg id, period id) -> PinnedSchedule
    payment_groups: tuple[PaymentGroup, ...]  # periods of different legs that share a payment date


def generate_schedule(swap, context, inputs: SwapResolutionInputs | None = None) -> SwapSchedule:
    """The schedule of the version in force at the cutoff."""
    state = SwapResolutionEngine().run(swap, context, inputs, through="schedules")
    result = state.schedules
    return SwapSchedule(instrument_id=str(state.terms.instrument.instrument_id), version=state.terms.version,
                        periods=dict(result.periods), windows=dict(result.windows),
                        payment_dates=result.payment_dates, pinned=dict(result.pinned),
                        payment_groups=payment_groups(state.terms.instrument, calendar=context.calendar))
