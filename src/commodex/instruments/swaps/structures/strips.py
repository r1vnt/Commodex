"""Swap strips: consecutive swaps with separate identities.

A strip is a set of swaps on the same terms, one per consecutive segment
(usually a month or a quarter). Unlike a single swap with many periods,
each segment is its own contract: it can be confirmed, amended, closed or
novated on its own. A strip is checked for gaps and overlaps.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from itertools import pairwise

from ..base import SwapInstrument, SwapPackage, SwapTrade
from ..exceptions import InvalidSwapContractError
from ..pricing.lagged import add_months

__all__ = [
    "SwapStrip",
    "month_segments",
    "swap_strip",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapStrip:
    strip_id: str
    swaps: tuple[SwapInstrument, ...]  # in date order, one per segment

    def __post_init__(self):
        swaps = tuple(self.swaps)
        if len(swaps) < 2:
            raise InvalidSwapContractError("A strip holds at least two swaps")
        if len({s.instrument_id for s in swaps}) != len(swaps):
            raise InvalidSwapContractError("Each swap in a strip has its own identity")
        for a, b in pairwise(swaps):
            if b.effective_date <= a.termination_date:
                raise InvalidSwapContractError(f"{a.instrument_id} and {b.instrument_id} overlap")
            if b.effective_date != a.termination_date + timedelta(days=1):
                raise InvalidSwapContractError(f"There is a gap between {a.instrument_id} and {b.instrument_id}")
        object.__setattr__(self, "swaps", swaps)

    @property
    def effective_date(self) -> date:
        return self.swaps[0].effective_date

    @property
    def termination_date(self) -> date:
        return self.swaps[-1].termination_date

    def swap(self, instrument_id: str) -> SwapInstrument:
        for s in self.swaps:
            if str(s.instrument_id) == str(instrument_id):
                return s
        raise KeyError(f"Strip {self.strip_id} has no swap {instrument_id}")

    def package(self, trades: Sequence[SwapTrade], *, agreed_at: datetime) -> SwapPackage:
        """The strip's trades agreed together; each still settles and closes on its own."""
        trades = tuple(trades)
        if {t.instrument.instrument_id for t in trades} != {s.instrument_id for s in self.swaps}:
            raise InvalidSwapContractError("Give exactly one trade for each swap in the strip")
        return SwapPackage(package_id=self.strip_id, trades=trades, agreed_at=agreed_at,
                           description=f"Strip {self.strip_id}")


def month_segments(start: date, end: date, *, months: int = 1) -> tuple[tuple[date, date], ...]:
    """Consecutive segments of ``months`` calendar months from ``start`` (a first of month) to ``end``."""
    if start.day != 1:
        raise InvalidSwapContractError("Month segments start on the first of a month")
    out, cursor = [], start
    while cursor <= end:
        nxt = add_months(cursor, months)
        out.append((cursor, min(nxt - timedelta(days=1), end)))
        cursor = nxt
    return tuple(out)


def swap_strip(*, strip_id: str, template: SwapInstrument, segments: Sequence[tuple[date, date]],
               id_format: str = "{strip_id}-{index:02d}") -> SwapStrip:
    """One swap per segment, each a copy of ``template`` with its own id and dates.

    The template's terms must hold for any segment: a per-period price or
    volume schedule tied to the template's own dates will be refused when a
    segment is built.
    """
    swaps = tuple(replace(template, instrument_id=id_format.format(strip_id=strip_id, index=i + 1, start=start),
                          effective_date=start, termination_date=end, version=1)
                  for i, (start, end) in enumerate(segments))
    return SwapStrip(strip_id=strip_id, swaps=swaps)
