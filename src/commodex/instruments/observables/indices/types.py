"""Immutable data structures and vocabularies for commodity and macro index observables (Section 10)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ....core.conventions.types import EffectivePeriod
from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus

__all__ = (
    "IndexCategory",
    "IndexReturnType",
    "IndexCurrencyTreatment",
    "IndexOriginKind",
    "IndexWeightingMethod",
    "IndexRevisionInfo",
    "IndexMethodology",
    "IndexConstituent",
    "IndexConstituentSchedule",
    "IndexDefinition",
    "IndexObservation",
    "IndexReturnObservation",
    "RebasedIndexObservation",
)


class IndexCategory(StrEnum):
    """Supported commodity and reference index observable categories (Section 10.1)."""

    PRICE = "price"
    COMMODITY = "commodity"
    EXCESS_RETURN = "excess_return"
    TOTAL_RETURN = "total_return"
    SECTOR = "sector"
    FREIGHT = "freight"
    WEATHER = "weather"
    INFLATION = "inflation"
    ECONOMIC = "economic"
    PRODUCTION = "production"
    VOLATILITY = "volatility"
    CUSTOM = "custom"


class IndexReturnType(StrEnum):
    """Return calculation convention represented by an index series."""

    SPOT_PRICE = "spot_price"
    EXCESS_RETURN = "excess_return"
    TOTAL_RETURN = "total_return"
    LEVEL = "level"
    VOLATILITY = "volatility"
    RATE_OR_RATIO = "rate_or_ratio"
    CUSTOM = "custom"


class IndexCurrencyTreatment(StrEnum):
    """Currency denomination and FX-hedging treatment of an index level (Section 10.2)."""

    UNHEDGED = "unhedged"
    CURRENCY_HEDGED = "currency_hedged"
    LOCAL_CURRENCY = "local_currency"
    BASE_CURRENCY_CONVERTED = "base_currency_converted"
    QUANTO = "quanto"
    BASKET_WEIGHTED = "basket_weighted"
    DIMENSIONLESS = "dimensionless"
    CUSTOM = "custom"


class IndexOriginKind(StrEnum):
    """Strict provenance boundary separating provider-observed levels from internally calculated series (Section 10.2)."""

    PROVIDER_OBSERVED = "provider_observed"
    INTERNALLY_CALCULATED = "internally_calculated"
    REBASED_DERIVED = "rebased_derived"


class IndexWeightingMethod(StrEnum):
    """Declared weighting scheme of an index methodology."""

    PRODUCTION_WEIGHTED = "production_weighted"
    LIQUIDITY_WEIGHTED = "liquidity_weighted"
    EQUAL_WEIGHTED = "equal_weighted"
    FIXED_WEIGHT = "fixed_weight"
    VALUE_WEIGHTED = "value_weighted"
    ROUTE_WEIGHTED = "route_weighted"
    PRICE_WEIGHTED = "price_weighted"
    CUSTOM = "custom"


def _exact_decimal(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not float)")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    return dec


def _opt_text(value: str | None, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _opt_utc(value: datetime | UTCTimestamp | None, name: str) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, UTCTimestamp):
        return value.value
    if isinstance(value, datetime):
        return UTCTimestamp(value).value
    raise TypeError(f"{name} must be a timezone-aware datetime, UTCTimestamp, or None")


def _exact_date(value: date, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact civil date")
    return value


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


@dataclass(frozen=True, slots=True, kw_only=True)
class IndexRevisionInfo:
    """Revision and restatement provenance for an index observation (Section 10.2)."""

    revision_number: int = 0
    is_revised: bool = False
    is_preliminary: bool = False
    revised_at: datetime | None = None
    prior_level: Decimal | None = None
    reason: str = ""

    def __post_init__(self) -> None:
        if isinstance(self.revision_number, bool) or not isinstance(self.revision_number, int):
            raise TypeError("revision_number must be an int")
        if self.revision_number < 0:
            raise ValueError("revision_number must be non-negative")
        if type(self.is_revised) is not bool or type(self.is_preliminary) is not bool:
            raise TypeError("is_revised and is_preliminary must be bool")
        object.__setattr__(self, "revised_at", _opt_utc(self.revised_at, "revised_at"))
        if self.prior_level is not None:
            object.__setattr__(self, "prior_level", _exact_decimal(self.prior_level, "prior_level"))
        if not isinstance(self.reason, str):
            raise TypeError("reason must be a string")


@dataclass(frozen=True, slots=True, kw_only=True)
class IndexMethodology:
    """Versioned index methodology specification (roll schedule, weighting, base definition)."""

    methodology_id: str
    version: str
    administrator: str | None = None
    return_type: IndexReturnType | str = IndexReturnType.LEVEL
    weighting_method: IndexWeightingMethod | str = IndexWeightingMethod.CUSTOM
    base_period: str | None = None
    base_value: Decimal | None = None
    rebalance_frequency: str | None = None
    roll_schedule_reference: str | None = None
    collateral_rate_reference: str | None = None
    effective_period: EffectivePeriod | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "methodology_id", _text(self.methodology_id, "methodology_id"))
        object.__setattr__(self, "version", _text(self.version, "version"))
        object.__setattr__(self, "administrator", _opt_text(self.administrator, "administrator"))
        object.__setattr__(self, "return_type", IndexReturnType(str(self.return_type).strip().lower()))
        object.__setattr__(
            self,
            "weighting_method",
            IndexWeightingMethod(str(self.weighting_method).strip().lower()),
        )
        object.__setattr__(self, "base_period", _opt_text(self.base_period, "base_period"))
        if self.base_value is not None:
            bv = _exact_decimal(self.base_value, "base_value")
            if bv <= 0:
                raise ValueError("base_value must be positive")
            object.__setattr__(self, "base_value", bv)
        object.__setattr__(self, "rebalance_frequency", _opt_text(self.rebalance_frequency, "rebalance_frequency"))
        object.__setattr__(
            self, "roll_schedule_reference", _opt_text(self.roll_schedule_reference, "roll_schedule_reference")
        )
        object.__setattr__(
            self,
            "collateral_rate_reference",
            _opt_text(self.collateral_rate_reference, "collateral_rate_reference"),
        )
        if self.effective_period is not None and not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod or None")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")


@dataclass(frozen=True, slots=True, kw_only=True)
class IndexConstituent:
    """Single constituent member of an index basket (informational for provider-observed indices)."""

    constituent_id: str
    observable_id: str
    weight: Decimal
    commodity: str | None = None
    sector: str | None = None
    unit: str | None = None
    currency: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "constituent_id", _text(self.constituent_id, "constituent_id"))
        object.__setattr__(self, "observable_id", _text(self.observable_id, "observable_id"))
        object.__setattr__(self, "weight", _exact_decimal(self.weight, "weight"))
        object.__setattr__(self, "commodity", _opt_text(self.commodity, "commodity"))
        object.__setattr__(self, "sector", _opt_text(self.sector, "sector"))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class IndexConstituentSchedule:
    """Versioned constituent weight snapshot effective over a period."""

    index_id: str
    effective_period: EffectivePeriod
    constituents: tuple[IndexConstituent, ...]
    methodology_version: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "index_id", _text(self.index_id, "index_id"))
        if not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        items = tuple(self.constituents)
        if not items:
            raise ValueError("constituents cannot be empty")
        if any(not isinstance(c, IndexConstituent) for c in items):
            raise TypeError("constituents must contain IndexConstituent instances")
        ids = [c.constituent_id for c in items]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate constituent_id values in IndexConstituentSchedule")
        object.__setattr__(self, "constituents", items)
        object.__setattr__(self, "methodology_version", _opt_text(self.methodology_version, "methodology_version"))

    @property
    def total_weight(self) -> Decimal:
        return sum((c.weight for c in self.constituents), Decimal("0"))


@dataclass(frozen=True, slots=True, kw_only=True)
class IndexDefinition:
    """External user-registered commodity or macro index specification."""

    index_id: str
    category: IndexCategory | str
    administrator: str
    provider_id: str
    methodology_version: str
    return_type: IndexReturnType | str = IndexReturnType.LEVEL
    base_period: str | None = None
    base_value: Decimal | None = None
    currency: str | None = None
    currency_treatment: IndexCurrencyTreatment | str = IndexCurrencyTreatment.UNHEDGED
    origin_kind: IndexOriginKind | str = IndexOriginKind.PROVIDER_OBSERVED
    sector: str | None = None
    region: str | None = None
    publication_calendar: str | None = None
    methodology: IndexMethodology | None = None
    effective_period: EffectivePeriod | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "index_id", _text(self.index_id, "index_id"))
        object.__setattr__(self, "category", IndexCategory(str(self.category).strip().lower()))
        object.__setattr__(self, "administrator", _text(self.administrator, "administrator"))
        object.__setattr__(self, "provider_id", _text(self.provider_id, "provider_id"))
        object.__setattr__(self, "methodology_version", _text(self.methodology_version, "methodology_version"))
        object.__setattr__(self, "return_type", IndexReturnType(str(self.return_type).strip().lower()))
        object.__setattr__(self, "base_period", _opt_text(self.base_period, "base_period"))
        if self.base_value is not None:
            bv = _exact_decimal(self.base_value, "base_value")
            if bv <= 0:
                raise ValueError("base_value must be positive")
            object.__setattr__(self, "base_value", bv)
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(
            self,
            "currency_treatment",
            IndexCurrencyTreatment(str(self.currency_treatment).strip().lower()),
        )
        object.__setattr__(self, "origin_kind", IndexOriginKind(str(self.origin_kind).strip().lower()))
        object.__setattr__(self, "sector", _opt_text(self.sector, "sector"))
        object.__setattr__(self, "region", _opt_text(self.region, "region"))
        object.__setattr__(self, "publication_calendar", _opt_text(self.publication_calendar, "publication_calendar"))
        if self.methodology is not None and not isinstance(self.methodology, IndexMethodology):
            raise TypeError("methodology must be an IndexMethodology or None")
        if self.effective_period is not None and not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod or None")
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    def is_effective_on(self, as_of_date: date) -> bool:
        _exact_date(as_of_date, "as_of_date")
        if self.effective_period is None:
            return True
        if self.effective_period.start is not None and as_of_date < self.effective_period.start:
            return False
        if self.effective_period.end is not None and as_of_date > self.effective_period.end:
            return False
        return True


@dataclass(frozen=True, slots=True, kw_only=True)
class IndexObservation:
    """Single observed or internally calculated index level preserving all Section 10.2 attributes."""

    index_id: str
    methodology_version: str
    reference_date: date
    level: Decimal
    category: IndexCategory | str = IndexCategory.PRICE
    return_type: IndexReturnType | str = IndexReturnType.LEVEL
    base_period: str | None = None
    base_value: Decimal | None = None
    published_at: datetime | None = None
    currency: str | None = None
    currency_treatment: IndexCurrencyTreatment | str = IndexCurrencyTreatment.UNHEDGED
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    origin_kind: IndexOriginKind | str = IndexOriginKind.PROVIDER_OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    revision_info: IndexRevisionInfo = field(default_factory=IndexRevisionInfo)
    provider_id: str | None = None
    administrator: str | None = None
    sector: str | None = None
    region: str | None = None
    unit: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "index_id", _text(self.index_id, "index_id"))
        object.__setattr__(self, "methodology_version", _text(self.methodology_version, "methodology_version"))
        object.__setattr__(self, "reference_date", _exact_date(self.reference_date, "reference_date"))
        object.__setattr__(self, "level", _exact_decimal(self.level, "level"))
        object.__setattr__(self, "category", IndexCategory(str(self.category).strip().lower()))
        object.__setattr__(self, "return_type", IndexReturnType(str(self.return_type).strip().lower()))
        object.__setattr__(self, "base_period", _opt_text(self.base_period, "base_period"))
        if self.base_value is not None:
            bv = _exact_decimal(self.base_value, "base_value")
            if bv <= 0:
                raise ValueError("base_value must be positive")
            object.__setattr__(self, "base_value", bv)
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(
            self,
            "currency_treatment",
            IndexCurrencyTreatment(str(self.currency_treatment).strip().lower()),
        )
        object.__setattr__(self, "origin", ObservationOrigin(str(self.origin).strip().lower()))
        object.__setattr__(self, "origin_kind", IndexOriginKind(str(self.origin_kind).strip().lower()))
        object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        if not isinstance(self.revision_info, IndexRevisionInfo):
            raise TypeError("revision_info must be an IndexRevisionInfo instance")
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "administrator", _opt_text(self.administrator, "administrator"))
        object.__setattr__(self, "sector", _opt_text(self.sector, "sector"))
        object.__setattr__(self, "region", _opt_text(self.region, "region"))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def is_provider_observed(self) -> bool:
        return self.origin_kind is IndexOriginKind.PROVIDER_OBSERVED

    @property
    def is_internally_calculated(self) -> bool:
        return self.origin_kind is IndexOriginKind.INTERNALLY_CALCULATED


@dataclass(frozen=True, slots=True, kw_only=True)
class IndexReturnObservation:
    """Deterministic period return derived from two compatible :class:`IndexObservation` levels."""

    index_id: str
    methodology_version: str
    start_date: date
    end_date: date
    start_level: Decimal
    end_level: Decimal
    simple_return: Decimal
    ratio: Decimal
    return_type: IndexReturnType
    currency: str | None = None
    currency_treatment: IndexCurrencyTreatment = IndexCurrencyTreatment.UNHEDGED
    origin_kind: IndexOriginKind = IndexOriginKind.INTERNALLY_CALCULATED


@dataclass(frozen=True, slots=True, kw_only=True)
class RebasedIndexObservation:
    """Audited result of rebasing an :class:`IndexObservation` to a new base period/value."""

    original_observation: IndexObservation
    rebased_observation: IndexObservation
    anchor_date: date
    anchor_level: Decimal
    target_base_period: str
    target_base_value: Decimal
    scale_factor: Decimal
