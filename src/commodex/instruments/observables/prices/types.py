"""Core immutable price observation models with exact Decimal and minor-unit preservation (Section 7.3)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import DateRange, DeliveryPeriod, UTCTimestamp
from ....core.conventions.quotation.price_scale import PriceScale, to_major_currency_price
from ...specifications.identifiers import _text
from ..enums import (
    ObservationAvailability,
    ObservationOrigin,
    ObservationPerspective,
    ObservationStatus,
    ObservationValueType,
)
from ..identifiers import create_observation_id
from ..types import (
    ObservableId,
    ObservableReference,
    Observation,
    ObservationId,
    ObservationKey,
    ObservationMetadata,
    ObservationProvenance,
    ObservationQuality,
    ObservationReference,
    ObservationValue,
    ObservationWindow,
)
from .enums import (
    ContractualFixingEligibility,
    PriceSourceKind,
    PriceType,
    SettlementClassification,
)

__all__ = (
    "PriceObservation",
    "BidOfferObservation",
    "PriceRangeObservation",
    "DifferentialObservation",
    "PriceScale",
)


def _exact_decimal(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not float) to preserve exact precision")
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


def _coerce_obs_ref(ref: ObservableReference | ObservationReference | ObservableId | str) -> ObservableReference:
    if isinstance(ref, ObservableReference):
        return ref
    if isinstance(ref, ObservationReference):
        return ObservableReference(
            observable_id=ref.observation_id,
            observation_type=ref.observation_type,
            provider_id=ref.provider_id,
            benchmark_id=ref.benchmark_id,
            unit=ref.unit,
            currency=ref.currency,
            calendar_id=ref.calendar_id,
            version=ref.version,
        )
    return ObservableReference(observable_id=ObservableId(str(ref)))


_NON_OFFICIAL_SOURCE_KINDS: frozenset[PriceSourceKind] = frozenset(
    {PriceSourceKind.INDICATIVE_QUOTE, PriceSourceKind.MODEL_DERIVED}
)

_NON_OFFICIAL_ORIGINS: frozenset[ObservationOrigin] = frozenset(
    {ObservationOrigin.FORECAST, ObservationOrigin.SIMULATED, ObservationOrigin.SYNTHETIC}
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PriceObservation:
    """Immutable commodity price observation preserving exact Decimal, minor units, and provenance (Section 7.3)."""

    observable_reference: ObservableReference | ObservationReference | ObservableId | str
    amount: Decimal | None
    currency: str
    quotation_unit: str
    price_type: PriceType | str
    observation_date: date | None = None
    instant: datetime | None = None
    observation_window: ObservationWindow | None = None
    published_at: datetime | None = None
    status: ObservationStatus | str | None = None
    observation_id: ObservationId | str | None = None
    reference_date: date | None = None
    delivery_period: DeliveryPeriod | DateRange | None = None
    price_scale: PriceScale | None = None
    quotation_scale_factor: Decimal = Decimal("1")
    major_currency: str | None = None
    settlement_classification: SettlementClassification | str | None = None
    source_kind: PriceSourceKind | str = PriceSourceKind.MARKET_OBSERVED
    origin: ObservationOrigin | str | None = None
    availability: ObservationAvailability | str = ObservationAvailability.AVAILABLE
    perspective: ObservationPerspective | str = ObservationPerspective.REALISED
    quality: ObservationQuality | None = None
    observed_at: datetime | None = None
    available_at: datetime | None = None
    received_at: datetime | None = None
    recorded_at: datetime | None = None
    revised_at: datetime | None = None
    revision_id: str | None = None
    supersedes_id: ObservationId | str | None = None
    methodology_reference: str | None = None
    location_id: str | None = None
    grade_id: str | None = None
    provenance: ObservationProvenance | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        ref = _coerce_obs_ref(self.observable_reference)
        object.__setattr__(self, "observable_reference", ref)

        avail = ObservationAvailability(self.availability)
        object.__setattr__(self, "availability", avail)

        if avail is ObservationAvailability.AVAILABLE:
            if self.amount is None:
                raise ValueError("An available PriceObservation requires a finite Decimal amount")
            amt: Decimal | None = _exact_decimal(self.amount, "amount")
        else:
            if self.amount is not None:
                raise ValueError("Only AVAILABLE price observations may supply an amount")
            amt = None
        object.__setattr__(self, "amount", amt)

        # Preserve minor-unit casing (e.g. GBp vs GBP, USc vs USD)
        ccy = _text(self.currency, "currency")
        object.__setattr__(self, "currency", ccy)
        object.__setattr__(self, "quotation_unit", _text(self.quotation_unit, "quotation_unit"))
        object.__setattr__(self, "price_type", PriceType(str(self.price_type).strip().lower()))

        # Exactly one temporal key anchor (observation_date, instant, or observation_window)
        key_count = sum(v is not None for v in (self.observation_date, self.instant, self.observation_window))
        if key_count != 1:
            raise ValueError("Specify exactly one of observation_date, instant, or observation_window")
        if self.observation_date is not None and type(self.observation_date) is not date:
            raise TypeError("observation_date must be an exact civil date")
        inst_dt = _opt_utc(self.instant, "instant")
        object.__setattr__(self, "instant", inst_dt)
        if self.observation_window is not None and not isinstance(self.observation_window, ObservationWindow):
            raise TypeError("observation_window must be an ObservationWindow or None")

        ref_date = self.reference_date if self.reference_date is not None else self.observation_date
        if ref_date is not None and type(ref_date) is not date:
            raise TypeError("reference_date must be an exact civil date or None")
        object.__setattr__(self, "reference_date", ref_date)

        if self.delivery_period is not None and not isinstance(self.delivery_period, (DeliveryPeriod, DateRange)):
            raise TypeError("delivery_period must be a Core Calendar DeliveryPeriod, DateRange, or None")

        scale_factor = _exact_decimal(self.quotation_scale_factor, "quotation_scale_factor")
        if scale_factor <= 0:
            raise ValueError("quotation_scale_factor must be positive")
        if self.price_scale is not None:
            if not isinstance(self.price_scale, PriceScale):
                raise TypeError("price_scale must be a Core PriceScale or None")
            scale_factor = self.price_scale.minor_unit_factor
            maj = self.major_currency or self.price_scale.major_currency
        else:
            maj = self.major_currency or (ccy if scale_factor == Decimal("1") else None)
        object.__setattr__(self, "quotation_scale_factor", scale_factor)
        object.__setattr__(self, "major_currency", _opt_text(maj, "major_currency"))

        if self.settlement_classification is not None:
            object.__setattr__(
                self,
                "settlement_classification",
                SettlementClassification(str(self.settlement_classification).strip().lower()),
            )
        object.__setattr__(self, "source_kind", PriceSourceKind(str(self.source_kind).strip().lower()))
        if self.status is not None:
            object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        if self.origin is not None:
            object.__setattr__(self, "origin", ObservationOrigin(str(self.origin).strip().lower()))
        object.__setattr__(self, "perspective", ObservationPerspective(str(self.perspective).strip().lower()))

        for attr in ("observed_at", "published_at", "available_at", "received_at", "recorded_at", "revised_at"):
            object.__setattr__(self, attr, _opt_utc(getattr(self, attr), attr))

        object.__setattr__(self, "revision_id", _opt_text(self.revision_id, "revision_id"))
        if self.supersedes_id is not None:
            object.__setattr__(self, "supersedes_id", ObservationId(str(self.supersedes_id)))
        object.__setattr__(self, "methodology_reference", _opt_text(self.methodology_reference, "methodology_reference"))
        object.__setattr__(self, "location_id", _opt_text(self.location_id, "location_id"))
        object.__setattr__(self, "grade_id", _opt_text(self.grade_id, "grade_id"))
        object.__setattr__(self, "metadata", MappingProxyType(dict(sorted(self.metadata.items()))))

        if self.observation_id is not None:
            oid = ObservationId(str(self.observation_id))
        else:
            oid = create_observation_id(
                ref.observable_id,
                self.observation_key,
                revision_id=self.revision_id or (self.status.value if self.status is not None else None),
                provider_id=ref.provider_id,
            )
        object.__setattr__(self, "observation_id", oid)

    @property
    def observation_key(self) -> ObservationKey:
        dims: dict[str, str] = {"price_type": self.price_type.value}
        if self.location_id is not None:
            dims["location"] = self.location_id
        if self.grade_id is not None:
            dims["grade"] = self.grade_id
        if self.observation_date is not None:
            return ObservationKey(observation_date=self.observation_date, dimensions=dims)
        if self.instant is not None:
            return ObservationKey(instant=self.instant, dimensions=dims)
        return ObservationKey(window=self.observation_window, dimensions=dims)

    @property
    def is_minor_unit_quoted(self) -> bool:
        return self.quotation_scale_factor != Decimal("1") or (
            self.price_scale is not None and self.price_scale.minor_unit_factor != Decimal("1")
        )

    @property
    def is_model_derived(self) -> bool:
        return self.source_kind is PriceSourceKind.MODEL_DERIVED or self.origin in {
            ObservationOrigin.SIMULATED,
            ObservationOrigin.SYNTHETIC,
            ObservationOrigin.FORECAST,
        }

    @property
    def is_indicative(self) -> bool:
        return (
            self.price_type is PriceType.INDICATIVE
            or self.source_kind is PriceSourceKind.INDICATIVE_QUOTE
            or self.settlement_classification is SettlementClassification.THEORETICAL
        )

    @property
    def fixing_eligibility(self) -> ContractualFixingEligibility:
        """Determine contractual fixing eligibility (indicative/model prices are NEVER official-eligible)."""
        if self.availability is not ObservationAvailability.AVAILABLE or self.status is ObservationStatus.WITHDRAWN:
            return ContractualFixingEligibility.INELIGIBLE
        if self.source_kind in _NON_OFFICIAL_SOURCE_KINDS or self.origin in _NON_OFFICIAL_ORIGINS:
            return ContractualFixingEligibility.INDICATIVE_ONLY
        if self.price_type is PriceType.INDICATIVE or self.settlement_classification is SettlementClassification.THEORETICAL:
            return ContractualFixingEligibility.INDICATIVE_ONLY
        if (
            self.price_type is PriceType.PROVISIONAL
            or self.status in {ObservationStatus.PRELIMINARY, ObservationStatus.PROVISIONAL}
            or self.settlement_classification in {SettlementClassification.PRELIMINARY, SettlementClassification.PROVISIONAL, SettlementClassification.ESTIMATED}
        ):
            return ContractualFixingEligibility.PROVISIONAL_ONLY
        return ContractualFixingEligibility.OFFICIAL_ELIGIBLE

    def is_official_fixing_eligible(self) -> bool:
        return self.fixing_eligibility is ContractualFixingEligibility.OFFICIAL_ELIGIBLE

    def to_major_currency_amount(self) -> tuple[Decimal, str]:
        """Convert minor-unit quotation (e.g. GBp/therm, USc/bu) to exact major currency Decimal."""
        if self.amount is None:
            raise ValueError("Cannot convert unavailable PriceObservation without an amount")
        if self.price_scale is not None:
            major_amt = to_major_currency_price(self.amount, self.price_scale)
            return major_amt, self.price_scale.major_currency or self.major_currency or self.currency
        return self.amount * self.quotation_scale_factor, self.major_currency or self.currency

    def correct(
        self,
        new_amount: Decimal | int | str,
        *,
        revised_at: datetime,
        published_at: datetime | None = None,
        available_at: datetime | None = None,
        revision_id: str | None = None,
        observation_id: ObservationId | str | None = None,
        status: ObservationStatus = ObservationStatus.CORRECTED,
    ) -> PriceObservation:
        """Issue an immutable corrected revision linked via ``supersedes_id`` without overwriting the original."""
        return replace(
            self,
            observation_id=observation_id,
            amount=_exact_decimal(new_amount, "new_amount"),
            status=status,
            revised_at=revised_at,
            published_at=published_at if published_at is not None else revised_at,
            available_at=available_at if available_at is not None else (published_at or revised_at),
            revision_id=revision_id,
            supersedes_id=self.observation_id,
        )

    def to_observation(self) -> Observation:
        """Bridge cleanly into the canonical :class:`Observation` record for history/PIT operations."""
        val = (
            ObservationValue(
                value_type=ObservationValueType.MONETARY_AMOUNT,
                value=self.amount,
                unit=self.quotation_unit,
                currency=self.currency,
                basis=self.price_type.value,
            )
            if self.amount is not None
            else None
        )
        tags = [f"price_type:{self.price_type.value}", f"source_kind:{self.source_kind.value}"]
        if self.settlement_classification is not None:
            tags.append(f"settlement_class:{self.settlement_classification.value}")
        if self.methodology_reference is not None:
            tags.append(f"methodology:{self.methodology_reference}")
        return Observation(
            observation_id=self.observation_id,  # type: ignore[arg-type]
            observable_reference=self.observable_reference,  # type: ignore[arg-type]
            observation_key=self.observation_key,
            value=val,
            status=self.status,  # type: ignore[arg-type]
            availability=self.availability,  # type: ignore[arg-type]
            origin=self.origin,  # type: ignore[arg-type]
            perspective=self.perspective,  # type: ignore[arg-type]
            observed_at=self.observed_at,
            published_at=self.published_at,
            available_at=self.available_at,
            received_at=self.received_at,
            recorded_at=self.recorded_at,
            revised_at=self.revised_at,
            revision_id=self.revision_id,
            supersedes_id=self.supersedes_id,  # type: ignore[arg-type]
            quality=self.quality,
            provenance=self.provenance,
            metadata=ObservationMetadata(tags=tuple(tags), provenance=self.provenance),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class BidOfferObservation:
    """Two-sided market quotation pairing exact bid and ask prices."""

    observable_reference: ObservableReference | ObservationReference | ObservableId | str
    bid: Decimal
    ask: Decimal
    currency: str
    quotation_unit: str
    observation_date: date | None = None
    instant: datetime | None = None
    published_at: datetime | None = None
    status: ObservationStatus | str | None = None
    source_kind: PriceSourceKind | str = PriceSourceKind.MARKET_OBSERVED
    allow_crossed: bool = False
    price_scale: PriceScale | None = None
    quotation_scale_factor: Decimal = Decimal("1")
    location_id: str | None = None
    grade_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "observable_reference", _coerce_obs_ref(self.observable_reference))
        b = _exact_decimal(self.bid, "bid")
        a = _exact_decimal(self.ask, "ask")
        if not self.allow_crossed and b > a:
            raise ValueError(f"Bid ({b}) cannot exceed ask ({a}) unless allow_crossed=True")
        object.__setattr__(self, "bid", b)
        object.__setattr__(self, "ask", a)
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        object.__setattr__(self, "quotation_unit", _text(self.quotation_unit, "quotation_unit"))
        object.__setattr__(self, "instant", _opt_utc(self.instant, "instant"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        if self.status is not None:
            object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        object.__setattr__(self, "source_kind", PriceSourceKind(str(self.source_kind).strip().lower()))

    @property
    def spread(self) -> Decimal:
        return self.ask - self.bid

    @property
    def midpoint(self) -> Decimal:
        return (self.bid + self.ask) / Decimal("2")

    def bid_observation(self) -> PriceObservation:
        return PriceObservation(
            observable_reference=self.observable_reference,
            amount=self.bid,
            currency=self.currency,
            quotation_unit=self.quotation_unit,
            price_type=PriceType.BID,
            observation_date=self.observation_date,
            instant=self.instant,
            published_at=self.published_at,
            status=self.status,
            source_kind=self.source_kind,
            price_scale=self.price_scale,
            quotation_scale_factor=self.quotation_scale_factor,
            location_id=self.location_id,
            grade_id=self.grade_id,
        )

    def ask_observation(self) -> PriceObservation:
        return PriceObservation(
            observable_reference=self.observable_reference,
            amount=self.ask,
            currency=self.currency,
            quotation_unit=self.quotation_unit,
            price_type=PriceType.ASK,
            observation_date=self.observation_date,
            instant=self.instant,
            published_at=self.published_at,
            status=self.status,
            source_kind=self.source_kind,
            price_scale=self.price_scale,
            quotation_scale_factor=self.quotation_scale_factor,
            location_id=self.location_id,
            grade_id=self.grade_id,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class PriceRangeObservation:
    """High/low (and optional open/close) price range observation over a date or window."""

    observable_reference: ObservableReference | ObservationReference | ObservableId | str
    low: Decimal
    high: Decimal
    currency: str
    quotation_unit: str
    open_price: Decimal | None = None
    close_price: Decimal | None = None
    observation_date: date | None = None
    observation_window: ObservationWindow | None = None
    published_at: datetime | None = None
    status: ObservationStatus | str | None = None
    source_kind: PriceSourceKind | str = PriceSourceKind.MARKET_OBSERVED

    def __post_init__(self) -> None:
        object.__setattr__(self, "observable_reference", _coerce_obs_ref(self.observable_reference))
        lo = _exact_decimal(self.low, "low")
        hi = _exact_decimal(self.high, "high")
        if lo > hi:
            raise ValueError(f"Price range low ({lo}) cannot exceed high ({hi})")
        object.__setattr__(self, "low", lo)
        object.__setattr__(self, "high", hi)
        if self.open_price is not None:
            op = _exact_decimal(self.open_price, "open_price")
            if op < lo or op > hi:
                raise ValueError("open_price must lie within [low, high]")
            object.__setattr__(self, "open_price", op)
        if self.close_price is not None:
            cl = _exact_decimal(self.close_price, "close_price")
            if cl < lo or cl > hi:
                raise ValueError("close_price must lie within [low, high]")
            object.__setattr__(self, "close_price", cl)
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        object.__setattr__(self, "quotation_unit", _text(self.quotation_unit, "quotation_unit"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        if self.status is not None:
            object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        object.__setattr__(self, "source_kind", PriceSourceKind(str(self.source_kind).strip().lower()))

    @property
    def width(self) -> Decimal:
        return self.high - self.low

    @property
    def midpoint(self) -> Decimal:
        return (self.low + self.high) / Decimal("2")


@dataclass(frozen=True, slots=True, kw_only=True)
class DifferentialObservation:
    """Signed premium or discount relative to a reference benchmark price."""

    observable_reference: ObservableReference | ObservationReference | ObservableId | str
    reference_observable_id: ObservableId | str
    amount: Decimal
    currency: str
    quotation_unit: str
    differential_kind: str = "location"
    observation_date: date | None = None
    instant: datetime | None = None
    published_at: datetime | None = None
    status: ObservationStatus | str | None = None
    source_kind: PriceSourceKind | str = PriceSourceKind.EXTERNAL_ASSESSMENT
    methodology_reference: str | None = None
    location_id: str | None = None
    grade_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "observable_reference", _coerce_obs_ref(self.observable_reference))
        object.__setattr__(self, "reference_observable_id", ObservableId(str(self.reference_observable_id)))
        object.__setattr__(self, "amount", _exact_decimal(self.amount, "amount"))
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        object.__setattr__(self, "quotation_unit", _text(self.quotation_unit, "quotation_unit"))
        object.__setattr__(self, "differential_kind", _text(self.differential_kind, "differential_kind").lower())
        object.__setattr__(self, "instant", _opt_utc(self.instant, "instant"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        if self.status is not None:
            object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        object.__setattr__(self, "source_kind", PriceSourceKind(str(self.source_kind).strip().lower()))

    def to_price_observation(self) -> PriceObservation:
        return PriceObservation(
            observable_reference=self.observable_reference,
            amount=self.amount,
            currency=self.currency,
            quotation_unit=self.quotation_unit,
            price_type=PriceType.DIFFERENTIAL,
            observation_date=self.observation_date,
            instant=self.instant,
            published_at=self.published_at,
            status=self.status,
            source_kind=self.source_kind,
            methodology_reference=self.methodology_reference,
            location_id=self.location_id,
            grade_id=self.grade_id,
            metadata={
                "reference_observable_id": str(self.reference_observable_id),
                "differential_kind": self.differential_kind,
            },
        )

    def apply_to(self, benchmark_price: PriceObservation) -> PriceObservation:
        """Apply this signed differential to a compatible benchmark :class:`PriceObservation`."""
        if not isinstance(benchmark_price, PriceObservation) or benchmark_price.amount is None:
            raise TypeError("benchmark_price must be an available PriceObservation")
        if benchmark_price.currency != self.currency:
            raise ValueError(
                f"Currency mismatch applying differential ({self.currency}) to benchmark ({benchmark_price.currency})"
            )
        if benchmark_price.quotation_unit.lower() != self.quotation_unit.lower():
            raise ValueError(
                f"Quotation unit mismatch applying differential ({self.quotation_unit}) "
                f"to benchmark ({benchmark_price.quotation_unit})"
            )
        return PriceObservation(
            observable_reference=self.observable_reference,
            amount=benchmark_price.amount + self.amount,
            currency=self.currency,
            quotation_unit=self.quotation_unit,
            price_type=PriceType.PHYSICAL,
            observation_date=benchmark_price.observation_date,
            instant=benchmark_price.instant,
            observation_window=benchmark_price.observation_window,
            published_at=max(
                [t for t in (benchmark_price.published_at, self.published_at) if t is not None],
                default=None,
            ),
            status=benchmark_price.status,
            source_kind=PriceSourceKind.DERIVED,
            origin=ObservationOrigin.CALCULATED,
            delivery_period=benchmark_price.delivery_period,
            methodology_reference=self.methodology_reference or benchmark_price.methodology_reference,
            location_id=self.location_id or benchmark_price.location_id,
            grade_id=self.grade_id or benchmark_price.grade_id,
        )
