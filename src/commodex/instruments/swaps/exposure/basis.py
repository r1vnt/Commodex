"""Benchmark exposure, with basis swaps kept as two benchmarks (section 16).

A basis swap prices two benchmarks of the same commodity, for example a hub
index against a futures settlement. Its exposure is two records, one per
benchmark, and they are never netted: the commodity is the same but the
prices are not, and the gap between them is exactly what the swap is about.

Totals here are therefore keyed by benchmark and unit, never by commodity.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from ..exceptions import SwapValidationError
from .fixing import SwapFixingSplit

__all__ = ["BasisExposure", "BenchmarkTotal", "basis_exposures", "benchmark_totals"]


@dataclass(frozen=True, slots=True, kw_only=True)
class BenchmarkTotal:
    """Unfixed quantity summed for one benchmark in one unit. A sum stays unknown if any part is unknown."""

    benchmark_id: str
    unit: str
    unfixed_quantity: Decimal | None
    splits: tuple[str, ...]  # exposure ids that make it up

    @property
    def known(self) -> bool:
        return self.unfixed_quantity is not None


def benchmark_totals(splits: Iterable[SwapFixingSplit], *, perspective: str | None = None) -> tuple[BenchmarkTotal, ...]:
    """Unfixed quantity per benchmark and unit, in first-seen order.

    Splits must share one perspective. Different benchmarks are never added
    together, even when they price the same commodity.
    """
    splits = tuple(splits)
    perspectives = {s.perspective for s in splits}
    if len(perspectives) > 1:
        raise SwapValidationError(f"Splits from several perspectives ({', '.join(sorted(perspectives))}) "
                                  "cannot be totalled")
    if perspective is not None and perspectives and perspectives != {perspective}:
        raise SwapValidationError(f"The splits are from {perspectives.pop()}'s side, not {perspective}'s")
    groups: dict[tuple[str, str], list[SwapFixingSplit]] = {}
    for split in splits:
        groups.setdefault((split.benchmark_id, split.unit), []).append(split)
    totals = []
    for (benchmark_id, unit), members in groups.items():
        unknown = any(m.unfixed_quantity is None for m in members)
        total = None if unknown else sum((m.unfixed_quantity for m in members), start=Decimal(0))
        totals.append(BenchmarkTotal(benchmark_id=benchmark_id, unit=unit, unfixed_quantity=total,
                                     splits=tuple(m.exposure_id for m in members)))
    return tuple(totals)


@dataclass(frozen=True, slots=True, kw_only=True)
class BasisExposure:
    """Both benchmarks of a basis swap for one pricing period, side by side and never netted."""

    instrument_id: str
    period_key: str  # the pricing period the two legs share (the payment date)
    first: SwapFixingSplit
    second: SwapFixingSplit
    nettable: bool = False  # always False: same commodity is not the same price

    @property
    def benchmarks(self) -> tuple[str, str]:
        return self.first.benchmark_id, self.second.benchmark_id


def basis_exposures(instrument, splits: Iterable[SwapFixingSplit], *, calendar=None) -> tuple[BasisExposure, ...]:
    """The two benchmark records of each pricing period of a two-benchmark swap.

    Legs are paired by payment date. A swap pricing anything other than
    exactly two benchmarks is refused.
    """
    splits = tuple(s for s in splits if s.instrument_id == str(instrument.instrument_id))
    benchmarks = list(dict.fromkeys(s.benchmark_id for s in splits))
    if len(benchmarks) != 2:
        raise SwapValidationError(f"A basis view needs exactly two benchmarks; {instrument.instrument_id} has "
                                  f"{len(benchmarks)}")
    payment = {(str(leg.leg_id), str(p.period_id)): p.payment_date.isoformat()
               for leg in instrument.legs for p in instrument.periods(leg.leg_id, calendar=calendar)}
    by_period: dict[str, dict[str, SwapFixingSplit]] = {}
    for split in splits:
        by_period.setdefault(payment[(split.leg_id, split.period_id)], {})[split.benchmark_id] = split
    out = []
    for key, pair in by_period.items():
        if set(pair) != set(benchmarks):
            raise SwapValidationError(f"Payment date {key} prices {', '.join(sorted(pair))}, not both benchmarks")
        out.append(BasisExposure(instrument_id=str(instrument.instrument_id), period_key=key,
                                 first=pair[benchmarks[0]], second=pair[benchmarks[1]]))
    return tuple(out)
