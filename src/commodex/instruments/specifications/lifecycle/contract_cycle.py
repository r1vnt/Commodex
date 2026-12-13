"""Versioned selection of a Calendar listing cycle."""

from dataclasses import dataclass
from datetime import date

from ....core.calendar.cycles.base import get_contract_cycle
from ....core.calendar.cycles.enums import CycleType
from ....core.calendar.cycles.generation import generate_contract_tenors, generate_hybrid_cycle
from ..identifiers import _text


@dataclass(frozen=True, slots=True)
class ContractCycleReference:
    cycle_id: str
    version: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "cycle_id", _text(self.cycle_id, "cycle_id"))
        if self.version is not None:
            object.__setattr__(self, "version", _text(self.version, "version"))

    def generate(self, product_id, *, registry=None, effective_date=None, as_of=None,
                 start=None, reference_date=None, count=None, end=None):
        anchor = reference_date if reference_date is not None else start
        if effective_date is None and type(anchor) is date:
            effective_date = anchor
        cycle = get_contract_cycle(self.cycle_id, version=self.version, registry=registry,
                                   effective_date=effective_date, as_of=as_of)
        if cycle.product_id != product_id:
            raise ValueError("Listing cycle belongs to another product")
        if count is not None and (type(count) is not int or count < 0):
            raise ValueError("Expected a non-negative tenor count")
        if count == 0:
            return ()
        if cycle.cycle_type in (
            CycleType.CONSECUTIVE_DAILY, CycleType.CONSECUTIVE_WEEKLY, CycleType.SERIAL,
            CycleType.HYBRID, CycleType.EXPLICIT_LISTING, CycleType.DEFERRED,
        ):
            if not cycle.listing_rules:
                raise ValueError("Calendar listing rules required for this cycle")
            if type(anchor) is not date or end is not None or (start is not None and start != anchor):
                raise ValueError("Rule-based listings require one reference date and no end")
            return generate_hybrid_cycle(cycle, anchor)[:count]
        return generate_contract_tenors(cycle, start=start, count=count, end=end,
                                        reference_date=reference_date, as_of=as_of)
