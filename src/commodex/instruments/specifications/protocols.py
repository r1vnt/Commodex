"""Structural typing protocols and provider capability contracts for instrument specifications.

Defines lightweight, capability-separated :class:`typing.Protocol` interfaces so
internal specification components, custom commodity/instrument profiles, external
specification providers, and future instrument classes interoperate structurally
without mandatory inheritance or bundled commercial data.

Dependency position:
``types / enums / exceptions`` -> ``protocols`` -> ``base`` -> component packages -> adapters.
Concrete specification component types are imported only under ``TYPE_CHECKING`` to
prevent circular imports and keep module import instant and offline.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Generic, Protocol, TypeVar, runtime_checkable

from .enums import InstrumentType, PriceType, QuantityType
from .exceptions import (
    InvalidSpecificationProviderResponseError,
    SpecificationError,
    SpecificationProviderError,
    UnsupportedProviderCapabilityError,
)

if TYPE_CHECKING:
    from ...core.calendar.types import DateRange, DeliveryPeriod
    from ...core.conventions.enums import SettlementMethod
    from ...core.conventions.types import ConventionReference
    from ...core.units.registry import Quantity
    from ._common import (
        SpecificationContext,
        SpecificationOverride,
        SpecificationReference,
        SpecificationResolution,
        SpecificationSnapshot,
    )
    from .contractual import ContractualSpecification
    from .currency import CurrencySpecification
    from .delivery import DeliverySpecification
    from .identifiers import SpecificationVersion
    from .lifecycle import LifecycleSpecification
    from .pricing import PricingSpecification
    from .quality import QualitySpecification
    from .quantity import QuantitySpecification
    from .quotation import QuotationSpecification
    from .regulatory import RegulatorySpecification
    from .settlement import SettlementSpecification
    from .trading import TradingSpecification
    from .underlying import UnderlyingSpecification
    from .validation import SpecificationValidationResult

__all__ = (
    # Enums & supporting structured records
    "ProviderCapability",
    "QualityComplianceStatus",
    "SpecificationComponentType",
    "ProductSpecificationQuery",
    "SpecificationPage",
    "BulkSpecificationItem",
    "BulkSpecificationResult",
    "BulkSpecificationResolution",
    "SpecificationSnapshotMetadata",
    "SpecificationComponents",
    "QuantityResolutionContext",
    "TradingSpecificationContext",
    "QualityMeasurement",
    "QualityValidationResult",
    "ResolvedUnderlying",
    "SettlementInputRequirement",
    "PricingInputRequirement",
    "CalendarReference",
    "CalendarRuleReference",
    # 2.2 Base specification protocols
    "IdentifiableSpecification",
    "VersionedSpecification",
    "EffectiveDatedSpecification",
    "ValidatableSpecification",
    "SerialisableSpecification",
    "FingerprintableSpecification",
    "ContextualSpecification",
    "ComposableSpecification",
    "OverridableSpecification",
    "DependencyAwareSpecification",
    "SpecificationProtocol",
    # 2.3 Product & instrument protocols
    "ProductSpecificationProtocol",
    "InstrumentSpecificationProtocol",
    # 2.4 Quotation protocols
    "QuotationSpecificationProtocol",
    "TickSizeProtocol",
    "TickTableProtocol",
    "TickValueProtocol",
    "PriceScaleProtocol",
    "PriceUnitProtocol",
    "PriceBoundsProtocol",
    "SpreadQuotationProtocol",
    "StrikeQuotationProtocol",
    # 2.5 Quantity protocols
    "QuantitySpecificationProtocol",
    "ContractQuantityProtocol",
    "LotSizeProtocol",
    "ContractSizeProtocol",
    "ContractMultiplierProtocol",
    "QuantityProfileProtocol",
    "QuantityToleranceProtocol",
    "TradeSizeProtocol",
    "QuantityIncrementProtocol",
    "MeasurementBasisProtocol",
    "NotionalSpecificationProtocol",
    # 2.6 Delivery protocols
    "DeliverySpecificationProtocol",
    "DeliveryPointProtocol",
    "DeliveryLocationProvider",
    "DeliveryEligibilityProtocol",
    "DeliveryMechanismProtocol",
    "DeliveryPeriodProtocol",
    "DeliveryProfileProtocol",
    "DeliverySubstitutionProtocol",
    "NominationSpecificationProtocol",
    "TitleTransferProtocol",
    "DeliveryDocumentationProtocol",
    # 2.7 Quality & grade protocols
    "CommodityGradeProtocol",
    "QualitySpecificationProtocol",
    "QualityAttributeProtocol",
    "QualityConstraintProtocol",
    "AssaySpecificationProtocol",
    "GradeEligibilityProtocol",
    "GradeSubstitutionProtocol",
    "QualityAdjustmentProtocol",
    "CertificationProtocol",
    "GradeProviderProtocol",
    # 2.8 Settlement protocols
    "SettlementSpecificationProtocol",
    "CashSettlementSpecificationProtocol",
    "PhysicalSettlementSpecificationProtocol",
    "HybridSettlementSpecificationProtocol",
    "SettlementElectionProtocol",
    "SettlementReferenceProtocol",
    "SettlementQuantityProtocol",
    "SettlementCurrencyProtocol",
    "VariationSettlementProtocol",
    "FinalSettlementProtocol",
    "PaymentSpecificationProtocol",
    # 2.9 Lifecycle protocols
    "LifecycleSpecificationProtocol",
    "ListingSpecificationProtocol",
    "ContractCycleProtocol",
    "ExpirySpecificationProtocol",
    "NoticeSpecificationProtocol",
    "PromptSpecificationProtocol",
    "ExerciseSpecificationProtocol",
    "AssignmentSpecificationProtocol",
    "TerminationSpecificationProtocol",
    "LifecycleEventProtocol",
    # 2.10 Trading protocols
    "TradingSpecificationProtocol",
    "TradingVenueProtocol",
    "OrderTypeEligibilityProtocol",
    "TradingSessionProtocol",
    "TradeQuantityEligibilityProtocol",
    "PriceEligibilityProtocol",
    "BlockTradeSpecificationProtocol",
    "PositionLimitSpecificationProtocol",
    "ClearingEligibilityProtocol",
    "TradeabilityProtocol",
    # 2.11 Underlying protocols
    "UnderlyingSpecificationProtocol",
    "CommodityUnderlyingProtocol",
    "FuturesUnderlyingProtocol",
    "BenchmarkUnderlyingProtocol",
    "IndexUnderlyingProtocol",
    "BasketUnderlyingProtocol",
    "SpreadUnderlyingProtocol",
    "UnderlyingSelectionProtocol",
    "UnderlyingResolverProtocol",
    "DependencyGraphProtocol",
    # 2.12 Pricing specification protocols
    "PricingSpecificationProtocol",
    "FixedPricingSpecificationProtocol",
    "FloatingPricingSpecificationProtocol",
    "FormulaPricingSpecificationProtocol",
    "AveragingSpecificationProtocol",
    "PricingPeriodProtocol",
    "DifferentialSpecificationProtocol",
    "EscalationSpecificationProtocol",
    "PricingFallbackProtocol",
    "ProvisionalPricingProtocol",
    # 2.13 Currency, contractual & regulatory protocols
    "CurrencySpecificationProtocol",
    "FXReferenceProtocol",
    "QuantoSpecificationProtocol",
    "ContractualSpecificationProtocol",
    "QuantityOptionalityProtocol",
    "DeliveryOptionalityProtocol",
    "TakeOrPaySpecificationProtocol",
    "SwingSpecificationProtocol",
    "StorageSpecificationProtocol",
    "CapacitySpecificationProtocol",
    "RegulatorySpecificationProtocol",
    "JurisdictionProtocol",
    "EnvironmentalEligibilityProtocol",
    # 3. External specification provider protocols
    "SpecificationProviderProtocol",
    "ProductSpecificationProvider",
    "InstrumentSpecificationProvider",
    "CommodityClassificationProvider",
    "IdentifierMappingProvider",
    "QuotationSpecificationProvider",
    "QuantitySpecificationProvider",
    "GradeSpecificationProvider",
    "SettlementSpecificationProvider",
    "LifecycleSpecificationProvider",
    "TradingSpecificationProvider",
    "UnderlyingSpecificationProvider",
    "RegulatoryMetadataProvider",
    "HistoricalSpecificationProvider",
    "SpecificationSnapshotProvider",
    "BulkSpecificationProvider",
    # 4. Registry, resolution & composition protocols
    "SpecificationRegistryProtocol",
    "SpecificationResolverProtocol",
    "IdentifierResolverProtocol",
    "SpecificationValidatorProtocol",
    "SpecificationComposerProtocol",
    "SpecificationOverrideProtocol",
    "SpecificationVersionResolverProtocol",
    "SpecificationSerialiserProtocol",
    "SpecificationCodecProtocol",
    "SpecificationMigrationProtocol",
    "SpecificationSnapshotProtocol",
    # 5. Commodity & instrument profile protocols
    "CommodityProfileProtocol",
    "InstrumentProfileProtocol",
    "MarketProfileProtocol",
    "PhysicalCommodityProfileProtocol",
    "FinancialInstrumentProfileProtocol",
    "ProfileValidatorProtocol",
    "ProfileProviderProtocol",
    # 7.3 Optional asynchronous provider protocols
    "AsyncProductSpecificationProvider",
    "AsyncInstrumentSpecificationProvider",
    "AsyncBulkSpecificationProvider",
    "AsyncHistoricalSpecificationProvider",
    # Runtime provider validation helpers
    "CAPABILITY_REQUIRED_METHODS",
    "require_provider_capability",
    "validate_provider_interface",
    "validate_returned_specification",
)

T = TypeVar("T")
T_co = TypeVar("T_co", covariant=True)


# ---------------------------------------------------------------------------
# Supporting enums & immutable query/result records
# ---------------------------------------------------------------------------


class ProviderCapability(StrEnum):
    """Capabilities that an external specification provider may advertise (Section 3.2)."""

    PRODUCTS = "products"
    INSTRUMENTS = "instruments"
    IDENTIFIERS = "identifiers"
    CLASSIFICATION = "classification"
    QUOTATION = "quotation"
    QUANTITY = "quantity"
    DELIVERY_LOCATIONS = "delivery_locations"
    GRADES = "grades"
    SETTLEMENT = "settlement"
    LIFECYCLE = "lifecycle"
    TRADING = "trading"
    UNDERLYINGS = "underlyings"
    REGULATORY_METADATA = "regulatory_metadata"
    HISTORICAL_VERSIONS = "historical_versions"
    POINT_IN_TIME = "point_in_time"
    SNAPSHOTS = "snapshots"
    BULK_READ = "bulk_read"
    PAGINATION = "pagination"


class QualityComplianceStatus(StrEnum):
    """Structured outcome of evaluating a quality constraint (Section 2.7)."""

    COMPLIANT = "compliant"
    NON_COMPLIANT = "non_compliant"
    CONDITIONALLY_COMPLIANT = "conditionally_compliant"
    INSUFFICIENT_INFORMATION = "insufficient_information"
    NOT_APPLICABLE = "not_applicable"


class SpecificationComponentType(StrEnum):
    """Named sections composable into a complete product specification."""

    QUOTATION = "quotation"
    QUANTITY = "quantity"
    DELIVERY = "delivery"
    QUALITY = "quality"
    SETTLEMENT = "settlement"
    LIFECYCLE = "lifecycle"
    TRADING = "trading"
    UNDERLYING = "underlying"
    PRICING = "pricing"
    CURRENCY = "currency"
    CONTRACTUAL = "contractual"
    REGULATORY = "regulatory"


@dataclass(frozen=True, slots=True)
class ProductSpecificationQuery:
    """Filter query object for :meth:`ProductSpecificationProvider.list_products`."""

    commodity_id: str | None = None
    venue_id: str | None = None
    instrument_type: InstrumentType | str | None = None
    settlement_method: str | None = None
    version: str | None = None
    effective_date: date | None = None
    as_of: datetime | None = None
    limit: int | None = None
    cursor: str | None = None

    def __post_init__(self) -> None:
        if self.limit is not None and (isinstance(self.limit, bool) or self.limit < 1):
            raise ValueError("limit must be a positive integer")


@dataclass(frozen=True, slots=True)
class SpecificationPage(Generic[T_co]):
    """Immutable paginated result returned by specification providers."""

    items: tuple[T_co, ...]
    total_count: int | None = None
    next_cursor: str | None = None
    has_more: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "items", tuple(self.items))


@dataclass(frozen=True, slots=True)
class BulkSpecificationItem(Generic[T_co]):
    """One requested identifier and its resolved specification or structured error."""

    identifier: str
    specification: T_co | None = None
    error: SpecificationError | None = None

    @property
    def ok(self) -> bool:
        return self.specification is not None and self.error is None


@dataclass(frozen=True, slots=True)
class BulkSpecificationResult(Generic[T_co]):
    """Structured result for batch provider queries supporting partial failures."""

    items: tuple[BulkSpecificationItem[T_co], ...]
    provider_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "items", tuple(self.items))

    @property
    def succeeded(self) -> tuple[BulkSpecificationItem[T_co], ...]:
        return tuple(item for item in self.items if item.ok)

    @property
    def failed(self) -> tuple[BulkSpecificationItem[T_co], ...]:
        return tuple(item for item in self.items if not item.ok)

    @property
    def is_complete(self) -> bool:
        return len(self.failed) == 0

    def by_id(self) -> dict[str, BulkSpecificationItem[T_co]]:
        return {item.identifier: item for item in self.items}


@dataclass(frozen=True, slots=True)
class BulkSpecificationResolution:
    """Batch resolution output associating resolved specifications and structured failures."""

    resolutions: tuple[SpecificationResolution, ...] = ()
    errors: tuple[SpecificationError, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "resolutions", tuple(self.resolutions))
        object.__setattr__(self, "errors", tuple(self.errors))

    @property
    def is_complete(self) -> bool:
        return len(self.errors) == 0


@dataclass(frozen=True, slots=True)
class SpecificationSnapshotMetadata:
    """Lightweight metadata describing an immutable provider snapshot."""

    snapshot_id: str
    created_at: datetime
    provider_id: str
    provider_version: str | None = None
    specification_count: int = 0
    fingerprint: str = ""


@dataclass(frozen=True, slots=True)
class SpecificationComponents:
    """Container of specification sections supplied to a composer."""

    quotation: Any = None
    quantity: Any = None
    delivery: Any = None
    quality: Any = None
    settlement: Any = None
    lifecycle: Any = None
    trading: Any = None
    underlying: Any = None
    pricing: Any = None
    currency: Any = None
    contractual: Any = None
    regulatory: Any = None

    def present_components(self) -> frozenset[SpecificationComponentType]:
        present: set[SpecificationComponentType] = set()
        for comp in SpecificationComponentType:
            if getattr(self, comp.value) is not None:
                present.add(comp)
        return frozenset(present)


@dataclass(frozen=True, slots=True)
class QuantityResolutionContext:
    """Context supplied when resolving fixed, rate-based, or variable contract quantities."""

    contracts: Decimal = Decimal("1")
    delivery_period: DeliveryPeriod | DateRange | None = None
    start_date: date | None = None
    end_date_exclusive: date | None = None
    timezone: str | None = None
    load_profile: str | None = None
    calendar_id: str | None = None
    external_inputs: Mapping[str, Decimal] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class TradingSpecificationContext:
    """Context supplied when checking instrument tradeability, price grids, or order quantities."""

    as_of: datetime | None = None
    effective_date: date | None = None
    venue_id: str | None = None
    order_type: str | None = None
    closing_only: bool = False
    reference_price: Decimal | None = None


@dataclass(frozen=True, slots=True)
class QualityMeasurement:
    """Measured commodity quality attribute for constraint evaluation."""

    attribute_id: str
    value: Decimal | str | None
    unit: str | None = None
    measurement_basis: str | None = None
    certificate_id: str | None = None


@dataclass(frozen=True, slots=True)
class QualityValidationResult:
    """Structured outcome from evaluating a :class:`QualityConstraintProtocol`."""

    status: QualityComplianceStatus
    attribute_id: str
    message: str = ""
    adjustment: Decimal | None = None
    adjustment_unit: str | None = None

    @property
    def is_compliant(self) -> bool:
        return self.status in (
            QualityComplianceStatus.COMPLIANT,
            QualityComplianceStatus.CONDITIONALLY_COMPLIANT,
            QualityComplianceStatus.NOT_APPLICABLE,
        )


@dataclass(frozen=True, slots=True)
class ResolvedUnderlying:
    """Resolved underlying identity preserving temporal and version constraints."""

    underlying_id: str
    underlying_type: str
    version: str | None = None
    effective_date: date | None = None
    as_of: datetime | None = None
    price_unit: str | None = None
    currency: str | None = None


@dataclass(frozen=True, slots=True)
class SettlementInputRequirement:
    """Declarative input required to compute a settlement obligation."""

    input_name: str
    required: bool = True
    description: str = ""


@dataclass(frozen=True, slots=True)
class PricingInputRequirement:
    """Declarative input required to construct a contractual price."""

    input_name: str
    required: bool = True
    unit: str | None = None
    description: str = ""


@dataclass(frozen=True, slots=True)
class CalendarReference:
    """Versioned reference to a Core Calendar definition."""

    calendar_id: str
    version: str | None = None
    role: str | None = None


@dataclass(frozen=True, slots=True)
class CalendarRuleReference:
    """Reference to a Calendar lifecycle rule (expiry, notice, delivery, or listing)."""

    rule_id: str
    calendar_id: str | None = None
    version: str | None = None


# ---------------------------------------------------------------------------
# 2.2 Base specification protocols
# ---------------------------------------------------------------------------


@runtime_checkable
class IdentifiableSpecification(Protocol):
    """Canonical identity capability for any specification object."""

    @property
    def specification_id(self) -> str: ...


@runtime_checkable
class VersionedSpecification(Protocol):
    """Version identity capability."""

    @property
    def version(self) -> str: ...


@runtime_checkable
class EffectiveDatedSpecification(Protocol):
    """Temporal effective-date applicability capability (half-open ``[effective_from, effective_to)``)."""

    @property
    def effective_from(self) -> date | None: ...

    @property
    def effective_to(self) -> date | None: ...


@runtime_checkable
class ValidatableSpecification(Protocol):
    """Structural and contextual self-validation capability."""

    def validate(self, context: SpecificationContext | None = None) -> None: ...


@runtime_checkable
class SerialisableSpecification(Protocol):
    """Portable dictionary representation capability."""

    def to_dict(self) -> dict[str, object]: ...


@runtime_checkable
class FingerprintableSpecification(Protocol):
    """Deterministic SHA-256 content identity capability."""

    def fingerprint(self) -> str: ...


@runtime_checkable
class ContextualSpecification(Protocol):
    """Context-dependent applicability capability."""

    def is_applicable(self, context: SpecificationContext) -> bool: ...


class ComposableSpecification(Protocol):
    """Composition capability with compatible definitions."""

    def compose_with(self, other: Any) -> Any: ...


@runtime_checkable
class OverridableSpecification(Protocol):
    """Controlled immutable override capability."""

    def with_override(self, override: SpecificationOverride) -> Any: ...


@runtime_checkable
class DependencyAwareSpecification(Protocol):
    """External dependency declaration capability."""

    def get_dependencies(self) -> tuple[SpecificationReference, ...]: ...


@runtime_checkable
class SpecificationProtocol(
    IdentifiableSpecification,
    VersionedSpecification,
    EffectiveDatedSpecification,
    ValidatableSpecification,
    FingerprintableSpecification,
    DependencyAwareSpecification,
    Protocol,
):
    """Combined core structural interface for instrument specifications."""


# ---------------------------------------------------------------------------
# 2.3 Product and instrument specification protocols
# ---------------------------------------------------------------------------


@runtime_checkable
class ProductSpecificationProtocol(SpecificationProtocol, Protocol):
    """Reusable product-level specification interface consumed by instrument classes."""

    @property
    def product_id(self) -> str: ...

    @property
    def commodity_id(self) -> str: ...

    @property
    def instrument_type(self) -> InstrumentType: ...

    @property
    def quotation(self) -> Any: ...

    @property
    def quantity(self) -> Any: ...

    @property
    def settlement(self) -> Any: ...

    @property
    def lifecycle(self) -> Any: ...


@runtime_checkable
class InstrumentSpecificationProtocol(SpecificationProtocol, Protocol):
    """Specific contractual series or instrument instance specification interface."""

    @property
    def instrument_id(self) -> str: ...

    @property
    def product_id(self) -> str: ...

    @property
    def product_version(self) -> str: ...

    @property
    def maturity(self) -> date | None: ...

    @property
    def product_specification(self) -> ProductSpecificationProtocol: ...


# ---------------------------------------------------------------------------
# 2.4 Quotation protocols
# ---------------------------------------------------------------------------


class QuotationSpecificationProtocol(Protocol):
    """Complete quotation attributes interface."""

    @property
    def currency(self) -> str: ...

    @property
    def price_unit(self) -> str: ...


@runtime_checkable
class TickSizeProtocol(Protocol):
    """Applicable price increment and tick-grid validation interface."""

    def get_tick_size(
        self,
        price: Decimal,
        *,
        context: SpecificationContext | None = None,
    ) -> Decimal: ...

    def is_valid_price(
        self,
        price: Decimal,
        *,
        context: SpecificationContext | None = None,
    ) -> bool: ...


class TickTableProtocol(TickSizeProtocol, Protocol):
    """Variable/price-band tick table interface."""

    def list_bands(self) -> tuple[Any, ...]: ...


class TickValueProtocol(Protocol):
    """Contractual monetary exposure per minimum price increment."""

    def calculate_tick_value(
        self,
        *,
        price: Decimal | None = None,
        context: QuantityResolutionContext | None = None,
    ) -> Decimal: ...


class PriceScaleProtocol(Protocol):
    """Display and major-unit normalised price relationship."""

    @property
    def minor_unit_factor(self) -> Decimal: ...

    def normalise(self, quoted_price: Decimal) -> Decimal: ...

    def denormalise(self, major_price: Decimal) -> Decimal: ...


class PriceUnitProtocol(Protocol):
    """Quotation dimensional unit metadata."""

    @property
    def price_unit(self) -> str: ...

    @property
    def currency(self) -> str: ...

    @property
    def denominator_unit(self) -> str: ...


class PriceBoundsProtocol(Protocol):
    """Permitted quotation price range (including explicit negative-price rules)."""

    @property
    def negative_prices_permitted(self) -> bool: ...

    def is_within_bounds(self, price: Decimal) -> bool: ...


class SpreadQuotationProtocol(Protocol):
    """Multi-leg spread quotation basis, leg signs, and ratios."""

    @property
    def spread_type(self) -> str: ...

    @property
    def leg_ratios(self) -> tuple[Decimal, ...]: ...


class StrikeQuotationProtocol(Protocol):
    """Option strike quotation grid and increment representation."""

    @property
    def strike_currency(self) -> str: ...

    @property
    def strike_increment(self) -> Decimal | None: ...


# ---------------------------------------------------------------------------
# 2.5 Quantity protocols
# ---------------------------------------------------------------------------


class QuantitySpecificationProtocol(Protocol):
    """General contractual quantity specification interface."""

    @property
    def lot_size(self) -> Any: ...


@runtime_checkable
class ContractQuantityProtocol(Protocol):
    """Resolves fixed, rate-based, or variable contract quantity as a unit-aware Quantity."""

    @property
    def quantity_type(self) -> QuantityType: ...

    def resolve_quantity(
        self,
        context: QuantityResolutionContext,
    ) -> Quantity: ...


class LotSizeProtocol(Protocol):
    """Quantity represented by a single contract lot."""

    @property
    def unit(self) -> str | None: ...

    def resolve_lot_quantity(
        self,
        context: QuantityResolutionContext | None = None,
    ) -> Quantity: ...


class ContractSizeProtocol(Protocol):
    """Economic contractual quantity across lots per contract."""

    @property
    def lots_per_contract(self) -> Decimal: ...


class ContractMultiplierProtocol(Protocol):
    """Price-to-exposure contract multiplier interface."""

    @property
    def value(self) -> Decimal: ...


class QuantityProfileProtocol(Protocol):
    """Time-dependent physical delivery quantity profile."""

    @property
    def profile_type(self) -> str: ...

    def total_quantity(self, context: QuantityResolutionContext) -> Quantity: ...


class QuantityToleranceProtocol(Protocol):
    """Contractual delivered quantity tolerance limits."""

    def is_within_tolerance(
        self,
        contracted: Decimal,
        delivered: Decimal,
    ) -> bool: ...


class TradeSizeProtocol(Protocol):
    """Permitted minimum, maximum, and whole/fractional lot trading sizes."""

    @property
    def minimum(self) -> Decimal: ...

    @property
    def increment(self) -> Decimal: ...

    def is_valid_trade_size(self, size: Decimal) -> bool: ...


class QuantityIncrementProtocol(Protocol):
    """Permitted quantity step increment."""

    @property
    def increment(self) -> Decimal: ...

    def is_valid_increment(self, quantity: Decimal) -> bool: ...


class MeasurementBasisProtocol(Protocol):
    """Commercial measurement basis (gross, net, dry, wet, standard conditions)."""

    @property
    def basis(self) -> str: ...


class NotionalSpecificationProtocol(Protocol):
    """Reference notional inputs (distinct from market-price valuation)."""

    @property
    def notional_currency(self) -> str: ...


# ---------------------------------------------------------------------------
# 2.6 Delivery protocols
# ---------------------------------------------------------------------------


class DeliverySpecificationProtocol(Protocol):
    """Complete physical delivery specification interface."""

    @property
    def mechanism(self) -> Any: ...


@runtime_checkable
class DeliveryPointProtocol(Protocol):
    """Physical facility, virtual hub, or registry delivery point."""

    @property
    def location_id(self) -> str: ...

    @property
    def is_virtual(self) -> bool: ...


@runtime_checkable
class DeliveryEligibilityProtocol(Protocol):
    """Contractual delivery location eligibility checks."""

    def is_eligible_location(
        self,
        location_id: str,
        *,
        context: SpecificationContext,
    ) -> bool: ...

    def get_eligible_locations(
        self,
        *,
        context: SpecificationContext,
    ) -> tuple[str, ...]: ...


class DeliveryMechanismProtocol(Protocol):
    """Physical commodity entitlement transfer mechanism."""

    @property
    def mechanism_type(self) -> str: ...


class DeliveryPeriodProtocol(Protocol):
    """Contractual delivery period reference (dates generated by Calendar)."""

    @property
    def delivery_calendar_id(self) -> str | None: ...


class DeliveryProfileProtocol(Protocol):
    """Applicable physical delivery shape (baseload, peak, shaped, swing)."""

    @property
    def profile_id(self) -> str: ...


class DeliverySubstitutionProtocol(Protocol):
    """Permitted alternative delivery location/mechanism rules."""

    def is_permitted_substitution(
        self,
        proposed_location_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> bool: ...


class NominationSpecificationProtocol(Protocol):
    """Required physical delivery nomination parameters."""

    @property
    def nomination_calendar_id(self) -> str | None: ...


class TitleTransferProtocol(Protocol):
    """Contractual ownership/title transfer convention reference."""

    @property
    def trigger(self) -> str: ...


class DeliveryDocumentationProtocol(Protocol):
    """Required physical delivery document categories."""

    @property
    def required_documents(self) -> tuple[str, ...]: ...


# ---------------------------------------------------------------------------
# 2.7 Quality and grade protocols
# ---------------------------------------------------------------------------


class CommodityGradeProtocol(Protocol):
    """Commodity grade definition interface."""

    @property
    def grade_id(self) -> str: ...

    @property
    def commodity_id(self) -> str: ...


class QualitySpecificationProtocol(Protocol):
    """Applicable physical quality specification interface."""

    @property
    def grade(self) -> Any: ...


class QualityAttributeProtocol(Protocol):
    """Individual measured quality characteristic."""

    @property
    def attribute_id(self) -> str: ...

    @property
    def measurement_unit(self) -> str: ...


@runtime_checkable
class QualityConstraintProtocol(Protocol):
    """Evaluates a quality measurement into a structured compliance result."""

    def evaluate(
        self,
        measurement: QualityMeasurement,
        *,
        context: SpecificationContext | None = None,
    ) -> QualityValidationResult: ...


class AssaySpecificationProtocol(Protocol):
    """Assay sampling and analysis requirements."""

    @property
    def required_attributes(self) -> tuple[str, ...]: ...


class GradeEligibilityProtocol(Protocol):
    """Permitted deliverable commodity grades."""

    def is_eligible_grade(
        self,
        grade_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> bool: ...

    def get_eligible_grades(
        self,
        *,
        context: SpecificationContext | None = None,
    ) -> tuple[str, ...]: ...


class GradeSubstitutionProtocol(Protocol):
    """Permitted alternative deliverable grade rules."""

    def is_permitted_grade_substitution(
        self,
        proposed_grade_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> bool: ...


class QualityAdjustmentProtocol(Protocol):
    """References contractual quality premium/penalty rules."""

    @property
    def adjustment_convention_id(self) -> str | None: ...


class CertificationProtocol(Protocol):
    """Documentary certification or sustainability eligibility requirements."""

    @property
    def scheme_id(self) -> str: ...


@runtime_checkable
class GradeProviderProtocol(Protocol):
    """External provider interface supplying commodity grade catalogues."""

    @property
    def provider_id(self) -> str: ...

    def get_grade(
        self,
        grade_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> CommodityGradeProtocol: ...

    def list_grades(
        self,
        *,
        commodity_id: str | None = None,
    ) -> tuple[str, ...]: ...


# ---------------------------------------------------------------------------
# 2.8 Settlement protocols
# ---------------------------------------------------------------------------


@runtime_checkable
class SettlementSpecificationProtocol(Protocol):
    """Declarative settlement mechanism, convention references, and outcomes."""

    @property
    def settlement_method(self) -> SettlementMethod | str: ...

    def get_convention_references(self) -> tuple[ConventionReference, ...]: ...

    def get_required_inputs(self) -> tuple[SettlementInputRequirement, ...]: ...

    def get_supported_outcomes(self) -> tuple[str, ...]: ...


class CashSettlementSpecificationProtocol(SettlementSpecificationProtocol, Protocol):
    """Monetary settlement specification attributes."""

    @property
    def settlement_currency(self) -> str: ...


class PhysicalSettlementSpecificationProtocol(SettlementSpecificationProtocol, Protocol):
    """Physical delivery settlement specification attributes."""

    @property
    def delivery_mechanism(self) -> str: ...


class HybridSettlementSpecificationProtocol(SettlementSpecificationProtocol, Protocol):
    """Hybrid cash-and-physical multi-obligation settlement attributes."""

    @property
    def component_methods(self) -> tuple[str, ...]: ...


class SettlementElectionProtocol(Protocol):
    """Conditional contractual settlement method election rules."""

    @property
    def eligible_methods(self) -> tuple[str, ...]: ...


class SettlementReferenceProtocol(Protocol):
    """Benchmark or exchange settlement price reference."""

    @property
    def reference_id(self) -> str: ...


class SettlementQuantityProtocol(Protocol):
    """Settlement quantity basis (nominal, delivered, accepted, metered)."""

    @property
    def quantity_basis(self) -> str: ...


class SettlementCurrencyProtocol(Protocol):
    """Applicable settlement currency denomination and FX reference."""

    @property
    def settlement_currency(self) -> str: ...

    @property
    def fx_reference_id(self) -> str | None: ...


class VariationSettlementProtocol(Protocol):
    """Interim mark-to-market / daily variation settlement attributes."""

    @property
    def variation_convention_id(self) -> str | None: ...


class FinalSettlementProtocol(Protocol):
    """Final instrument discharge outcome."""

    @property
    def final_convention_id(self) -> str | None: ...


class PaymentSpecificationProtocol(Protocol):
    """Commercial payment convention references (dates resolved by Calendar)."""

    @property
    def payment_convention_id(self) -> str | None: ...


# ---------------------------------------------------------------------------
# 2.9 Lifecycle protocols
# ---------------------------------------------------------------------------


@runtime_checkable
class LifecycleSpecificationProtocol(Protocol):
    """Complete declarative lifecycle references (dates calculated by Calendar)."""

    def get_required_events(self) -> tuple[str, ...]: ...

    def get_calendar_references(self) -> tuple[CalendarReference, ...]: ...

    def get_rule_references(self) -> tuple[CalendarRuleReference, ...]: ...


class ListingSpecificationProtocol(Protocol):
    """Applicable exchange/venue listing cycle rules."""

    @property
    def listing_calendar_id(self) -> str | None: ...


class ContractCycleProtocol(Protocol):
    """Contract series generation reference."""

    @property
    def cycle_id(self) -> str: ...


class ExpirySpecificationProtocol(Protocol):
    """Contract expiry convention reference."""

    @property
    def expiry_rule_id(self) -> str: ...


class NoticeSpecificationProtocol(Protocol):
    """First/last notice period reference."""

    @property
    def notice_rule_id(self) -> str | None: ...


class PromptSpecificationProtocol(Protocol):
    """Prompt-date / prompt-code convention reference."""

    @property
    def prompt_style(self) -> str: ...


class ExerciseSpecificationProtocol(Protocol):
    """Option exercise style and method terms."""

    @property
    def exercise_style(self) -> str: ...


class AssignmentSpecificationProtocol(Protocol):
    """Option assignment outcome declaration."""

    @property
    def assignment_method(self) -> str: ...


class TerminationSpecificationProtocol(Protocol):
    """Contractual maturity and early termination rules."""

    @property
    def early_termination_permitted(self) -> bool: ...


class LifecycleEventProtocol(Protocol):
    """Single declared lifecycle event reference."""

    @property
    def event_type(self) -> str: ...


# ---------------------------------------------------------------------------
# 2.10 Trading protocols
# ---------------------------------------------------------------------------


class TradingSpecificationProtocol(Protocol):
    """Complete trading venue, session, order, and restriction specification."""

    @property
    def venue_id(self) -> str | None: ...


class TradingVenueProtocol(Protocol):
    """Trading venue attributes (MIC, segment, market type)."""

    @property
    def venue_id(self) -> str: ...


class OrderTypeEligibilityProtocol(Protocol):
    """Supported order types for an instrument."""

    def is_supported_order_type(self, order_type: str) -> bool: ...


class TradingSessionProtocol(Protocol):
    """Applicable trading session calendar reference."""

    @property
    def trading_calendar_id(self) -> str: ...


class TradeQuantityEligibilityProtocol(Protocol):
    """Validates order quantity against specification rules."""

    def validate_trade_quantity(
        self,
        quantity: Decimal,
        *,
        context: TradingSpecificationContext,
    ) -> None: ...


class PriceEligibilityProtocol(Protocol):
    """Validates quoted price against tick grid and price bounds."""

    def validate_trade_price(
        self,
        price: Decimal,
        *,
        context: TradingSpecificationContext,
    ) -> None: ...


class BlockTradeSpecificationProtocol(Protocol):
    """Block-trade eligibility and minimum threshold attributes."""

    @property
    def minimum_block_size(self) -> Decimal | None: ...


class PositionLimitSpecificationProtocol(Protocol):
    """Applicable external position-limit regime reference."""

    @property
    def regime_id(self) -> str: ...


class ClearingEligibilityProtocol(Protocol):
    """Clearing-house eligibility attributes."""

    @property
    def clearing_house_id(self) -> str | None: ...


@runtime_checkable
class TradeabilityProtocol(
    TradeQuantityEligibilityProtocol,
    PriceEligibilityProtocol,
    Protocol,
):
    """Instrument-level trading eligibility contract (not live order routing)."""

    def is_tradeable(
        self,
        *,
        context: TradingSpecificationContext,
    ) -> bool: ...


# ---------------------------------------------------------------------------
# 2.11 Underlying protocols
# ---------------------------------------------------------------------------


class UnderlyingSpecificationProtocol(Protocol):
    """General underlying specification interface."""

    @property
    def underlying_type(self) -> str: ...


class CommodityUnderlyingProtocol(UnderlyingSpecificationProtocol, Protocol):
    """Physical commodity underlying reference."""

    @property
    def commodity_id(self) -> str: ...


class FuturesUnderlyingProtocol(UnderlyingSpecificationProtocol, Protocol):
    """Futures product or contract-series underlying reference."""

    @property
    def futures_product_id(self) -> str: ...


class BenchmarkUnderlyingProtocol(UnderlyingSpecificationProtocol, Protocol):
    """External PRA or benchmark series underlying reference."""

    @property
    def benchmark_id(self) -> str: ...


class IndexUnderlyingProtocol(UnderlyingSpecificationProtocol, Protocol):
    """Commodity index underlying reference."""

    @property
    def index_id(self) -> str: ...


class BasketUnderlyingProtocol(UnderlyingSpecificationProtocol, Protocol):
    """Weighted multi-component basket underlying reference."""

    @property
    def components(self) -> tuple[Any, ...]: ...


class SpreadUnderlyingProtocol(UnderlyingSpecificationProtocol, Protocol):
    """Signed multi-leg spread underlying reference."""

    @property
    def legs(self) -> tuple[Any, ...]: ...


class UnderlyingSelectionProtocol(Protocol):
    """Contextual selection of active underlying (e.g., effective-dated rolls)."""

    def select_underlying(
        self,
        *,
        context: SpecificationContext,
    ) -> Any: ...


@runtime_checkable
class UnderlyingResolverProtocol(Protocol):
    """Resolves an underlying reference preserving effective-date and knowledge-time constraints."""

    def resolve_underlying(
        self,
        reference: Any,
        *,
        context: SpecificationContext,
    ) -> ResolvedUnderlying: ...


class DependencyGraphProtocol(Protocol):
    """Exposes underlying dependency edges for cycle detection."""

    def get_underlying_dependencies(self) -> tuple[SpecificationReference, ...]: ...


# ---------------------------------------------------------------------------
# 2.12 Pricing specification protocols (contractual only — no fair-value methods)
# ---------------------------------------------------------------------------


@runtime_checkable
class PricingSpecificationProtocol(Protocol):
    """Contractual pricing mechanism declaration (excludes fair-value valuation)."""

    @property
    def pricing_type(self) -> PriceType: ...

    def get_required_references(self) -> tuple[Any, ...]: ...

    def get_required_inputs(self) -> tuple[PricingInputRequirement, ...]: ...


class FixedPricingSpecificationProtocol(PricingSpecificationProtocol, Protocol):
    """Fixed-price contract representation (amount lives on trade instances)."""

    @property
    def currency(self) -> str: ...

    @property
    def price_unit(self) -> str: ...


class FloatingPricingSpecificationProtocol(PricingSpecificationProtocol, Protocol):
    """Floating external benchmark reference attributes."""

    @property
    def benchmark_id(self) -> str: ...


class FormulaPricingSpecificationProtocol(PricingSpecificationProtocol, Protocol):
    """Registered contractual formula reference."""

    @property
    def formula_id(self) -> str: ...


class AveragingSpecificationProtocol(Protocol):
    """Contractual averaging method and weighting specification."""

    @property
    def averaging_method(self) -> str: ...


class PricingPeriodProtocol(Protocol):
    """Pricing observation window anchor (dates computed by Calendar)."""

    @property
    def anchor(self) -> str: ...

    @property
    def calendar_id(self) -> str | None: ...


class DifferentialSpecificationProtocol(Protocol):
    """Contractual premium or discount adjustment specification."""

    @property
    def differential_type(self) -> str: ...


class EscalationSpecificationProtocol(Protocol):
    """Contractual index escalation parameters."""

    @property
    def index_id(self) -> str: ...


class PricingFallbackProtocol(Protocol):
    """Authorised fallback benchmark or carry-forward policy."""

    @property
    def fallback_action(self) -> str: ...


class ProvisionalPricingProtocol(Protocol):
    """Preliminary and final true-up pricing input specification."""

    @property
    def provisional_reference_id(self) -> str: ...

    @property
    def final_reference_id(self) -> str: ...


# ---------------------------------------------------------------------------
# 2.13 Currency, contractual and regulatory protocols
# ---------------------------------------------------------------------------


class CurrencySpecificationProtocol(Protocol):
    """Instrument currency roles (quotation, settlement, clearing, payment, premium)."""

    @property
    def quotation_currency(self) -> str: ...

    @property
    def settlement_currency(self) -> str: ...


class FXReferenceProtocol(Protocol):
    """External FX benchmark reference for cross-currency conversion."""

    @property
    def fx_reference_id(self) -> str: ...


class QuantoSpecificationProtocol(Protocol):
    """Contractual quanto fixed-FX or adjusted settlement attributes."""

    @property
    def quanto_currency(self) -> str: ...


class ContractualSpecificationProtocol(Protocol):
    """Declarative commercial terms for physical and OTC commodity contracts."""

    @property
    def incoterm(self) -> str | None: ...


class QuantityOptionalityProtocol(Protocol):
    """Permitted contractual quantity variation rights."""

    @property
    def option_holder(self) -> str: ...


class DeliveryOptionalityProtocol(Protocol):
    """Permitted alternative delivery locations or periods."""

    @property
    def option_holder(self) -> str: ...


class TakeOrPaySpecificationProtocol(Protocol):
    """Contractual minimum take-or-pay obligations."""

    @property
    def minimum_quantity(self) -> Decimal: ...


class SwingSpecificationProtocol(Protocol):
    """Flexible energy delivery swing parameters (declarative, no optimisation)."""

    @property
    def min_daily_quantity(self) -> Decimal | None: ...

    @property
    def max_daily_quantity(self) -> Decimal | None: ...


class StorageSpecificationProtocol(Protocol):
    """Physical storage capacity, injection, and withdrawal bounds."""

    @property
    def working_capacity(self) -> Decimal: ...


class CapacitySpecificationProtocol(Protocol):
    """Pipeline/transmission capacity limits and availability terms."""

    @property
    def capacity_unit(self) -> str: ...


class RegulatorySpecificationProtocol(Protocol):
    """Externally supplied regulatory classification metadata."""

    @property
    def jurisdictions(self) -> tuple[str, ...]: ...


class JurisdictionProtocol(Protocol):
    """Relevant regulatory jurisdiction identifier."""

    @property
    def jurisdiction_code(self) -> str: ...


class EnvironmentalEligibilityProtocol(Protocol):
    """Environmental certificate/allowance scheme eligibility."""

    @property
    def scheme_id(self) -> str: ...

    @property
    def eligible_vintages(self) -> tuple[int, ...]: ...


# ---------------------------------------------------------------------------
# 3. External specification provider protocols (capability-specific)
# ---------------------------------------------------------------------------


@runtime_checkable
class SpecificationProviderProtocol(Protocol):
    """Common identity and capability advertisement for any external provider (Section 3.2)."""

    @property
    def provider_id(self) -> str: ...

    @property
    def provider_version(self) -> str | None: ...

    def get_capabilities(self) -> frozenset[ProviderCapability]: ...


@runtime_checkable
class ProductSpecificationProvider(SpecificationProviderProtocol, Protocol):
    """Supplies reusable product-level specifications (Section 3.3)."""

    def get_product(
        self,
        product_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> ProductSpecificationProtocol: ...

    def contains_product(
        self,
        product_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> bool: ...

    def list_products(
        self,
        *,
        query: ProductSpecificationQuery | None = None,
    ) -> SpecificationPage[ProductSpecificationProtocol]: ...


@runtime_checkable
class InstrumentSpecificationProvider(SpecificationProviderProtocol, Protocol):
    """Supplies individual instrument-series specifications."""

    def get_instrument(
        self,
        instrument_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> InstrumentSpecificationProtocol | ProductSpecificationProtocol: ...

    def contains_instrument(
        self,
        instrument_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> bool: ...

    def list_instruments(
        self,
        *,
        product_id: str | None = None,
        context: SpecificationContext | None = None,
    ) -> SpecificationPage[Any]: ...


@runtime_checkable
class CommodityClassificationProvider(SpecificationProviderProtocol, Protocol):
    """Supplies external commodity classification taxonomy definitions."""

    def get_commodity_classification(self, commodity_id: str) -> Any: ...

    def list_commodities(self) -> tuple[str, ...]: ...


@runtime_checkable
class IdentifierMappingProvider(SpecificationProviderProtocol, Protocol):
    """Supplies external vendor/exchange identifier mappings."""

    def map_identifier(
        self,
        identifier: str,
        *,
        scheme: str | None = None,
        namespace: str | None = None,
    ) -> str: ...


@runtime_checkable
class QuotationSpecificationProvider(SpecificationProviderProtocol, Protocol):
    """Supplies quotation and tick-table definitions."""

    def get_quotation(
        self,
        product_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> QuotationSpecificationProtocol: ...


@runtime_checkable
class QuantitySpecificationProvider(SpecificationProviderProtocol, Protocol):
    """Supplies lot-size and contractual quantity definitions."""

    def get_quantity(
        self,
        product_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> QuantitySpecificationProtocol: ...


@runtime_checkable
class DeliveryLocationProvider(SpecificationProviderProtocol, Protocol):
    """Supplies approved delivery points, hubs, warehouses, or registries."""

    def get_location(
        self,
        location_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> DeliveryPointProtocol: ...

    def list_locations(
        self,
        *,
        commodity_id: str | None = None,
    ) -> tuple[str, ...]: ...


@runtime_checkable
class GradeSpecificationProvider(SpecificationProviderProtocol, Protocol):
    """Supplies deliverable commodity grade and quality definitions."""

    def get_grade(
        self,
        grade_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> CommodityGradeProtocol: ...

    def list_grades(
        self,
        *,
        commodity_id: str | None = None,
    ) -> tuple[str, ...]: ...


@runtime_checkable
class SettlementSpecificationProvider(SpecificationProviderProtocol, Protocol):
    """Supplies settlement convention and reference attributes."""

    def get_settlement(
        self,
        product_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> SettlementSpecificationProtocol: ...


@runtime_checkable
class LifecycleSpecificationProvider(SpecificationProviderProtocol, Protocol):
    """Supplies contract lifecycle and listing cycle references."""

    def get_lifecycle(
        self,
        product_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> LifecycleSpecificationProtocol: ...


@runtime_checkable
class TradingSpecificationProvider(SpecificationProviderProtocol, Protocol):
    """Supplies trading venue, session, and order restriction specifications."""

    def get_trading(
        self,
        product_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> TradingSpecificationProtocol: ...


@runtime_checkable
class UnderlyingSpecificationProvider(SpecificationProviderProtocol, Protocol):
    """Supplies underlying commodity, futures, benchmark, or basket definitions."""

    def get_underlying(
        self,
        product_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> UnderlyingSpecificationProtocol: ...


@runtime_checkable
class RegulatoryMetadataProvider(SpecificationProviderProtocol, Protocol):
    """Supplies externally maintained regulatory classification metadata."""

    def get_regulatory_metadata(
        self,
        product_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> Mapping[str, object]: ...


@runtime_checkable
class HistoricalSpecificationProvider(Protocol):
    """Point-in-time and effective-dated historical specification access (Section 3.4)."""

    def get_product_as_of(
        self,
        product_id: str,
        *,
        effective_date: date,
        as_of: datetime,
    ) -> ProductSpecificationProtocol: ...

    def list_product_versions(
        self,
        product_id: str,
    ) -> tuple[SpecificationVersion | str, ...]: ...


@runtime_checkable
class SpecificationSnapshotProvider(Protocol):
    """Immutable fingerprinted snapshot creation and retrieval (Section 3.6)."""

    def create_snapshot(
        self,
        *,
        context: SpecificationContext | None = None,
    ) -> SpecificationSnapshot: ...

    def get_snapshot(
        self,
        snapshot_id: str,
    ) -> SpecificationSnapshot: ...

    def list_snapshots(self) -> tuple[SpecificationSnapshotMetadata, ...]: ...


@runtime_checkable
class BulkSpecificationProvider(Protocol):
    """Batch specification acquisition with structured per-item failure reporting (Section 3.5)."""

    def get_products(
        self,
        product_ids: Sequence[str],
        *,
        context: SpecificationContext | None = None,
    ) -> BulkSpecificationResult[ProductSpecificationProtocol]: ...


# ---------------------------------------------------------------------------
# 4. Registry, resolution, validation, composition, serialisation protocols
# ---------------------------------------------------------------------------


@runtime_checkable
class SpecificationRegistryProtocol(Protocol):
    """Storage, lookup, provider registration, and snapshot interface."""

    def register(self, specification: Any, *, overwrite: bool = False) -> None: ...

    def contains(self, reference: Any) -> bool: ...

    def get(self, reference: Any) -> Any: ...

    def register_provider(self, provider: Any, *, provider_id: str | None = None, priority: int = 0) -> str: ...


@runtime_checkable
class SpecificationResolverProtocol(Protocol):
    """Contextual single and batch specification selection (Section 4.1)."""

    def resolve(
        self,
        reference: SpecificationReference,
        *,
        context: SpecificationContext,
    ) -> SpecificationResolution: ...

    def resolve_many(
        self,
        references: Sequence[SpecificationReference],
        *,
        context: SpecificationContext,
    ) -> BulkSpecificationResolution: ...


@runtime_checkable
class IdentifierResolverProtocol(Protocol):
    """Resolves external symbols/aliases to canonical Commodex identifiers."""

    def resolve_identifier(
        self,
        identifier: str,
        *,
        scheme: str | None = None,
        namespace: str | None = None,
        effective_date: date | None = None,
    ) -> str: ...


@runtime_checkable
class SpecificationValidatorProtocol(Protocol):
    """Structural and contextual specification validation (Section 4.2)."""

    def validate(
        self,
        specification: SpecificationProtocol,
        *,
        context: SpecificationContext | None = None,
    ) -> SpecificationValidationResult: ...


@runtime_checkable
class SpecificationComposerProtocol(Protocol):
    """Composes commodity profile, instrument profile, and components into a validated spec (Section 4.3)."""

    def compose(
        self,
        *,
        commodity_profile: CommodityProfileProtocol,
        instrument_profile: InstrumentProfileProtocol,
        components: SpecificationComponents,
        context: SpecificationContext | None = None,
    ) -> ProductSpecificationProtocol: ...


@runtime_checkable
class SpecificationOverrideProtocol(Protocol):
    """Controlled immutable specification override application."""

    def apply_override(
        self,
        specification: ProductSpecificationProtocol,
        override: SpecificationOverride,
    ) -> ProductSpecificationProtocol: ...


@runtime_checkable
class SpecificationVersionResolverProtocol(Protocol):
    """Resolves effective-dated and point-in-time specification versions."""

    def resolve_version(
        self,
        specification_id: str,
        *,
        effective_date: date,
        as_of: datetime | None = None,
    ) -> ProductSpecificationProtocol: ...


@runtime_checkable
class SpecificationSerialiserProtocol(Protocol):
    """Portable lossless serialisation and deserialisation."""

    def serialise(self, specification: SpecificationProtocol) -> Mapping[str, object]: ...

    def deserialise(self, payload: Mapping[str, object]) -> SpecificationProtocol: ...


@runtime_checkable
class SpecificationCodecProtocol(Protocol):
    """Custom type encoder/decoder codec for specification serialisation."""

    @property
    def type_tag(self) -> str: ...

    def encode(self, value: Any) -> Any: ...

    def decode(self, payload: Any) -> Any: ...


@runtime_checkable
class SpecificationMigrationProtocol(Protocol):
    """Schema version payload migrator."""

    @property
    def source_schema_version(self) -> str: ...

    @property
    def target_schema_version(self) -> str: ...

    def migrate(self, payload: Mapping[str, object]) -> Mapping[str, object]: ...


@runtime_checkable
class SpecificationSnapshotProtocol(Protocol):
    """Immutable, fingerprinted state snapshot of specifications."""

    @property
    def specifications(self) -> tuple[Any, ...]: ...

    def fingerprint(self) -> str: ...


# ---------------------------------------------------------------------------
# 5. Commodity and instrument profile protocols
# ---------------------------------------------------------------------------


@runtime_checkable
class CommodityProfileProtocol(Protocol):
    """Commodity-specific schema, requirements, and validator (Section 5)."""

    @property
    def profile_id(self) -> str: ...

    def supports_commodity(self, commodity_id: str) -> bool: ...

    def get_required_components(
        self,
        instrument_type: InstrumentType,
    ) -> frozenset[SpecificationComponentType]: ...

    def validate(
        self,
        specification: ProductSpecificationProtocol,
    ) -> SpecificationValidationResult: ...


@runtime_checkable
class InstrumentProfileProtocol(Protocol):
    """Instrument-type structural requirements and validator."""

    @property
    def profile_id(self) -> str: ...

    def supports_instrument_type(self, instrument_type: InstrumentType) -> bool: ...

    def get_required_components(self) -> frozenset[SpecificationComponentType]: ...

    def validate(
        self,
        specification: ProductSpecificationProtocol,
    ) -> SpecificationValidationResult: ...


class MarketProfileProtocol(Protocol):
    """Market-segment applicability profile (exchange, OTC, physical)."""

    @property
    def profile_id(self) -> str: ...

    def supports_market(self, market_type: str) -> bool: ...


class PhysicalCommodityProfileProtocol(CommodityProfileProtocol, Protocol):
    """Extended profile interface for physically delivered commodities."""

    def get_supported_delivery_mechanisms(self) -> frozenset[str]: ...


class FinancialInstrumentProfileProtocol(InstrumentProfileProtocol, Protocol):
    """Extended profile interface for cash-settled / financial commodity derivatives."""

    def requires_underlying(self) -> bool: ...


@runtime_checkable
class ProfileValidatorProtocol(Protocol):
    """Standalone custom profile validator."""

    def validate_profile(
        self,
        specification: ProductSpecificationProtocol,
    ) -> SpecificationValidationResult: ...


@runtime_checkable
class ProfileProviderProtocol(Protocol):
    """External provider supplying custom commodity or instrument profiles."""

    @property
    def provider_id(self) -> str: ...

    def get_commodity_profile(self, profile_id: str) -> CommodityProfileProtocol: ...

    def get_instrument_profile(self, profile_id: str) -> InstrumentProfileProtocol: ...


# ---------------------------------------------------------------------------
# 7.3 Optional asynchronous provider protocols (kept separate from sync)
# ---------------------------------------------------------------------------


@runtime_checkable
class AsyncProductSpecificationProvider(SpecificationProviderProtocol, Protocol):
    """Optional asynchronous product specification provider."""

    async def get_product(
        self,
        product_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> ProductSpecificationProtocol: ...

    async def contains_product(
        self,
        product_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> bool: ...

    async def list_products(
        self,
        *,
        query: ProductSpecificationQuery | None = None,
    ) -> SpecificationPage[ProductSpecificationProtocol]: ...


@runtime_checkable
class AsyncInstrumentSpecificationProvider(SpecificationProviderProtocol, Protocol):
    """Optional asynchronous instrument specification provider."""

    async def get_instrument(
        self,
        instrument_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> InstrumentSpecificationProtocol | ProductSpecificationProtocol: ...

    async def list_instruments(
        self,
        *,
        product_id: str | None = None,
        context: SpecificationContext | None = None,
    ) -> SpecificationPage[Any]: ...


@runtime_checkable
class AsyncBulkSpecificationProvider(Protocol):
    """Optional asynchronous batch specification provider."""

    async def get_products(
        self,
        product_ids: Sequence[str],
        *,
        context: SpecificationContext | None = None,
    ) -> BulkSpecificationResult[ProductSpecificationProtocol]: ...


@runtime_checkable
class AsyncHistoricalSpecificationProvider(Protocol):
    """Optional asynchronous point-in-time historical specification provider."""

    async def get_product_as_of(
        self,
        product_id: str,
        *,
        effective_date: date,
        as_of: datetime,
    ) -> ProductSpecificationProtocol: ...

    async def list_product_versions(
        self,
        product_id: str,
    ) -> tuple[SpecificationVersion | str, ...]: ...


# ---------------------------------------------------------------------------
# Runtime provider validation helpers (Section 7.1 & 8.2)
# ---------------------------------------------------------------------------

CAPABILITY_REQUIRED_METHODS: Mapping[ProviderCapability, tuple[str, ...]] = {
    ProviderCapability.PRODUCTS: ("get_product", "contains_product", "list_products"),
    ProviderCapability.INSTRUMENTS: ("get_instrument",),
    ProviderCapability.IDENTIFIERS: ("map_identifier",),
    ProviderCapability.CLASSIFICATION: ("get_commodity_classification", "list_commodities"),
    ProviderCapability.QUOTATION: ("get_quotation",),
    ProviderCapability.QUANTITY: ("get_quantity",),
    ProviderCapability.DELIVERY_LOCATIONS: ("list_locations",),
    ProviderCapability.GRADES: ("list_grades",),
    ProviderCapability.SETTLEMENT: ("get_settlement",),
    ProviderCapability.LIFECYCLE: ("get_lifecycle",),
    ProviderCapability.TRADING: ("get_trading",),
    ProviderCapability.UNDERLYINGS: ("get_underlying",),
    ProviderCapability.REGULATORY_METADATA: ("get_regulatory_metadata",),
    ProviderCapability.HISTORICAL_VERSIONS: ("get_product_as_of", "list_product_versions"),
    ProviderCapability.POINT_IN_TIME: ("get_product_as_of",),
    ProviderCapability.SNAPSHOTS: ("create_snapshot", "get_snapshot", "list_snapshots"),
    ProviderCapability.BULK_READ: ("get_products",),
}


def require_provider_capability(
    provider: Any,
    capability: ProviderCapability,
) -> None:
    """Assert that ``provider`` advertises and implements ``capability``."""
    cap = ProviderCapability(capability)
    provider_id = getattr(provider, "provider_id", type(provider).__name__)
    if not isinstance(provider, SpecificationProviderProtocol):
        raise SpecificationProviderError(
            f"Object {type(provider).__name__!r} does not implement SpecificationProviderProtocol.",
            provider_id=str(provider_id),
        )
    caps = provider.get_capabilities()
    if cap not in caps:
        raise UnsupportedProviderCapabilityError(
            f"Provider {provider.provider_id!r} does not support capability {cap.value!r}.",
            provider_id=provider.provider_id,
            expected=cap.value,
            actual=sorted(c.value for c in caps),
        )
    for method_name in CAPABILITY_REQUIRED_METHODS.get(cap, ()):
        if not callable(getattr(provider, method_name, None)):
            raise UnsupportedProviderCapabilityError(
                f"Provider {provider.provider_id!r} advertises {cap.value!r} but is missing callable {method_name!r}.",
                provider_id=provider.provider_id,
                expected=method_name,
            )


def validate_provider_interface(
    provider: Any,
    *,
    required_capabilities: Iterable[ProviderCapability] = (),
) -> frozenset[ProviderCapability]:
    """Validate that ``provider`` satisfies the provider contract and every advertised capability."""
    if not isinstance(provider, SpecificationProviderProtocol):
        raise SpecificationProviderError(
            f"Provider {type(provider).__name__!r} must implement provider_id, provider_version, and get_capabilities().",
            provider_id=getattr(provider, "provider_id", None),
        )
    pid = provider.provider_id
    if not isinstance(pid, str) or not pid.strip():
        raise SpecificationProviderError(
            "Provider provider_id must be a non-empty string.",
            field_path=("provider_id",),
            actual=pid,
        )
    raw_caps = provider.get_capabilities()
    if not isinstance(raw_caps, (set, frozenset)):
        raise InvalidSpecificationProviderResponseError(
            f"Provider {pid!r} get_capabilities() must return a set or frozenset of ProviderCapability.",
            provider_id=pid,
            expected="frozenset[ProviderCapability]",
            actual=type(raw_caps).__name__,
        )
    caps = frozenset(ProviderCapability(c) for c in raw_caps)
    for cap in caps:
        for method_name in CAPABILITY_REQUIRED_METHODS.get(cap, ()):
            if not callable(getattr(provider, method_name, None)):
                raise UnsupportedProviderCapabilityError(
                    f"Provider {pid!r} advertises {cap.value!r} without callable {method_name!r}.",
                    provider_id=pid,
                    expected=method_name,
                )
    for req in required_capabilities:
        require_provider_capability(provider, req)
    return caps


def validate_returned_specification(
    obj: Any,
    *,
    provider_id: str | None = None,
) -> SpecificationProtocol:
    """Runtime validation ensuring a provider returned an actual valid specification object."""
    if not isinstance(obj, SpecificationProtocol):
        raise InvalidSpecificationProviderResponseError(
            f"Provider {provider_id or 'unknown'!r} returned invalid specification type {type(obj).__name__!r}.",
            provider_id=provider_id,
            expected="SpecificationProtocol",
            actual=type(obj).__name__,
        )
    return obj
