"""A swap's lifecycle as it stands at the evaluated time.

Needs no trade. The contract state comes from the shared four-state rule
(created, active, terminated, completed); each period keeps its own fixing,
determination and payment state. Occurred events are the versions and
elections recorded by the cutoff; upcoming ones are the dated steps still
ahead: fixing windows opening and closing, determinations and payments.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from ..enums import ContractState
from ..resolution.engine import SwapResolutionEngine, SwapResolutionInputs
from ..results.period_result import SwapPeriodResult

__all__ = ["SwapLifecycleView", "UpcomingEvent", "generate_lifecycle"]


@dataclass(frozen=True, slots=True, kw_only=True)
class UpcomingEvent:
    on: date
    kind: str  # "fixing_starts", "fixing_ends", "determination" or "payment"
    leg_id: str
    period_id: str


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapLifecycleView:
    instrument_id: str
    as_of: datetime
    version: int
    contract_state: ContractState
    periods: tuple[SwapPeriodResult, ...]
    occurred: tuple[tuple, ...]  # (recorded at, event, reference): versions and elections known at the cutoff
    upcoming: tuple[UpcomingEvent, ...]

    @property
    def next_event(self) -> UpcomingEvent | None:
        return self.upcoming[0] if self.upcoming else None


_ORDER = {"fixing_starts": 0, "fixing_ends": 1, "determination": 2, "payment": 3}


def generate_lifecycle(swap, context, inputs: SwapResolutionInputs | None = None) -> SwapLifecycleView:
    """Contract and period states, occurred events and upcoming dated steps at ``context.effective_at``."""
    engine = SwapResolutionEngine()
    state = engine.run(swap, context, inputs)
    resolved = engine.finish(state)
    day = context.effective_at.date()
    upcoming = []
    for p in resolved.periods:
        for w in state.schedules.windows.get((p.leg_id, p.period_id), ()):
            upcoming += [UpcomingEvent(on=w.start, kind="fixing_starts", leg_id=p.leg_id, period_id=p.period_id),
                         UpcomingEvent(on=w.end, kind="fixing_ends", leg_id=p.leg_id, period_id=p.period_id)]
        upcoming += [UpcomingEvent(on=p.determination_date, kind="determination", leg_id=p.leg_id,
                                   period_id=p.period_id),
                     UpcomingEvent(on=p.payment_date, kind="payment", leg_id=p.leg_id, period_id=p.period_id)]
    upcoming = sorted({e for e in upcoming if e.on > day},
                      key=lambda e: (e.on, _ORDER[e.kind], e.leg_id, e.period_id))
    return SwapLifecycleView(instrument_id=resolved.instrument_id, as_of=context.effective_at,
                             version=resolved.source_version, contract_state=resolved.contract_state,
                             periods=resolved.periods, occurred=resolved.lifecycle_events, upcoming=tuple(upcoming))
