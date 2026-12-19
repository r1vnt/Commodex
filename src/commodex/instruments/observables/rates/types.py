"""Immutable data models and vocabularies for interest-rate observables (Section 12)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ....core.conventions.day_count import DayCountConvention
from ....core.conventions.types import EffectivePeriod
from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus

__all__ = (
    "RateCategory",
    "CompoundingConvention",
    "RatePublicationBasis",
    "RateQuotingUnit",
    "RateDefinition",
    "RateObservation",
    "DiscountFactorObservation",
    "ForwardRateObservation",
    "RateBasisSpreadObservation",
)


class RateCategory(StrEnum):
    """Interest-rate observable categories supporting commodity finance and collateral (Section 12.1)."""

    OVERNIGHT = "overnight"
    TERM = "term"
    REFERENCE = "reference"
    FINANCING = "financing"
    LEASE = "lease"
    REPO = "repo"
    BORROWING = "borrowing"
    DEPOSIT = "deposit"
    COLLATERAL = "collateral"
    FORWARD = "forward"
    INFLATION = "inflation"
    BASIS = "basis"
    CUSTOM = "custom"


class CompoundingConvention(StrEnum):
    """Interest-rate compounding convention retained on every rate observation."""

    SIMPLE = "simple"
    DAILY_COMPOUNDED = "daily_compounded"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    SEMI_ANNUAL = "semi_annual"
    ANNUAL = "annual"
    CONTINUOUS = "continuous"
    DISCOUNT = "discount"
    CUSTOM = "custom"


class RatePublicationBasis(StrEnum):
    """Publication provenance and release basis of a rate observation."""

    OFFICIAL_FIXING = "official_fixing"
    CENTRAL_BANK = "central_bank"
    ADMINISTRATOR_PUBLISHED = "administrator_published"
    MARKET_QUOTED = "market_quoted"
    BILATERAL_AGREED = "bilateral_agreed"
    EXTERNALLY_SUPPLIED = "externally_supplied"
    CUSTOM = "custom"


class RateQuotingUnit(StrEnum):
    """Numeric scale in which the supplied rate figure is quoted."""

    DECIMAL = "decimal"
    PERCENT = "percent"
    BASIS_POINTS = "basis_points"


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


def _opt_date(value: date | None, name: str) -> date | None:
    if value is None:
        return None
    return _exact_date(value, name)


def _day_count_id(dc: DayCountConvention | str) -> str:
    if isinstance(dc, DayCountConvention):
        return str(dc.convention_id)
    return _text(dc, "day_count_convention")


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


_PCT_DIV = Decimal("100")
_BPS_DIV = Decimal("10000")


@dataclass(frozen=True, slots=True, kw_only=True)
class RateDefinition:
    """External user-registered interest-rate or lease-rate definition."""

    rate_id: str
    category: RateCategory | str
    currency: str
    tenor: str
    day_count_convention: DayCountConvention | str
    compounding: CompoundingConvention | str = CompoundingConvention.SIMPLE
    publication_basis: RatePublicationBasis | str = RatePublicationBasis.ADMINISTRATOR_PUBLISHED
    administrator: str | None = None
    provider_id: str | None = None
    publication_calendar: str | None = None
    commodity: str | None = None
    effective_period: EffectivePeriod | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "rate_id", _text(self.rate_id, "rate_id"))
        object.__setattr__(self, "category", RateCategory(str(self.category).strip().lower()))
        object.__setattr__(self, "currency", _text(self.currency, "currency").upper())
        object.__setattr__(self, "tenor", _text(self.tenor, "tenor"))
        object.__setattr__(self, "day_count_convention", _day_count_id(self.day_count_convention))
        object.__setattr__(self, "compounding", CompoundingConvention(str(self.compounding).strip().lower()))
        object.__setattr__(
            self,
            "publication_basis",
            RatePublicationBasis(str(self.publication_basis).strip().lower()),
        )
        object.__setattr__(self, "administrator", _opt_text(self.administrator, "administrator"))
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "publication_calendar", _opt_text(self.publication_calendar, "publication_calendar"))
        object.__setattr__(self, "commodity", _opt_text(self.commodity, "commodity"))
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
class RateObservation:
    """Single interest-rate, financing-rate, or commodity lease-rate observation (Section 12.1)."""

    rate_id: str
    reference_date: date
    value: Decimal
    currency: str
    tenor: str
    day_count_convention: DayCountConvention | str
    compounding: CompoundingConvention | str = CompoundingConvention.SIMPLE
    publication_basis: RatePublicationBasis | str = RatePublicationBasis.ADMINISTRATOR_PUBLISHED
    category: RateCategory | str = RateCategory.REFERENCE
    quoting_unit: RateQuotingUnit | str = RateQuotingUnit.DECIMAL
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    start_date: date | None = None
    maturity_date: date | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    provider_id: str | None = None
    administrator: str | None = None
    commodity: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "rate_id", _text(self.rate_id, "rate_id"))
        object.__setattr__(self, "reference_date", _exact_date(self.reference_date, "reference_date"))
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        object.__setattr__(self, "currency", _text(self.currency, "currency").upper())
        object.__setattr__(self, "tenor", _text(self.tenor, "tenor"))
        object.__setattr__(self, "day_count_convention", _day_count_id(self.day_count_convention))
        object.__setattr__(self, "compounding", CompoundingConvention(str(self.compounding).strip().lower()))
        object.__setattr__(
            self,
            "publication_basis",
            RatePublicationBasis(str(self.publication_basis).strip().lower()),
        )
        object.__setattr__(self, "category", RateCategory(str(self.category).strip().lower()))
        object.__setattr__(self, "quoting_unit", RateQuotingUnit(str(self.quoting_unit).strip().lower()))
        object.__setattr__(self, "origin", ObservationOrigin(str(self.origin).strip().lower()))
        object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        sd = _opt_date(self.start_date, "start_date")
        md = _opt_date(self.maturity_date, "maturity_date")
        if sd is not None and md is not None and md < sd:
            raise ValueError(f"maturity_date ({md}) cannot precede start_date ({sd})")
        object.__setattr__(self, "start_date", sd)
        object.__setattr__(self, "maturity_date", md)
        object.__setattr__(self, "observed_at", _opt_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "administrator", _opt_text(self.administrator, "administrator"))
        object.__setattr__(self, "commodity", _opt_text(self.commodity, "commodity"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def as_decimal_rate(self) -> Decimal:
        """Return exact annualised rate expressed as a decimal (e.g. 5% -> ``Decimal('0.05')``)."""
        if self.quoting_unit is RateQuotingUnit.DECIMAL:
            return self.value
        if self.quoting_unit is RateQuotingUnit.PERCENT:
            return self.value / _PCT_DIV
        return self.value / _BPS_DIV


@dataclass(frozen=True, slots=True, kw_only=True)
class DiscountFactorObservation:
    """Externally supplied discount factor pricing input (does not bootstrap curves)."""

    discount_factor_id: str
    valuation_date: date
    maturity_date: date
    value: Decimal
    currency: str
    day_count_convention: DayCountConvention | str = "ACT/365F"
    publication_basis: RatePublicationBasis | str = RatePublicationBasis.EXTERNALLY_SUPPLIED
    curve_reference: str | None = None
    provider_id: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    published_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "discount_factor_id", _text(self.discount_factor_id, "discount_factor_id"))
        vd = _exact_date(self.valuation_date, "valuation_date")
        md = _exact_date(self.maturity_date, "maturity_date")
        if md < vd:
            raise ValueError(f"maturity_date ({md}) cannot precede valuation_date ({vd})")
        object.__setattr__(self, "valuation_date", vd)
        object.__setattr__(self, "maturity_date", md)
        val = _exact_decimal(self.value, "value")
        object.__setattr__(self, "value", val)
        object.__setattr__(self, "currency", _text(self.currency, "currency").upper())
        object.__setattr__(self, "day_count_convention", _day_count_id(self.day_count_convention))
        object.__setattr__(
            self,
            "publication_basis",
            RatePublicationBasis(str(self.publication_basis).strip().lower()),
        )
        object.__setattr__(self, "curve_reference", _opt_text(self.curve_reference, "curve_reference"))
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "origin", ObservationOrigin(str(self.origin).strip().lower()))
        object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardRateObservation:
    """Externally supplied projected forward interest rate over ``[accrual_start, accrual_end]``."""

    forward_rate_id: str
    valuation_date: date
    accrual_start: date
    accrual_end: date
    value: Decimal
    currency: str
    tenor: str
    day_count_convention: DayCountConvention | str
    compounding: CompoundingConvention | str = CompoundingConvention.SIMPLE
    publication_basis: RatePublicationBasis | str = RatePublicationBasis.EXTERNALLY_SUPPLIED
    quoting_unit: RateQuotingUnit | str = RateQuotingUnit.DECIMAL
    curve_reference: str | None = None
    provider_id: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    published_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "forward_rate_id", _text(self.forward_rate_id, "forward_rate_id"))
        vd = _exact_date(self.valuation_date, "valuation_date")
        start = _exact_date(self.accrual_start, "accrual_start")
        end = _exact_date(self.accrual_end, "accrual_end")
        if end < start:
            raise ValueError(f"accrual_end ({end}) cannot precede accrual_start ({start})")
        object.__setattr__(self, "valuation_date", vd)
        object.__setattr__(self, "accrual_start", start)
        object.__setattr__(self, "accrual_end", end)
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        object.__setattr__(self, "currency", _text(self.currency, "currency").upper())
        object.__setattr__(self, "tenor", _text(self.tenor, "tenor"))
        object.__setattr__(self, "day_count_convention", _day_count_id(self.day_count_convention))
        object.__setattr__(self, "compounding", CompoundingConvention(str(self.compounding).strip().lower()))
        object.__setattr__(
            self,
            "publication_basis",
            RatePublicationBasis(str(self.publication_basis).strip().lower()),
        )
        object.__setattr__(self, "quoting_unit", RateQuotingUnit(str(self.quoting_unit).strip().lower()))
        object.__setattr__(self, "curve_reference", _opt_text(self.curve_reference, "curve_reference"))
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "origin", ObservationOrigin(str(self.origin).strip().lower()))
        object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def as_decimal_rate(self) -> Decimal:
        if self.quoting_unit is RateQuotingUnit.DECIMAL:
            return self.value
        if self.quoting_unit is RateQuotingUnit.PERCENT:
            return self.value / _PCT_DIV
        return self.value / _BPS_DIV


@dataclass(frozen=True, slots=True, kw_only=True)
class RateBasisSpreadObservation:
    """Observed or derived spread between two interest rates (e.g. funding margin or tenor basis)."""

    spread_id: str
    reference_date: date
    spread_decimal: Decimal
    currency: str
    long_rate_id: str
    short_rate_id: str
    tenor: str
    day_count_convention: DayCountConvention | str
    compounding: CompoundingConvention | str = CompoundingConvention.SIMPLE
    publication_basis: RatePublicationBasis | str = RatePublicationBasis.MARKET_QUOTED
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    published_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "spread_id", _text(self.spread_id, "spread_id"))
        object.__setattr__(self, "reference_date", _exact_date(self.reference_date, "reference_date"))
        object.__setattr__(self, "spread_decimal", _exact_decimal(self.spread_decimal, "spread_decimal"))
        object.__setattr__(self, "currency", _text(self.currency, "currency").upper())
        object.__setattr__(self, "long_rate_id", _text(self.long_rate_id, "long_rate_id"))
        object.__setattr__(self, "short_rate_id", _text(self.short_rate_id, "short_rate_id"))
        object.__setattr__(self, "tenor", _text(self.tenor, "tenor"))
        object.__setattr__(self, "day_count_convention", _day_count_id(self.day_count_convention))
        object.__setattr__(self, "compounding", CompoundingConvention(str(self.compounding).strip().lower()))
        object.__setattr__(
            self,
            "publication_basis",
            RatePublicationBasis(str(self.publication_basis).strip().lower()),
        )
        object.__setattr__(self, "origin", ObservationOrigin(str(self.origin).strip().lower()))
        object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def spread_bps(self) -> Decimal:
        return self.spread_decimal * _BPS_DIV
