"""The contract's lifecycle as it stands at the evaluated time.

Needs no holding: a listed contract has a listing status, dates and events
whether or not anyone holds it. Events dated on or before the evaluated day
have occurred; later ones are upcoming. Nothing is derived beyond what the
contract's lifecycle states.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from ....core.calendar.lifecycle.types import ContractEvent
from ..base import FuturesInstrument
from ..enums import ListingStatus
from ..expiry.dates import ContractDates, ContractPhase, contract_dates
from ..resolution.contract import _event_day, listing_status_at, visible_events
from ..resolution.engine import FuturesResolutionInputs, gather_inputs

__all__ = ["FuturesLifecycleView", "generate_lifecycle"]


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesLifecycleView:
    instrument_id: str
    as_of: datetime
    listing_status: ListingStatus
    status_basis: str  # "listing record", or how the status follows from the trading dates
    phase: ContractPhase
    dates: ContractDates
    occurred: tuple[ContractEvent, ...]
    upcoming: tuple[ContractEvent, ...]

    @property
    def next_event(self) -> ContractEvent | None:
        return self.upcoming[0] if self.upcoming else None


def generate_lifecycle(instrument: FuturesInstrument, context, inputs: FuturesResolutionInputs | None = None
                       ) -> FuturesLifecycleView:
    """Occurred and upcoming events, the listing status and the contract phase at ``context.effective_at``."""
    day: date = context.effective_at.date()
    entry = gather_inputs(instrument, context, inputs).chain_entry
    status, basis = listing_status_at(instrument, day, entry)
    dates = contract_dates(instrument, strict=False)
    upcoming = sorted((e for e in instrument.lifecycle.events if (d := _event_day(e)) is not None and d > day),
                      key=lambda e: (_event_day(e), e.event_type.value, e.occurrence_index))
    return FuturesLifecycleView(instrument_id=str(instrument.instrument_id), as_of=context.effective_at,
                                listing_status=status, status_basis=basis, phase=dates.phase(day), dates=dates,
                                occurred=visible_events(instrument, day), upcoming=tuple(upcoming))
