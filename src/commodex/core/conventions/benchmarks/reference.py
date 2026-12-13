"""Benchmark reference handles and data-provider series bindings."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ..types import ConventionId, ConventionReference, ConventionVersion
from .identifiers import BenchmarkId, MethodologyId, ProviderId

__all__ = [
    "BenchmarkReference",
    "BenchmarkSeriesBinding",
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_date(value: object, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact date")
    return value


@dataclass(frozen=True, slots=True)
class BenchmarkReference:
    """Explicit contractual reference to an arbitrary user-defined benchmark."""

    benchmark_id: BenchmarkId | str
    provider_id: ProviderId | str | None = None
    methodology_id: MethodologyId | str | None = None
    version: ConventionVersion | str | None = None
    as_of_date: date | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "benchmark_id", BenchmarkId.coerce(self.benchmark_id))
        if self.provider_id is not None:
            object.__setattr__(self, "provider_id", ProviderId.coerce(self.provider_id))
        if self.methodology_id is not None:
            object.__setattr__(self, "methodology_id", MethodologyId.coerce(self.methodology_id))
        if self.version is not None:
            object.__setattr__(self, "version", ConventionVersion(self.version))
        if self.as_of_date is not None:
            _exact_date(self.as_of_date, "as_of_date")

    def to_convention_reference(self) -> ConventionReference:
        return ConventionReference(ConventionId(str(self.benchmark_id)), self.version)


@dataclass(frozen=True, slots=True)
class BenchmarkSeriesBinding:
    """Data-provider socket binding a contractual benchmark to an external series key."""

    benchmark_id: BenchmarkId | str
    provider_id: ProviderId | str
    series_key: str
    price_field: str = "mid"
    quotation_unit: str | None = None
    quotation_currency: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "benchmark_id", BenchmarkId.coerce(self.benchmark_id))
        object.__setattr__(self, "provider_id", ProviderId.coerce(self.provider_id))
        object.__setattr__(self, "series_key", _text(self.series_key, "series_key"))
        object.__setattr__(self, "price_field", _text(self.price_field, "price_field"))
        object.__setattr__(
            self, "quotation_unit", _opt_text(self.quotation_unit, "quotation_unit")
        )
        ccy = _opt_text(self.quotation_currency, "quotation_currency")
        object.__setattr__(self, "quotation_currency", ccy.upper() if ccy is not None else None)
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")
