"""Identifiable assessment and externally supplied reference series."""

from dataclasses import dataclass
from datetime import date

from ..identifiers import _text
from .enums import ReferenceSelection, UnderlyingType


@dataclass(frozen=True, slots=True)
class BenchmarkUnderlying:
    benchmark_id: str
    observation_date: date | None = None
    underlying_type = UnderlyingType.BENCHMARK
    selection = ReferenceSelection.BENCHMARK_OBSERVATION

    def __post_init__(self):
        object.__setattr__(self, "benchmark_id", _text(self.benchmark_id, "benchmark_id"))
        if self.observation_date is not None and type(self.observation_date) is not date:
            raise TypeError("Expected observation date")


@dataclass(frozen=True, slots=True)
class ExternalUnderlying:
    reference_id: str
    underlying_type = UnderlyingType.EXTERNAL
    selection = ReferenceSelection.EXTERNAL

    def __post_init__(self):
        object.__setattr__(self, "reference_id", _text(self.reference_id, "reference_id"))
