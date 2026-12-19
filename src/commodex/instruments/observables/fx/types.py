"""Immutable data models and vocabularies for FX observables (Section 13)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ....core.units.currencies import FXFixing
from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .currency_pair import CurrencyPair, FXQuotationDirection, parse_currency_pair

__all__ = (
    "FXRateType",
    "FXOriginKind",
    "FXProvenance",
    "FXObservation",
    "FXBidAskQuote",
    "FXForwardPointsObservation",
    "ContractualFXRate",
)


class FXRateType(StrEnum):
    """FX observable types (Section 13.1)."""

    SPOT = "spot"
    FORWARD = "forward"
    FIXING = "fixing"
    BID = "bid"
    ASK = "ask"
    MIDPOINT = "midpoint"
    INVERSE = "inverse"
    CROSS = "cross"
    FORWARD_POINTS = "forward_points"
    CONTRACTUAL_FIXED = "contractual_fixed"


class FXOriginKind(StrEnum):
    """Strict provenance boundary separating live FX observations, official fixings, derived rates, and contractual fixed FX."""

    LIVE_OBSERVED = "live_observed"
    OFFICIAL_FIXING = "official_fixing"
    DERIVED_MIDPOINT = "derived_midpoint"
    DERIVED_INVERSE = "derived_inverse"
    DERIVED_CROSS = "derived_cross"
    DERIVED_FORWARD = "derived_forward"
    CONTRACTUAL_FIXED = "contractual_fixed"


def _exact_decimal(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not float)")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    return dec


def _positive_decimal(value: Decimal | int | str, name: str) -> Decimal:
    dec = _exact_decimal(value, name)
    if dec <= 0:
        raise ValueError(f"{name} must be strictly positive (got {dec})")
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


def _opt_date(value: date | None, name: str) -> date | None:
    if value is None:
        return None
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact civil date or None")
    return value


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


@dataclass(frozen=True, slots=True, kw_only=True)
class FXProvenance:
    """Explicit conversion and derivation provenance for an FX observation (Section 13.3)."""

    origin_kind: FXOriginKind
    provider: str | None = None
    fixing_methodology: str | None = None
    source_pairs: tuple[str, ...] = ()
    pivot_currency: str | None = None
    timing_mismatch: timedelta | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "origin_kind", FXOriginKind(str(self.origin_kind).strip().lower()))
        object.__setattr__(self, "provider", _opt_text(self.provider, "provider"))
        object.__setattr__(self, "fixing_methodology", _opt_text(self.fixing_methodology, "fixing_methodology"))
        object.__setattr__(self, "source_pairs", tuple(str(p) for p in self.source_pairs))
        object.__setattr__(self, "pivot_currency", _opt_text(self.pivot_currency, "pivot_currency"))
        if self.timing_mismatch is not None:
            if not isinstance(self.timing_mismatch, timedelta) or self.timing_mismatch < timedelta(0):
                raise ValueError("timing_mismatch must be a non-negative timedelta or None")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")


@dataclass(frozen=True, slots=True, kw_only=True)
class FXObservation:
    """Positive, oriented FX rate observation carrying all Section 13.2 metadata."""

    pair: CurrencyPair | str
    rate: Decimal
    rate_type: FXRateType | str = FXRateType.SPOT
    reference_timestamp: datetime
    value_date: date | None = None
    tenor: str = "SPOT"
    provider: str
    fixing_methodology: str | None = None
    revision: int = 0
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    origin_kind: FXOriginKind | str = FXOriginKind.LIVE_OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    published_at: datetime | None = None
    valid_until: datetime | None = None
    provenance: FXProvenance | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        resolved_pair = parse_currency_pair(self.pair)
        object.__setattr__(self, "pair", resolved_pair)
        object.__setattr__(self, "rate", _positive_decimal(self.rate, "rate"))
        object.__setattr__(self, "rate_type", FXRateType(str(self.rate_type).strip().lower()))
        ref_ts = _opt_utc(self.reference_timestamp, "reference_timestamp")
        if ref_ts is None:
            raise ValueError("reference_timestamp is required")
        object.__setattr__(self, "reference_timestamp", ref_ts)
        object.__setattr__(self, "value_date", _opt_date(self.value_date, "value_date"))
        object.__setattr__(self, "tenor", _text(self.tenor, "tenor"))
        object.__setattr__(self, "provider", _text(self.provider, "provider"))
        object.__setattr__(self, "fixing_methodology", _opt_text(self.fixing_methodology, "fixing_methodology"))
        if isinstance(self.revision, bool) or not isinstance(self.revision, int) or self.revision < 0:
            raise ValueError("revision must be a non-negative int")
        object.__setattr__(self, "origin", ObservationOrigin(str(self.origin).strip().lower()))
        okind = FXOriginKind(str(self.origin_kind).strip().lower())
        object.__setattr__(self, "origin_kind", okind)
        object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        vu = _opt_utc(self.valid_until, "valid_until")
        if vu is not None and vu < ref_ts:
            raise ValueError("valid_until cannot precede reference_timestamp")
        object.__setattr__(self, "valid_until", vu)
        if self.provenance is None:
            object.__setattr__(
                self,
                "provenance",
                FXProvenance(
                    origin_kind=okind,
                    provider=self.provider,
                    fixing_methodology=self.fixing_methodology,
                    source_pairs=(resolved_pair.symbol,),
                ),
            )
        elif not isinstance(self.provenance, FXProvenance):
            raise TypeError("provenance must be an FXProvenance or None")
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def base_currency(self) -> str:
        return self.pair.base

    @property
    def quote_currency(self) -> str:
        return self.pair.quote

    @property
    def quotation_direction(self) -> FXQuotationDirection:
        return self.pair.quotation_direction

    @property
    def reference_date(self) -> date:
        return self.reference_timestamp.date()

    @property
    def is_live_market_observation(self) -> bool:
        return self.origin_kind is not FXOriginKind.CONTRACTUAL_FIXED

    def convert_base_to_quote(self, base_amount: Decimal | int | str) -> Decimal:
        """Convert an amount in ``base_currency`` into ``quote_currency`` using ``base_amount * rate``."""
        amt = _exact_decimal(base_amount, "base_amount")
        return amt * self.rate

    def convert_quote_to_base(self, quote_amount: Decimal | int | str) -> Decimal:
        """Convert an amount in ``quote_currency`` into ``base_currency`` using ``quote_amount / rate``."""
        amt = _exact_decimal(quote_amount, "quote_amount")
        return amt / self.rate

    def to_core_fx_fixing(self) -> FXFixing:
        """Convert to Core Units :class:`FXFixing` for interoperability with Core unit conversions."""
        return FXFixing(
            base=self.pair.base,
            quote=self.pair.quote,
            rate=self.rate,
            source=self.provider,
            timestamp=self.reference_timestamp,
            tenor=self.tenor,
            methodology=self.fixing_methodology or self.rate_type.value,
            valid_until=self.valid_until,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class FXBidAskQuote:
    """Two-sided directional FX quotation (never silently repairs crossed bid > ask)."""

    pair: CurrencyPair | str
    bid: Decimal
    ask: Decimal
    reference_timestamp: datetime
    provider: str
    value_date: date | None = None
    tenor: str = "SPOT"
    fixing_methodology: str | None = None
    revision: int = 0
    origin_kind: FXOriginKind | str = FXOriginKind.LIVE_OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "pair", parse_currency_pair(self.pair))
        object.__setattr__(self, "bid", _positive_decimal(self.bid, "bid"))
        object.__setattr__(self, "ask", _positive_decimal(self.ask, "ask"))
        ref_ts = _opt_utc(self.reference_timestamp, "reference_timestamp")
        if ref_ts is None:
            raise ValueError("reference_timestamp is required")
        object.__setattr__(self, "reference_timestamp", ref_ts)
        object.__setattr__(self, "provider", _text(self.provider, "provider"))
        object.__setattr__(self, "value_date", _opt_date(self.value_date, "value_date"))
        object.__setattr__(self, "tenor", _text(self.tenor, "tenor"))
        object.__setattr__(self, "fixing_methodology", _opt_text(self.fixing_methodology, "fixing_methodology"))
        if isinstance(self.revision, bool) or not isinstance(self.revision, int) or self.revision < 0:
            raise ValueError("revision must be a non-negative int")
        object.__setattr__(self, "origin_kind", FXOriginKind(str(self.origin_kind).strip().lower()))
        object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def is_crossed(self) -> bool:
        return self.bid > self.ask

    @property
    def spread(self) -> Decimal:
        return self.ask - self.bid


@dataclass(frozen=True, slots=True, kw_only=True)
class FXForwardPointsObservation:
    """Signed forward points convention ``(forward - spot) / point_scale`` (Section 13.1)."""

    pair: CurrencyPair | str
    points: Decimal
    point_scale: Decimal = Decimal("0.0001")
    tenor: str
    reference_timestamp: datetime
    provider: str
    value_date: date | None = None
    fixing_methodology: str | None = None
    revision: int = 0
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "pair", parse_currency_pair(self.pair))
        object.__setattr__(self, "points", _exact_decimal(self.points, "points"))
        object.__setattr__(self, "point_scale", _positive_decimal(self.point_scale, "point_scale"))
        object.__setattr__(self, "tenor", _text(self.tenor, "tenor"))
        ref_ts = _opt_utc(self.reference_timestamp, "reference_timestamp")
        if ref_ts is None:
            raise ValueError("reference_timestamp is required")
        object.__setattr__(self, "reference_timestamp", ref_ts)
        object.__setattr__(self, "provider", _text(self.provider, "provider"))
        object.__setattr__(self, "value_date", _opt_date(self.value_date, "value_date"))
        object.__setattr__(self, "fixing_methodology", _opt_text(self.fixing_methodology, "fixing_methodology"))
        if isinstance(self.revision, bool) or not isinstance(self.revision, int) or self.revision < 0:
            raise ValueError("revision must be a non-negative int")
        object.__setattr__(self, "origin", ObservationOrigin(str(self.origin).strip().lower()))
        object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def rate_adjustment(self) -> Decimal:
        return self.points * self.point_scale


@dataclass(frozen=True, slots=True, kw_only=True)
class ContractualFXRate:
    """Agreed fixed contractual FX conversion rate — strictly distinct from live FX observations (Section 13.1)."""

    contract_reference: str
    pair: CurrencyPair | str
    fixed_rate: Decimal
    agreed_date: date
    value_date: date | None = None
    settlement_purpose: str = "contractual_settlement"
    notes: str = ""
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "contract_reference", _text(self.contract_reference, "contract_reference"))
        object.__setattr__(self, "pair", parse_currency_pair(self.pair))
        object.__setattr__(self, "fixed_rate", _positive_decimal(self.fixed_rate, "fixed_rate"))
        if type(self.agreed_date) is not date:
            raise TypeError("agreed_date must be an exact civil date")
        object.__setattr__(self, "value_date", _opt_date(self.value_date, "value_date"))
        object.__setattr__(self, "settlement_purpose", _text(self.settlement_purpose, "settlement_purpose"))
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def is_live_market_observation(self) -> bool:
        return False

    def convert_base_to_quote(self, base_amount: Decimal | int | str) -> Decimal:
        return _exact_decimal(base_amount, "base_amount") * self.fixed_rate

    def convert_quote_to_base(self, quote_amount: Decimal | int | str) -> Decimal:
        return _exact_decimal(quote_amount, "quote_amount") / self.fixed_rate
