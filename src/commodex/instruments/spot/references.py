"""Typed references shared with Base, Specifications and Observables."""

from dataclasses import dataclass

from ...core.conventions.types import ConventionReference
from ..base.references import BenchmarkReference, GradeReference, LocationReference, MarketReference
from ..base.types import CalendarReference, InstrumentReference, PartyReference
from ..observables.types import CommodityReference
from ..specifications.types import SpecificationReference
from .identifiers import ObligationId


@dataclass(frozen=True, slots=True, kw_only=True)
class ObligationReference:
    obligation_id: ObligationId

    def __post_init__(self):
        object.__setattr__(self, "obligation_id", ObligationId(self.obligation_id))


__all__ = [
    "BenchmarkReference", "CalendarReference", "CommodityReference", "ConventionReference",
    "GradeReference", "InstrumentReference", "LocationReference", "MarketReference",
    "ObligationReference", "PartyReference", "SpecificationReference",
]
