"""Location and quality swaps: related benchmarks at different places or grades.

A floating-for-floating swap whose two benchmarks price the same commodity
at two delivery points, or two grades at one point. The relationship is
recorded, and the benchmarks must already be comparable: the same quotation
currency and unit, or a stated conversion on the leg. Nothing here infers
a freight or quality differential; an agreed differential is a term.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ...base.references import BenchmarkReference
from ..base import SwapInstrument
from ..contracts.basis import FIRST_LEG, SECOND_LEG, basis_swap
from ..exceptions import InvalidSwapContractError

__all__ = [
    "RelatedBenchmarkSwap",
    "Relationship",
    "location_swap",
    "quality_swap",
]


class Relationship(StrEnum):
    LOCATION = "location"  # the same commodity at different places
    QUALITY = "quality"  # different grades or specifications


@dataclass(frozen=True, slots=True, kw_only=True)
class RelatedBenchmarkSwap:
    """A basis swap together with what relates its two benchmarks."""

    instrument: SwapInstrument
    relationship: Relationship
    first_label: str  # e.g. the first location or grade
    second_label: str

    @property
    def first_leg(self):
        return self.instrument.leg(FIRST_LEG)

    @property
    def second_leg(self):
        return self.instrument.leg(SECOND_LEG)


def _comparable(first: BenchmarkReference, second: BenchmarkReference) -> None:
    for attr in ("currency", "unit"):
        a, b = getattr(first, attr), getattr(second, attr)
        if a is not None and b is not None and a != b:
            raise InvalidSwapContractError(
                f"{first.benchmark_id} and {second.benchmark_id} are quoted in different {attr}s ({a}, {b}); "
                "state a converted benchmark before relating them")
    if first.commodity_id is not None and second.commodity_id is not None and \
            first.commodity_id != second.commodity_id:
        raise InvalidSwapContractError(
            f"{first.benchmark_id} and {second.benchmark_id} price different commodities; "
            "use an intercommodity or processing structure")


def _related(relationship: Relationship, *, first_label: str, second_label: str,
             first_benchmark: BenchmarkReference, second_benchmark: BenchmarkReference, common_pricing,
             **terms) -> RelatedBenchmarkSwap:
    if not first_label.strip() or not second_label.strip() or first_label == second_label:
        raise InvalidSwapContractError(f"Name the two {relationship.value}s, and make them differ")
    _comparable(first_benchmark, second_benchmark)
    if common_pricing is None:
        raise InvalidSwapContractError("State whether the two benchmarks price on common days (a required term)")
    instrument = basis_swap(first_benchmark=first_benchmark, second_benchmark=second_benchmark,
                            common_pricing=common_pricing, **terms)
    return RelatedBenchmarkSwap(instrument=instrument, relationship=relationship, first_label=first_label,
                                second_label=second_label)


def location_swap(*, first_location: str, second_location: str, **terms) -> RelatedBenchmarkSwap:
    """The same commodity priced at two locations; ``spread`` is any agreed location differential."""
    return _related(Relationship.LOCATION, first_label=first_location, second_label=second_location, **terms)


def quality_swap(*, first_grade: str, second_grade: str, **terms) -> RelatedBenchmarkSwap:
    """Two grades of one commodity; ``spread`` is any agreed quality differential."""
    return _related(Relationship.QUALITY, first_label=first_grade, second_label=second_grade, **terms)
