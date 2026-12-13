"""Thin compositional market convention profile model and capability metadata.

Market profiles combine existing convention modules (day count, quotation,
settlement, delivery, quantity, quality, pricing, payment, contract, collateral,
trade, and benchmarks) without re-implementing any calculation engine.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any, cast

from ...calendar.provenance import freeze_audit_value
from ..benchmarks.types import BenchmarkConvention
from ..collateral.types import CollateralConvention
from ..contract.types import ContractConvention
from ..day_count.types import DayCountConvention
from ..delivery.enums import Incoterm2020, LocationType
from ..delivery.incoterms import default_incoterm_2020
from ..delivery.location import DeliveryLocation
from ..delivery.mechanisms import DeliveryMechanismConvention
from ..delivery.types import DeliveryConvention
from ..payment.enums import PaymentLagUnit, PaymentTermType
from ..payment.payment_terms import default_payment_terms
from ..payment.types import PaymentConvention
from ..pricing.enums import PricingMethod
from ..pricing.types import PricingConvention
from ..quality.commodity_profiles import get_commodity_quality_profile
from ..quality.enums import CommodityQualitySector
from ..quality.specifications import QualitySpecification
from ..quality.types import QualityConvention
from ..quantity.measurement_basis import MeasurementBasisConvention, QuantityBasis
from ..quantity.types import QuantityConvention
from ..quotation.enums import QuotationPreset
from ..quotation.types import QuotationConvention, default_quotation_convention
from ..settlement.enums import SettlementEvent, SettlementMethod
from ..settlement.physical import PhysicalDeliveryMechanism
from ..settlement.types import SettlementConvention
from ..trade.types import TradeConvention
from ..types import (
    ConventionId,
    ConventionMetadata,
    ConventionVersion,
    EffectivePeriod,
)

__all__ = [
    "CapabilitySupport",
    "CommodityCapabilityProfile",
    "MarketConventionProfile",
    "MarketSector",
    "compose_market_profile",
    "quality_convention_from_sector",
]


class MarketSector(StrEnum):
    """Top-level commodity sector grouping for market convention profiles."""

    ENERGY = "energy"
    METALS = "metals"
    AGRICULTURE = "agriculture"
    ENVIRONMENTAL = "environmental"
    OTHER = "other"


class CapabilitySupport(StrEnum):
    """Architectural convention expressiveness indicator (not a product-verification claim)."""

    SUPPORTED = "supported"
    OPTIONAL = "optional"
    APPLICABLE = "applicable"
    TRANSFER = "transfer"
    SERVICE = "service"
    OBSERVATION = "observation"
    ELIGIBILITY = "eligibility"
    CONTRACTUAL = "contractual"
    NOT_APPLICABLE = "not_applicable"


@dataclass(frozen=True, slots=True)
class CommodityCapabilityProfile:
    """Convention capabilities expressible for a commodity class (Section 15.2 matrix)."""

    physical: CapabilitySupport
    cash: CapabilitySupport
    flow_count: CapabilitySupport
    quality: CapabilitySupport
    benchmark_pricing: CapabilitySupport

    def __post_init__(self) -> None:
        object.__setattr__(self, "physical", CapabilitySupport(self.physical))
        object.__setattr__(self, "cash", CapabilitySupport(self.cash))
        object.__setattr__(self, "flow_count", CapabilitySupport(self.flow_count))
        object.__setattr__(self, "quality", CapabilitySupport(self.quality))
        object.__setattr__(self, "benchmark_pricing", CapabilitySupport(self.benchmark_pricing))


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


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class MarketConventionProfile:
    """Thin composition of commodity-specific conventions and calendar references.

    Users can construct custom instances directly or derive variants from sector
    templates using :meth:`with_overrides`.
    """

    profile_id: str
    commodity_id: str
    sector: MarketSector = MarketSector.OTHER
    version: ConventionVersion | str = "1"
    day_count_convention: DayCountConvention | str | None = None
    quotation_convention: QuotationConvention | None = None
    settlement_convention: SettlementConvention | None = None
    delivery_convention: DeliveryConvention | None = None
    quantity_convention: QuantityConvention | None = None
    quality_convention: QualityConvention | None = None
    pricing_convention: PricingConvention | None = None
    payment_convention: PaymentConvention | None = None
    contract_convention: ContractConvention | None = None
    collateral_convention: CollateralConvention | None = None
    trade_convention: TradeConvention | None = None
    benchmark_convention: BenchmarkConvention | None = None
    trading_calendar_id: str | None = None
    delivery_calendar_id: str | None = None
    settlement_calendar_id: str | None = None
    capabilities: CommodityCapabilityProfile | None = None
    effective_period: EffectivePeriod = field(default_factory=EffectivePeriod)
    metadata: ConventionMetadata = field(default_factory=ConventionMetadata)
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "profile_id", _text(self.profile_id, "profile_id"))
        object.__setattr__(self, "commodity_id", _text(self.commodity_id, "commodity_id"))
        object.__setattr__(self, "sector", MarketSector(self.sector))
        object.__setattr__(self, "version", ConventionVersion(self.version))

        if self.day_count_convention is not None and not isinstance(
            self.day_count_convention, DayCountConvention
        ):
            object.__setattr__(
                self,
                "day_count_convention",
                _text(self.day_count_convention, "day_count_convention"),
            )

        type_checks = (
            ("quotation_convention", QuotationConvention),
            ("settlement_convention", SettlementConvention),
            ("delivery_convention", DeliveryConvention),
            ("quantity_convention", QuantityConvention),
            ("quality_convention", QualityConvention),
            ("pricing_convention", PricingConvention),
            ("payment_convention", PaymentConvention),
            ("contract_convention", ContractConvention),
            ("collateral_convention", CollateralConvention),
            ("trade_convention", TradeConvention),
            ("benchmark_convention", BenchmarkConvention),
            ("capabilities", CommodityCapabilityProfile),
        )
        for attr, expected in type_checks:
            val = getattr(self, attr)
            if val is not None and not isinstance(val, expected):
                raise TypeError(f"{attr} must be a {expected.__name__}")

        object.__setattr__(
            self, "trading_calendar_id", _opt_text(self.trading_calendar_id, "trading_calendar_id")
        )
        object.__setattr__(
            self,
            "delivery_calendar_id",
            _opt_text(self.delivery_calendar_id, "delivery_calendar_id"),
        )
        object.__setattr__(
            self,
            "settlement_calendar_id",
            _opt_text(self.settlement_calendar_id, "settlement_calendar_id"),
        )
        if not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        if not isinstance(self.metadata, ConventionMetadata):
            raise TypeError("metadata must be a ConventionMetadata")
        object.__setattr__(self, "parameters", _freeze(self.parameters))

    @property
    def convention_id(self) -> ConventionId:
        return ConventionId(self.profile_id)

    def with_overrides(self, **updates: Any) -> MarketConventionProfile:
        """Return a new :class:`MarketConventionProfile` with user-supplied overrides."""
        return replace(self, **updates)


def quality_convention_from_sector(
    convention_id: str,
    commodity_id: str,
    sector: CommodityQualitySector,
    *,
    version: str = "1",
) -> QualityConvention:
    """Build a threshold-free :class:`QualityConvention` from a quality sector catalogue."""
    catalogue = get_commodity_quality_profile(sector)
    specs = tuple(tmpl.to_specification() for tmpl in catalogue.attributes)
    return QualityConvention(
        convention_id=convention_id,
        version=version,
        commodity_id=commodity_id,
        specifications=specs,
        sector=sector,
    )


def compose_market_profile(
    *,
    profile_id: str,
    commodity_id: str,
    sector: MarketSector,
    capabilities: CommodityCapabilityProfile,
    day_count_convention: DayCountConvention | str | None,
    quotation_preset: QuotationPreset,
    settlement_method: SettlementMethod,
    settlement_event: SettlementEvent = SettlementEvent.FINAL_SETTLEMENT,
    allow_provisional_settlement: bool = False,
    delivery_mechanism: PhysicalDeliveryMechanism | None = None,
    delivery_location_id: str | None = None,
    delivery_location_type: LocationType = LocationType.HUB,
    incoterm: Incoterm2020 | None = None,
    quantity_unit: str | None = None,
    quantity_basis: QuantityBasis = QuantityBasis.NET,
    quality_sector: CommodityQualitySector | None = None,
    quality_attributes: tuple[tuple[str, str], ...] = (),
    pricing_method: PricingMethod = PricingMethod.BENCHMARK_PLUS_DIFFERENTIAL,
    pricing_currency: str = "USD",
    pricing_unit: str | None = None,
    payment_term: PaymentTermType = PaymentTermType.NET_N,
    payment_lag_days: int = 30,
    payment_lag_unit: PaymentLagUnit = PaymentLagUnit.CALENDAR_DAYS,
    trading_calendar_id: str | None = None,
    delivery_calendar_id: str | None = None,
    settlement_calendar_id: str | None = None,
    description: str = "",
    overrides: Mapping[str, Any] | None = None,
) -> MarketConventionProfile:
    """Thin helper composing existing convention modules into a :class:`MarketConventionProfile`."""
    prefix = profile_id
    quotation = default_quotation_convention(
        quotation_preset,
        convention_id=f"{prefix}.QUOTATION",
    )
    settlement = SettlementConvention(
        convention_id=f"{prefix}.SETTLEMENT",
        version="1",
        method=settlement_method,
        event=settlement_event,
        calendar_id=settlement_calendar_id,
        allow_provisional=allow_provisional_settlement,
    )

    delivery: DeliveryConvention | None = None
    if delivery_mechanism is not None:
        loc_id = delivery_location_id or f"{commodity_id}.DELIVERY_POINT"
        delivery = DeliveryConvention(
            convention_id=f"{prefix}.DELIVERY",
            version="1",
            mechanism=DeliveryMechanismConvention(mechanism=delivery_mechanism),
            location=DeliveryLocation(
                location_id=loc_id,
                location_type=delivery_location_type,
            ),
            incoterm=(
                default_incoterm_2020(incoterm, named_place=loc_id)
                if incoterm is not None
                else None
            ),
        )

    quantity: QuantityConvention | None = None
    if quantity_unit is not None:
        quantity = QuantityConvention(
            convention_id=f"{prefix}.QUANTITY",
            version="1",
            quantity_unit=quantity_unit,
            measurement_basis=MeasurementBasisConvention(
                basis=quantity_basis,
                quantity_unit=quantity_unit,
            ),
        )

    quality: QualityConvention | None = None
    if quality_sector is not None:
        quality = quality_convention_from_sector(
            f"{prefix}.QUALITY", commodity_id, quality_sector
        )
    elif quality_attributes:
        quality = QualityConvention(
            convention_id=f"{prefix}.QUALITY",
            version="1",
            commodity_id=commodity_id,
            specifications=tuple(
                QualitySpecification(attribute_id=attr_id, measurement_unit=unit)
                for attr_id, unit in quality_attributes
            ),
        )

    p_unit = pricing_unit or quantity_unit or quotation.quotation_unit or "unit"
    pricing = PricingConvention(
        convention_id=f"{prefix}.PRICING",
        version="1",
        method=pricing_method,
        currency=pricing_currency,
        price_unit=p_unit,
    )

    term_kwargs: dict[str, Any] = {"calendar_id": settlement_calendar_id}
    if payment_term in (
        PaymentTermType.NET_N,
        PaymentTermType.INVOICE_DATE,
        PaymentTermType.BILL_OF_LADING,
        PaymentTermType.DEFERRED_PAYMENT,
        PaymentTermType.OPEN_ACCOUNT,
        PaymentTermType.PROVISIONAL_PAYMENT,
    ):
        term_kwargs["lag_days"] = payment_lag_days
        term_kwargs["lag_unit"] = payment_lag_unit
    payment = PaymentConvention(
        convention_id=f"{prefix}.PAYMENT",
        version="1",
        payment_terms=default_payment_terms(payment_term, **term_kwargs),
    )

    profile = MarketConventionProfile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=sector,
        day_count_convention=day_count_convention,
        quotation_convention=quotation,
        settlement_convention=settlement,
        delivery_convention=delivery,
        quantity_convention=quantity,
        quality_convention=quality,
        pricing_convention=pricing,
        payment_convention=payment,
        trading_calendar_id=trading_calendar_id,
        delivery_calendar_id=delivery_calendar_id,
        settlement_calendar_id=settlement_calendar_id,
        capabilities=capabilities,
        metadata=ConventionMetadata(
            description=description
            or f"Illustrative template convention profile for {commodity_id} (user-overridable)."
        ),
    )
    if overrides:
        profile = profile.with_overrides(**overrides)
    return profile
