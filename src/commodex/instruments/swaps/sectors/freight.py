"""Freight swaps (section 15.6).

A freight swap averages a route or time-charter assessment over each
settlement month. Voyage routes are quoted per tonne; time-charter averages
per day of hire, so the volume is in days. Routes and indices are
configuration. A single-month cash-settled freight agreement is a forward,
not a swap (section 2.3).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar

from ...cashflows.schedules.frequencies import ScheduleFrequency
from .common import SectorSwap, text, unit_dimension

__all__ = ["FreightBasis", "FreightSwap"]


class FreightBasis(StrEnum):
    TONNES = "tonnes"  # a voyage route, quoted per tonne
    DAYS = "days"  # a time-charter average, quoted per day


@dataclass(frozen=True, slots=True, kw_only=True)
class FreightSwap(SectorSwap):
    """A route or time-charter average, on a volume in tonnes or days."""

    sector: ClassVar[str] = "freight"

    route: str
    basis: FreightBasis

    def _check(self) -> None:
        text(self.route, "route")
        object.__setattr__(self, "basis", FreightBasis(self.basis))
        self._require_floating("A freight swap")
        self._require_averaging("A freight swap")
        self._require_frequency("A freight swap", (ScheduleFrequency.MONTHLY, ScheduleFrequency.QUARTERLY))
        wanted = "mass" if self.basis is FreightBasis.TONNES else "time"
        for leg in self.swap.legs:
            unit = leg.quantity_rule.unit
            if unit_dimension(unit) != wanted:
                self._fail(f"leg {leg.leg_id} measures {unit}; a {self.basis.value} freight swap needs "
                           f"{'tonnes' if wanted == 'mass' else 'days'}")
        if len(self.swap.periods(self.swap.legs[0].leg_id)) < 2:
            self._fail("one settlement is a forward freight agreement, not a swap")
