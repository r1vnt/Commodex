"""Reusable spot products, contractual definitions and individual fills."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, ClassVar

from ..base.base import BaseInstrument
from ..base.direction import get_cashflow_direction, get_physical_direction, normalise_trade_direction, reverse_direction
from ..base.enums import InstrumentType
from ..base.terms import PricingTerms
from ..base.types import InstrumentDependency, InstrumentMetadata, InstrumentTerms, InstrumentVersion
from ..cashflows.money import _exact_decimal
from .context import SpotContext
from .generation import SpotGenerationMixin
from .conventions import SpotConvention, SpotConventions
from .delivery import DeliveryRule, SpotDates
from .dependencies import SpotDependencies
from .enums import CommoditySector, ExecutionMethod, PaymentMethod, PriceType, SpotContractType, SpotSector, TradeDirection
from .exceptions import (
    InvalidQuantityTermsError, InvalidPricingTermsError,
    SpotValidationError,
)
from .identifiers import ContractId, InstrumentId, ProductId, TradeId, TransactionId
from .references import CommodityReference, MarketReference, PartyReference, SpecificationReference
from .requirements import SpotRequirements
from .terms import (
    QuantityTerms, SpotDeliveryTerms, SpotPaymentTerms, SpotPricingTerms, SpotSettlementTerms,
    quantity_definition, validate_terms,
)

if TYPE_CHECKING:
    from .resolution import SpotDateResolution


@dataclass(frozen=True, slots=True, kw_only=True)
class _Definition:
    specification: SpecificationReference
    commodity: CommodityReference
    contract_type: SpotContractType
    market_reference: MarketReference | None = None
    sector: SpotSector | None = None
    conventions: SpotConventions | SpotConvention = field(default_factory=SpotConventions)
    metadata: InstrumentMetadata | None = None

    def __post_init__(self):
        for value, expected in (
            (self.specification, SpecificationReference), (self.commodity, CommodityReference),
            (self.conventions, (SpotConventions, SpotConvention)), (self.metadata, (InstrumentMetadata, type(None))),
            (self.market_reference, (MarketReference, type(None))),
        ):
            if not isinstance(value, expected):
                raise SpotValidationError(f"Invalid spot definition field of type {type(value).__name__}")
        object.__setattr__(self, "contract_type", SpotContractType(self.contract_type))
        if self.sector is not None and self.sector != "industrial":
            object.__setattr__(self, "sector", CommoditySector(self.sector))


@dataclass(frozen=True, slots=True, kw_only=True)
class SpotProduct(_Definition):
    """Product conventions and specification identity shared by any number of contracts."""

    product_id: ProductId

    def __post_init__(self):
        _Definition.__post_init__(self)
        object.__setattr__(self, "product_id", ProductId(self.product_id))

    def create_instrument(self, **terms) -> SpotInstrument:
        convention = terms.pop("conventions", self.conventions)
        return SpotInstrument(
            product_id=self.product_id, specification=self.specification, commodity=self.commodity,
            contract_type=self.contract_type, conventions=convention, sector=self.sector,
            market_reference=self.market_reference, **terms,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class SpotInstrument(_Definition, SpotGenerationMixin):
    """Structural implementation of Base's InstrumentProtocol."""

    instrument_type: ClassVar[InstrumentType] = InstrumentType.SPOT
    instrument_id: InstrumentId
    trade_date: date
    dates: SpotDates | None = None
    quantity_terms: QuantityTerms
    pricing_terms: SpotPricingTerms
    delivery_terms: SpotDeliveryTerms
    settlement_terms: SpotSettlementTerms
    payment_terms: SpotPaymentTerms | None = None
    payment_method: PaymentMethod | None = None
    product_id: ProductId | None = None
    contract_id: ContractId | None = None
    requirements: SpotRequirements = field(default_factory=SpotRequirements)
    dependencies: SpotDependencies = field(default_factory=SpotDependencies)
    version: InstrumentVersion = InstrumentVersion("1")
    _terms: InstrumentTerms = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        _Definition.__post_init__(self)
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        for name, cls in (("product_id", ProductId), ("contract_id", ContractId), ("payment_method", PaymentMethod)):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, cls(getattr(self, name)))
        if type(self.version) is int and self.version > 0:
            object.__setattr__(self, "version", str(self.version))
        if not isinstance(self.version, str):
            raise SpotValidationError("Expected a version label or positive integer")
        object.__setattr__(self, "version", InstrumentVersion(self.version))
        if type(self.pricing_terms) is PricingTerms:
            object.__setattr__(self, "pricing_terms", SpotPricingTerms.from_dict(self.pricing_terms.to_dict()))
        self.validate()
        dates = self.dates or SpotDates(trade_date=self.trade_date)
        for name, supplied in (("delivery_commencement", self.delivery_terms.delivery_start),
                               ("delivery_completion", self.delivery_terms.delivery_end)):
            if supplied is not None:
                if getattr(dates, name) is not None and getattr(dates, name) != supplied:
                    raise SpotValidationError("Conflicting delivery dates")
                dates = replace(dates, **{name: supplied})
        object.__setattr__(self, "dates", dates)
        requirements = self.requirements.for_terms(self.quantity_terms, self.pricing_terms, self.settlement_terms)
        rule = self.conventions
        if isinstance(rule, SpotConvention):
            market_calendars = (rule.trading_calendar, rule.delivery_calendar, rule.payment_calendar)
            offset = rule.delivery_rule.offset_days
        else:
            market_calendars = (rule.calendar_reference,)
            offset = rule.prompt_days
        calendars = (*market_calendars, self.delivery_terms.calendar_reference,
                     self.settlement_terms.calendar_reference, self.payment_terms.calendar_reference if self.payment_terms else None)
        refs = (*self.conventions.references, self.settlement_terms.convention_reference)
        object.__setattr__(self, "_terms", InstrumentTerms(
            effective_date=dates.contract_effective_date or self.trade_date, currency=self.pricing_terms.currency,
            quantity=self.quantity_terms, pricing=self.pricing_terms, delivery=self.delivery_terms,
            settlement=self.settlement_terms, payment=self.payment_terms,
            quantity_definition=quantity_definition(self.quantity_terms, self.commodity.commodity_id),
            settlement_definition=self.settlement_terms.settlement_definition,
            calendar_references=tuple(dict.fromkeys(c for c in calendars if c is not None)),
            convention_references=tuple(dict.fromkeys(r for r in refs if r is not None)),
            observation_requirements=requirements.observations,
            parameters={
                "commodity_id": self.commodity.commodity_id, "commodity_version": self.commodity.version,
                "contract_type": self.contract_type.value,
                "market_id": self.market_reference.market_id if self.market_reference else None,
                "payment_method": self.payment_method.value if self.payment_method else None,
                "delivery_timing": self.conventions.delivery_timing.value,
                "prompt_days": offset, "trade_date": self.trade_date.isoformat(),
                "documents": requirements.documents, "required_inputs": requirements.inputs,
            },
        ))

    @property
    def specification_reference(self) -> SpecificationReference:
        return self.specification

    def validate(self) -> None:
        if type(self.trade_date) is not date:
            raise SpotValidationError("Expected a trade date")
        if self.dates is not None and (not isinstance(self.dates, SpotDates) or self.dates.trade_date != self.trade_date):
            raise SpotValidationError("Milestones must match the instrument trade date")
        if not isinstance(self.requirements, SpotRequirements) or not isinstance(self.dependencies, SpotDependencies):
            raise SpotValidationError("Invalid requirements or dependencies")
        if self.payment_terms is not None and not isinstance(self.payment_terms, SpotPaymentTerms):
            raise SpotValidationError("Expected payment terms")
        validate_terms(self.quantity_terms, self.pricing_terms, self.delivery_terms, self.settlement_terms)

    def resolve_dates(self, context: SpotContext, *, conventions=None, convention_id=None,
                      version=None, cycle=0, payment_triggers=None) -> SpotDateResolution:
        """Scope supplied market rules to this contract without changing its recorded dates."""
        from .resolution import SpotDateResolution, resolve_spot_dates

        scope = {
            "commodity_id": self.commodity.commodity_id, "product_id": self.product_id,
            "contract_id": self.contract_id, "instrument_id": self.instrument_id,
            "market_id": self.market_reference.market_id if self.market_reference else None,
        }
        for name, value in scope.items():
            if value is not None and getattr(context, name) not in (None, value):
                raise SpotValidationError(f"Context conflicts with instrument {name}")
        context = replace(context, **{k: v for k, v in scope.items() if v is not None})
        if (conventions is None and context.convention_provider is not None
                and isinstance(self.conventions, SpotConventions)
                and self.conventions.delivery_timing.value == "prompt" and self.conventions.prompt_days is None):
            conventions = context.convention_provider.get_conventions(self, context=context)
        if conventions is None:
            rule = self.conventions
            if isinstance(rule, SpotConventions):
                if rule.delivery_timing.value == "prompt" and rule.prompt_days is None:
                    return SpotDateResolution(self.dates, unresolved=("Missing spot convention",))
                rule = SpotConvention(
                    convention_id="contract", delivery_calendar=rule.calendar_reference,
                    delivery_rule=DeliveryRule(
                        timing=rule.delivery_timing, offset_days=rule.prompt_days,
                        business_days=rule.prompt_days is not None and rule.calendar_reference is not None,
                    ),
                )
            conventions = rule
        return resolve_spot_dates(self.dates, conventions=conventions, context=context,
                                  convention_id=convention_id, version=version, cycle=cycle,
                                  payment_triggers=payment_triggers)

    def get_terms(self) -> InstrumentTerms:
        return self._terms

    def resolve_price(self, context: SpotContext | None = None, **inputs):
        """Determine contractual consideration using caller-supplied observations."""
        from .resolution.pricing import resolve_spot_price

        return resolve_spot_price(self, context=context, **inputs)

    def get_requirements(self) -> SpotRequirements:
        return self.requirements.for_terms(self.quantity_terms, self.pricing_terms, self.settlement_terms)

    def get_required_observations(self):
        return self._terms.observation_requirements

    def get_quantity_definition(self):
        return self._terms.quantity_definition

    def as_base_instrument(self) -> BaseInstrument:
        """Project the contract onto Base for consumers requiring a concrete BaseInstrument."""
        benchmark = self.pricing_terms.benchmark_reference
        dependencies = () if benchmark is None else (InstrumentDependency(
            dependency_id=f"benchmark:{benchmark.benchmark_id}", dependency_type="benchmark",
            target_id=benchmark.benchmark_id, version=benchmark.version,
        ),)
        return BaseInstrument(
            instrument_id=self.instrument_id, instrument_type=self.instrument_type, version=self.version,
            specification_reference=self.specification, terms=self._terms, metadata=self.metadata,
            product_id=self.product_id, contract_id=self.contract_id, dependencies=dependencies,
        )

    def get_dependencies(self) -> tuple[InstrumentDependency, ...]:
        return self.as_base_instrument().get_dependencies()


@dataclass(frozen=True, slots=True, kw_only=True)
class SpotTrade:
    """A single execution. Quantity and price use the instrument's contractual units."""

    trade_id: TradeId
    instrument: SpotInstrument
    party: PartyReference
    counterparty: PartyReference
    direction: TradeDirection
    execution_method: ExecutionMethod
    quantity: Decimal
    execution_price: Decimal | None = None
    transaction_id: TransactionId | None = None
    metadata: InstrumentMetadata | None = None

    def __post_init__(self):
        if not isinstance(self.instrument, SpotInstrument):
            raise SpotValidationError("A trade requires a spot instrument")
        if not all(isinstance(p, PartyReference) for p in (self.party, self.counterparty)):
            raise SpotValidationError("Expected party references")
        if self.party.party_id == self.counterparty.party_id:
            raise SpotValidationError("A trade requires distinct parties")
        if self.metadata is not None and not isinstance(self.metadata, InstrumentMetadata):
            raise SpotValidationError("Expected trade metadata")
        object.__setattr__(self, "trade_id", TradeId(self.trade_id))
        if self.transaction_id is not None:
            object.__setattr__(self, "transaction_id", TransactionId(self.transaction_id))
        try:
            object.__setattr__(self, "direction", normalise_trade_direction(self.direction))
            object.__setattr__(self, "execution_method", ExecutionMethod(self.execution_method))
            qty = _exact_decimal(self.quantity, "quantity")
            price = _exact_decimal(self.execution_price, "execution_price") if self.execution_price is not None else None
        except (ArithmeticError, ValueError, TypeError) as exc:
            raise SpotValidationError("Invalid execution terms") from exc
        if qty <= 0:
            raise InvalidQuantityTermsError("Execution quantity must be positive")
        pricing = self.instrument.pricing_terms
        if pricing.price_type == PriceType.FIXED and price != pricing.fixed_price:
            raise InvalidPricingTermsError("Execution price must match the fixed contractual price")
        object.__setattr__(self, "quantity", qty)
        object.__setattr__(self, "execution_price", price)

    @property
    def physical_direction(self):
        return get_physical_direction(self.direction)

    @property
    def cashflow_direction(self):
        """Execution consideration only. An unknown or zero price has no determined flow."""
        if not self.execution_price:
            return None
        direction = get_cashflow_direction(self.direction)
        return reverse_direction(direction) if self.execution_price < 0 else direction
