"""Immutable sources and half-open changes to the underlying relationship."""

from dataclasses import dataclass
from datetime import date, datetime

from ....core.calendar.lifecycle.types import instant
from ....core.conventions.types import EffectivePeriod
from .._common import SpecificationReference
from ..identifiers import _text
from ..quotation import PriceUnit
from .basket import BasketUnderlying
from .benchmark import BenchmarkUnderlying, ExternalUnderlying
from .commodity import CommodityUnderlying
from .entitlement import EntitlementUnderlying
from .enums import UnderlyingType
from .futures import FuturesUnderlying
from .index import IndexUnderlying
from .spread import SpreadUnderlying
from .weather import WeatherUnderlying

UnderlyingSource = (
    CommodityUnderlying | FuturesUnderlying | BenchmarkUnderlying | ExternalUnderlying
    | IndexUnderlying | WeatherUnderlying | EntitlementUnderlying | BasketUnderlying
    | SpreadUnderlying | SpecificationReference
)


@dataclass(frozen=True, slots=True)
class UnderlyingSpecification:
    source: UnderlyingSource
    price_unit: PriceUnit | None = None
    fx_benchmark_id: str | None = None
    effective_period: EffectivePeriod = EffectivePeriod()
    published_at: datetime | None = None

    def __post_init__(self):
        if not isinstance(self.source, UnderlyingSource):
            raise TypeError("Expected a typed underlying source")
        if self.price_unit is not None and not isinstance(self.price_unit, PriceUnit):
            raise TypeError("Expected PriceUnit")
        if self.fx_benchmark_id is not None:
            object.__setattr__(self, "fx_benchmark_id", _text(self.fx_benchmark_id, "fx_benchmark_id"))
        if not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("Expected EffectivePeriod")
        if self.published_at is not None:
            object.__setattr__(self, "published_at", instant(self.published_at).value)

    @property
    def underlying_type(self):
        if isinstance(self.source, SpecificationReference):
            return UnderlyingType.SPECIFICATION
        return self.source.underlying_type

    @property
    def observation_index(self):
        return getattr(self.source, "observation_index", None)

    @property
    def components(self):
        return getattr(self.source, "components", ())

    @property
    def reference(self):
        if isinstance(self.source, SpecificationReference):
            return self.source
        return getattr(self.source, "specification", None)

    def dependencies(self):
        if self.reference:
            yield self.reference
        for child in self.components:
            yield from child.dependencies()

    def at(self, effective_date: date | None, *, as_of=None):
        if effective_date is None and self.effective_period != EffectivePeriod():
            raise LookupError("Dated underlying requires an effective date")
        if effective_date is not None and not self.effective_period.contains(effective_date):
            raise LookupError("Underlying outside effective period")
        if as_of is not None and self.published_at and self.published_at > instant(as_of).value:
            raise LookupError("Underlying not yet published")
        for child in self.components:
            child.at(effective_date, as_of=as_of)
        return self


@dataclass(frozen=True, slots=True)
class UnderlyingSchedule:
    entries: tuple[UnderlyingSpecification, ...]

    def __post_init__(self):
        entries = tuple(self.entries)
        if not entries or not all(isinstance(e, UnderlyingSpecification) for e in entries):
            raise ValueError("Expected dated underlying entries")
        entries = tuple(sorted(entries, key=lambda e: e.effective_period.start or date.min))
        for old, new in zip(entries, entries[1:]):
            end = old.effective_period.end
            if end is None or end > (new.effective_period.start or date.min):
                raise ValueError("Overlapping underlying periods")
        object.__setattr__(self, "entries", entries)

    @property
    def observation_index(self):
        return all(entry.observation_index for entry in self.entries)

    def dependencies(self):
        for entry in self.entries:
            yield from entry.dependencies()

    def at(self, effective_date: date | None, *, as_of=None):
        if effective_date is None:
            if len(self.entries) == 1:
                return self.entries[0].at(None, as_of=as_of)
            raise LookupError("Underlying schedule requires an effective date")
        for entry in self.entries:
            if entry.effective_period.contains(effective_date):
                return entry.at(effective_date, as_of=as_of)
        raise LookupError("No underlying effective on this date")
