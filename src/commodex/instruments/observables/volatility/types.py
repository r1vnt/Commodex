"""Immutable data structures for volatility, variance, covariance, and correlation observables (Section 14)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .enums import (
    ATMConvention,
    AnnualisationBasis,
    CorrelationMeasureType,
    DeltaType,
    OptionWing,
    ReturnBasis,
    VolatilityModelConvention,
    VolatilityQuoteCoordinate,
    VolatilityQuoteScale,
    VolatilityType,
)

__all__ = (
    "VolatilityQuotationConvention",
    "VolatilityObservation",
    "RiskReversalObservation",
    "ButterflyObservation",
    "VolatilityTermStructurePoint",
    "VolatilityTermStructureObservation",
    "VarianceObservation",
    "CorrelationObservation",
    "CovarianceObservation",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")
_PCT = Decimal("100")


def _exact_decimal(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not float)")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    return dec


def _non_negative_decimal(value: Decimal | int | str, name: str) -> Decimal:
    dec = _exact_decimal(value, name)
    if dec < _ZERO:
        raise ValueError(f"{name} cannot be negative (got {dec})")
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


def _coerce_expiry(value: date | str | None) -> date | str | None:
    if value is None:
        return None
    if type(value) is date:
        return value
    if isinstance(value, str):
        return _text(value, "expiry")
    raise TypeError("expiry must be a civil date, tenor string, or None")


@dataclass(frozen=True, slots=True, kw_only=True)
class VolatilityQuotationConvention:
    """Explicit dimensional quotation convention for volatility observations (Section 14.1)."""

    model_convention: VolatilityModelConvention | str
    quote_scale: VolatilityQuoteScale | str
    annualisation_basis: AnnualisationBasis | str = AnnualisationBasis.TRADING_252
    currency: str | None = None
    price_unit: str | None = None
    shift: Decimal | None = None
    atm_convention: ATMConvention | str | None = None
    delta_type: DeltaType | str | None = None

    def __post_init__(self) -> None:
        mc = VolatilityModelConvention(str(self.model_convention).strip().lower())
        qs = VolatilityQuoteScale(str(self.quote_scale).strip().lower())
        ab = AnnualisationBasis(str(self.annualisation_basis).strip())
        object.__setattr__(self, "model_convention", mc)
        object.__setattr__(self, "quote_scale", qs)
        object.__setattr__(self, "annualisation_basis", ab)
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "price_unit", _opt_text(self.price_unit, "price_unit"))
        if self.shift is not None:
            object.__setattr__(self, "shift", _exact_decimal(self.shift, "shift"))
        if mc is VolatilityModelConvention.SHIFTED_LOGNORMAL and self.shift is None:
            raise ValueError("SHIFTED_LOGNORMAL convention requires an explicit shift displacement")
        if mc is not VolatilityModelConvention.SHIFTED_LOGNORMAL and self.shift is not None:
            raise ValueError(f"shift is only valid for SHIFTED_LOGNORMAL convention (got {mc.value!r})")
        if self.atm_convention is not None:
            object.__setattr__(self, "atm_convention", ATMConvention(str(self.atm_convention).strip().lower()))
        if self.delta_type is not None:
            object.__setattr__(self, "delta_type", DeltaType(str(self.delta_type).strip().lower()))


@dataclass(frozen=True, slots=True, kw_only=True)
class VolatilityObservation:
    """Single externally supplied volatility observation preserving all 10 Section 14.1 dimensions."""

    volatility_id: str
    underlying_reference: str
    reference_date: date
    value: Decimal
    volatility_type: VolatilityType | str = VolatilityType.IMPLIED
    model_convention: VolatilityModelConvention | str = VolatilityModelConvention.LOGNORMAL
    quote_coordinate: VolatilityQuoteCoordinate | str = VolatilityQuoteCoordinate.ATM
    quote_scale: VolatilityQuoteScale | str = VolatilityQuoteScale.DECIMAL
    annualisation_basis: AnnualisationBasis | str = AnnualisationBasis.TRADING_252
    expiry: date | str | None = None
    underlying_maturity: date | str | None = None
    currency: str | None = None
    price_unit: str | None = None
    shift: Decimal | None = None
    coordinate_value: Decimal | None = None
    option_wing: OptionWing | str | None = None
    atm_convention: ATMConvention | str | None = None
    delta_type: DeltaType | str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    observed_at: datetime | None = None
    published_at: datetime | None = None
    provider_id: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "volatility_id", _text(self.volatility_id, "volatility_id"))
        object.__setattr__(self, "underlying_reference", _text(self.underlying_reference, "underlying_reference"))
        object.__setattr__(self, "reference_date", _exact_date(self.reference_date, "reference_date"))
        object.__setattr__(self, "value", _non_negative_decimal(self.value, "value"))
        vt = VolatilityType(str(self.volatility_type).strip().lower())
        mc = VolatilityModelConvention(str(self.model_convention).strip().lower())
        qc = VolatilityQuoteCoordinate(str(self.quote_coordinate).strip().lower())
        qs = VolatilityQuoteScale(str(self.quote_scale).strip().lower())
        ab = AnnualisationBasis(str(self.annualisation_basis).strip())
        object.__setattr__(self, "volatility_type", vt)
        object.__setattr__(self, "model_convention", mc)
        object.__setattr__(self, "quote_coordinate", qc)
        object.__setattr__(self, "quote_scale", qs)
        object.__setattr__(self, "annualisation_basis", ab)
        object.__setattr__(self, "expiry", _coerce_expiry(self.expiry))
        object.__setattr__(self, "underlying_maturity", _coerce_expiry(self.underlying_maturity))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "price_unit", _opt_text(self.price_unit, "price_unit"))
        if self.shift is not None:
            object.__setattr__(self, "shift", _exact_decimal(self.shift, "shift"))
        if mc is VolatilityModelConvention.SHIFTED_LOGNORMAL and self.shift is None:
            raise ValueError("SHIFTED_LOGNORMAL volatility observation requires an explicit shift displacement")
        if mc is not VolatilityModelConvention.SHIFTED_LOGNORMAL and self.shift is not None:
            raise ValueError(f"shift is only applicable to SHIFTED_LOGNORMAL (got {mc.value!r})")
        if self.coordinate_value is not None:
            object.__setattr__(self, "coordinate_value", _exact_decimal(self.coordinate_value, "coordinate_value"))
        if self.option_wing is not None:
            object.__setattr__(self, "option_wing", OptionWing(str(self.option_wing).strip().lower()))
        if self.atm_convention is not None:
            object.__setattr__(self, "atm_convention", ATMConvention(str(self.atm_convention).strip().lower()))
        if self.delta_type is not None:
            object.__setattr__(self, "delta_type", DeltaType(str(self.delta_type).strip().lower()))
        object.__setattr__(self, "origin", ObservationOrigin(str(self.origin).strip().lower()))
        object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        object.__setattr__(self, "observed_at", _opt_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def as_decimal_relative_volatility(self) -> Decimal:
        """Convert DECIMAL/PERCENT lognormal or shifted-lognormal quote to decimal scale.

        Explicitly refuses NORMAL / PRICE_UNIT_VOLATILITY observations because normal volatility
        is expressed in price units per sqrt(time) rather than relative dimensionless units.
        """
        if self.model_convention is VolatilityModelConvention.NORMAL:
            raise ValueError(
                "Cannot express a NORMAL (price-unit) volatility as a dimensionless relative decimal; "
                "normal and lognormal conventions are dimensionally distinct"
            )
        if self.quote_scale is VolatilityQuoteScale.DECIMAL:
            return self.value
        if self.quote_scale is VolatilityQuoteScale.PERCENT:
            return self.value / _PCT
        raise ValueError(f"Unsupported quote_scale {self.quote_scale.value!r} for relative decimal volatility")


@dataclass(frozen=True, slots=True, kw_only=True)
class RiskReversalObservation:
    """Signed risk-reversal skew quote (``sigma_call - sigma_put``) at a quoted delta."""

    volatility_id: str
    underlying_reference: str
    reference_date: date
    value: Decimal
    delta: Decimal
    expiry: date | str
    model_convention: VolatilityModelConvention | str = VolatilityModelConvention.LOGNORMAL
    quote_scale: VolatilityQuoteScale | str = VolatilityQuoteScale.DECIMAL
    annualisation_basis: AnnualisationBasis | str = AnnualisationBasis.TRADING_252
    delta_type: DeltaType | str = DeltaType.FUTURES_DELTA
    underlying_maturity: date | str | None = None
    currency: str | None = None
    shift: Decimal | None = None
    provider_id: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "volatility_id", _text(self.volatility_id, "volatility_id"))
        object.__setattr__(self, "underlying_reference", _text(self.underlying_reference, "underlying_reference"))
        object.__setattr__(self, "reference_date", _exact_date(self.reference_date, "reference_date"))
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        d_val = _exact_decimal(self.delta, "delta")
        if d_val <= _ZERO or d_val >= _ONE:
            raise ValueError("delta must lie strictly within (0, 1) (e.g. Decimal('0.25') for 25-delta)")
        object.__setattr__(self, "delta", d_val)
        object.__setattr__(self, "expiry", _coerce_expiry(self.expiry))
        mc = VolatilityModelConvention(str(self.model_convention).strip().lower())
        object.__setattr__(self, "model_convention", mc)
        object.__setattr__(self, "quote_scale", VolatilityQuoteScale(str(self.quote_scale).strip().lower()))
        object.__setattr__(self, "annualisation_basis", AnnualisationBasis(str(self.annualisation_basis).strip()))
        object.__setattr__(self, "delta_type", DeltaType(str(self.delta_type).strip().lower()))
        object.__setattr__(self, "underlying_maturity", _coerce_expiry(self.underlying_maturity))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        if self.shift is not None:
            object.__setattr__(self, "shift", _exact_decimal(self.shift, "shift"))
        if mc is VolatilityModelConvention.SHIFTED_LOGNORMAL and self.shift is None:
            raise ValueError("SHIFTED_LOGNORMAL risk reversal requires an explicit shift")
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "origin", ObservationOrigin(str(self.origin).strip().lower()))
        object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class ButterflyObservation:
    """Signed butterfly convexity quote (``0.5 * (sigma_call + sigma_put) - sigma_atm``)."""

    volatility_id: str
    underlying_reference: str
    reference_date: date
    value: Decimal
    delta: Decimal
    expiry: date | str
    butterfly_style: str = "smile_butterfly"
    model_convention: VolatilityModelConvention | str = VolatilityModelConvention.LOGNORMAL
    quote_scale: VolatilityQuoteScale | str = VolatilityQuoteScale.DECIMAL
    annualisation_basis: AnnualisationBasis | str = AnnualisationBasis.TRADING_252
    delta_type: DeltaType | str = DeltaType.FUTURES_DELTA
    underlying_maturity: date | str | None = None
    currency: str | None = None
    shift: Decimal | None = None
    provider_id: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "volatility_id", _text(self.volatility_id, "volatility_id"))
        object.__setattr__(self, "underlying_reference", _text(self.underlying_reference, "underlying_reference"))
        object.__setattr__(self, "reference_date", _exact_date(self.reference_date, "reference_date"))
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        d_val = _exact_decimal(self.delta, "delta")
        if d_val <= _ZERO or d_val >= _ONE:
            raise ValueError("delta must lie strictly within (0, 1)")
        object.__setattr__(self, "delta", d_val)
        object.__setattr__(self, "expiry", _coerce_expiry(self.expiry))
        object.__setattr__(self, "butterfly_style", _text(self.butterfly_style, "butterfly_style").lower())
        mc = VolatilityModelConvention(str(self.model_convention).strip().lower())
        object.__setattr__(self, "model_convention", mc)
        object.__setattr__(self, "quote_scale", VolatilityQuoteScale(str(self.quote_scale).strip().lower()))
        object.__setattr__(self, "annualisation_basis", AnnualisationBasis(str(self.annualisation_basis).strip()))
        object.__setattr__(self, "delta_type", DeltaType(str(self.delta_type).strip().lower()))
        object.__setattr__(self, "underlying_maturity", _coerce_expiry(self.underlying_maturity))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        if self.shift is not None:
            object.__setattr__(self, "shift", _exact_decimal(self.shift, "shift"))
        if mc is VolatilityModelConvention.SHIFTED_LOGNORMAL and self.shift is None:
            raise ValueError("SHIFTED_LOGNORMAL butterfly requires an explicit shift")
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "origin", ObservationOrigin(str(self.origin).strip().lower()))
        object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class VolatilityTermStructurePoint:
    """Single externally supplied expiry point in a volatility term structure."""

    expiry: date | str
    value: Decimal
    underlying_maturity: date | str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "expiry", _coerce_expiry(self.expiry))
        if self.expiry is None:
            raise ValueError("VolatilityTermStructurePoint requires expiry")
        object.__setattr__(self, "value", _non_negative_decimal(self.value, "value"))
        object.__setattr__(self, "underlying_maturity", _coerce_expiry(self.underlying_maturity))


@dataclass(frozen=True, slots=True, kw_only=True)
class VolatilityTermStructureObservation:
    """Ordered collection of externally supplied volatility term points (no surface calibration or interpolation)."""

    term_structure_id: str
    underlying_reference: str
    reference_date: date
    points: tuple[VolatilityTermStructurePoint, ...]
    volatility_type: VolatilityType | str = VolatilityType.IMPLIED
    model_convention: VolatilityModelConvention | str = VolatilityModelConvention.LOGNORMAL
    quote_coordinate: VolatilityQuoteCoordinate | str = VolatilityQuoteCoordinate.ATM
    quote_scale: VolatilityQuoteScale | str = VolatilityQuoteScale.DECIMAL
    annualisation_basis: AnnualisationBasis | str = AnnualisationBasis.TRADING_252
    currency: str | None = None
    price_unit: str | None = None
    shift: Decimal | None = None
    provider_id: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "term_structure_id", _text(self.term_structure_id, "term_structure_id"))
        object.__setattr__(self, "underlying_reference", _text(self.underlying_reference, "underlying_reference"))
        object.__setattr__(self, "reference_date", _exact_date(self.reference_date, "reference_date"))
        pts = tuple(self.points)
        if not pts:
            raise ValueError("points cannot be empty")
        if any(not isinstance(p, VolatilityTermStructurePoint) for p in pts):
            raise TypeError("points must contain VolatilityTermStructurePoint instances")
        object.__setattr__(self, "points", pts)
        object.__setattr__(self, "volatility_type", VolatilityType(str(self.volatility_type).strip().lower()))
        mc = VolatilityModelConvention(str(self.model_convention).strip().lower())
        object.__setattr__(self, "model_convention", mc)
        object.__setattr__(self, "quote_coordinate", VolatilityQuoteCoordinate(str(self.quote_coordinate).strip().lower()))
        object.__setattr__(self, "quote_scale", VolatilityQuoteScale(str(self.quote_scale).strip().lower()))
        object.__setattr__(self, "annualisation_basis", AnnualisationBasis(str(self.annualisation_basis).strip()))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "price_unit", _opt_text(self.price_unit, "price_unit"))
        if self.shift is not None:
            object.__setattr__(self, "shift", _exact_decimal(self.shift, "shift"))
        if mc is VolatilityModelConvention.SHIFTED_LOGNORMAL and self.shift is None:
            raise ValueError("SHIFTED_LOGNORMAL term structure requires an explicit shift")
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class VarianceObservation:
    """Non-negative variance observation (implied or realised variance)."""

    variance_id: str
    underlying_reference: str
    reference_date: date
    value: Decimal
    volatility_type: VolatilityType | str = VolatilityType.REALISED
    model_convention: VolatilityModelConvention | str = VolatilityModelConvention.LOGNORMAL
    annualisation_basis: AnnualisationBasis | str = AnnualisationBasis.TRADING_252
    return_basis: ReturnBasis | str = ReturnBasis.LOG_RETURN
    expiry: date | str | None = None
    currency: str | None = None
    price_unit: str | None = None
    provider_id: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "variance_id", _text(self.variance_id, "variance_id"))
        object.__setattr__(self, "underlying_reference", _text(self.underlying_reference, "underlying_reference"))
        object.__setattr__(self, "reference_date", _exact_date(self.reference_date, "reference_date"))
        object.__setattr__(self, "value", _non_negative_decimal(self.value, "value"))
        object.__setattr__(self, "volatility_type", VolatilityType(str(self.volatility_type).strip().lower()))
        object.__setattr__(
            self, "model_convention", VolatilityModelConvention(str(self.model_convention).strip().lower())
        )
        object.__setattr__(self, "annualisation_basis", AnnualisationBasis(str(self.annualisation_basis).strip()))
        object.__setattr__(self, "return_basis", ReturnBasis(str(self.return_basis).strip().lower()))
        object.__setattr__(self, "expiry", _coerce_expiry(self.expiry))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "price_unit", _opt_text(self.price_unit, "price_unit"))
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "origin", ObservationOrigin(str(self.origin).strip().lower()))
        object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class CorrelationObservation:
    """Externally supplied pairwise correlation observation bounded in ``[-1, 1]``."""

    correlation_id: str
    observable_a: str
    observable_b: str
    reference_date: date
    value: Decimal
    measure_type: CorrelationMeasureType | str = CorrelationMeasureType.PEARSON
    return_basis: ReturnBasis | str = ReturnBasis.LOG_RETURN
    window_days: int | None = None
    horizon: str | None = None
    provider_id: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    observed_at: datetime | None = None
    published_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "correlation_id", _text(self.correlation_id, "correlation_id"))
        a = _text(self.observable_a, "observable_a")
        b = _text(self.observable_b, "observable_b")
        if a == b:
            raise ValueError("CorrelationObservation requires two distinct observables")
        object.__setattr__(self, "observable_a", a)
        object.__setattr__(self, "observable_b", b)
        object.__setattr__(self, "reference_date", _exact_date(self.reference_date, "reference_date"))
        val = _exact_decimal(self.value, "value")
        if val < -_ONE or val > _ONE:
            raise ValueError(f"Correlation value must lie in [-1, 1] (got {val})")
        object.__setattr__(self, "value", val)
        object.__setattr__(self, "measure_type", CorrelationMeasureType(str(self.measure_type).strip().lower()))
        object.__setattr__(self, "return_basis", ReturnBasis(str(self.return_basis).strip().lower()))
        if self.window_days is not None:
            if isinstance(self.window_days, bool) or not isinstance(self.window_days, int) or self.window_days < 2:
                raise ValueError("window_days must be an int >= 2 or None")
        object.__setattr__(self, "horizon", _opt_text(self.horizon, "horizon"))
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "origin", ObservationOrigin(str(self.origin).strip().lower()))
        object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        object.__setattr__(self, "observed_at", _opt_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class CovarianceObservation:
    """Externally supplied or pairwise-derived covariance observation between two observables."""

    covariance_id: str
    observable_a: str
    observable_b: str
    reference_date: date
    value: Decimal
    model_convention: VolatilityModelConvention | str = VolatilityModelConvention.LOGNORMAL
    annualisation_basis: AnnualisationBasis | str = AnnualisationBasis.TRADING_252
    return_basis: ReturnBasis | str = ReturnBasis.LOG_RETURN
    window_days: int | None = None
    currency_a: str | None = None
    currency_b: str | None = None
    provider_id: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "covariance_id", _text(self.covariance_id, "covariance_id"))
        object.__setattr__(self, "observable_a", _text(self.observable_a, "observable_a"))
        object.__setattr__(self, "observable_b", _text(self.observable_b, "observable_b"))
        object.__setattr__(self, "reference_date", _exact_date(self.reference_date, "reference_date"))
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        object.__setattr__(
            self, "model_convention", VolatilityModelConvention(str(self.model_convention).strip().lower())
        )
        object.__setattr__(self, "annualisation_basis", AnnualisationBasis(str(self.annualisation_basis).strip()))
        object.__setattr__(self, "return_basis", ReturnBasis(str(self.return_basis).strip().lower()))
        if self.window_days is not None:
            if isinstance(self.window_days, bool) or not isinstance(self.window_days, int) or self.window_days < 2:
                raise ValueError("window_days must be an int >= 2 or None")
        object.__setattr__(self, "currency_a", _opt_text(self.currency_a, "currency_a"))
        object.__setattr__(self, "currency_b", _opt_text(self.currency_b, "currency_b"))
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "origin", ObservationOrigin(str(self.origin).strip().lower()))
        object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))
