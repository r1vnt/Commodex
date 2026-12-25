"""Futures products, listed contracts, trades, holdings and strategies.

Each object has one responsibility, and they are kept separate on purpose:
most futures modelling errors come from merging two of them.

==================  ============================================================
FuturesProduct      the reusable exchange product: size, quotation, rules
FuturesInstrument   one listed maturity of a product (no price, no side)
FuturesTrade        one execution: price, side and number of contracts
FuturesHolding      the net position of one account in one listed contract
FuturesStrategy     several contracts traded as one package
ResolvedFuture      evaluated state at a stated cutoff (:mod:`.results`)
==================  ============================================================

A future's terms come from the product specification. The instrument carries
neither a price nor a direction: the price belongs to the trade and the
direction to the trade and the holding. ``FuturesHolding`` is so named because
``FuturesPosition`` already exists in the settlement conventions.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from itertools import pairwise
from typing import ClassVar

from ...core.calendar.lifecycle.enums import ContractEventType, EventResolutionStatus
from ...core.calendar.lifecycle.types import ContractLifecycle
from ..base.base import BaseInstrument
from ..base.types import InstrumentQuantity, InstrumentTerms
from .classification import classify_future
from .conventions import FuturesConventions
from .enums import (
    ContractVariant,
    DeliveryStyle,
    FinalPriceSource,
    FinalSettlementStyle,
    FuturesStructure,
    HoldingStatus,
    InstrumentType,
    ListingStatus,
    MaturityType,
    TradeSide,
)
from .exceptions import (
    FuturesHoldingError,
    FuturesValidationError,
    InvalidFuturesContractError,
    InvalidFuturesQuantityError,
    InvalidFuturesStrategyError,
)
from .identifiers import (
    AccountId,
    HoldingId,
    InstrumentId,
    InstrumentVersion,
    ProductId,
    StrategyId,
    TradeId,
)
from .metadata import InstrumentMetadata
from .quotation.economics import ContractEconomics
from .quotation.price_limits import FuturesPriceLimits
from .references import (
    CommodityReference,
    MarketReference,
    PartyReference,
    PositionLimitReference,
    SpecificationReference,
)
from .requirements import FuturesRequirements, requirements_for
from .terms import (
    ContractVariantTerms,
    FuturesDeliveryTerms,
    FuturesSettlementTerms,
    check_variants,
)
from .types import FuturesMaturity, exact_decimal

__all__ = [
    "ContractEconomics",  # re-exported from quotation.economics
    "FuturesHolding",
    "FuturesInstrument",
    "FuturesPriceLimits",  # re-exported from quotation.price_limits
    "FuturesProduct",
    "FuturesStrategy",
    "FuturesTrade",
    "StrategyLeg",
]

_GONE = {EventResolutionStatus.CANCELLED, EventResolutionStatus.UNAVAILABLE}
#: How long after its maturity period a contract's delivery window may end (e.g. grains deliver after
#: the contract month); a window outside this belongs to another maturity.
_MAX_LAG = timedelta(days=62)


def _version(value) -> InstrumentVersion:
    if type(value) is int and value > 0:
        value = str(value)
    if not isinstance(value, str):
        raise FuturesValidationError("Supply a version label or a positive revision number")
    return InstrumentVersion(value)


def _check_terms(owner, settlement, delivery, price_limits, position_limits, economics) -> None:
    """Rules shared by products and listed contracts."""
    if not isinstance(economics, ContractEconomics):
        raise InvalidFuturesContractError(f"{owner} needs its contract economics")
    if not isinstance(settlement, FuturesSettlementTerms):
        raise InvalidFuturesContractError(f"{owner} needs futures settlement terms")
    if delivery is not None and not isinstance(delivery, FuturesDeliveryTerms):
        raise InvalidFuturesContractError("delivery_terms must be FuturesDeliveryTerms")
    if settlement.deliverable and delivery is None:
        raise InvalidFuturesContractError(f"A {settlement.final_settlement.value} future needs delivery terms")
    if not settlement.deliverable and delivery is not None:
        raise InvalidFuturesContractError("A cash-settled future has no delivery terms")
    if price_limits is not None and not isinstance(price_limits, FuturesPriceLimits):
        raise InvalidFuturesContractError("price_limits must be FuturesPriceLimits")
    if not all(isinstance(r, PositionLimitReference) for r in position_limits):
        raise InvalidFuturesContractError("position_limits are PositionLimitReference records")


# ------------------------------------------------------------------------------------------------ product


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesProduct:
    """A reusable exchange product from which each listed maturity is created."""

    product_id: ProductId
    specification: SpecificationReference
    commodity: CommodityReference
    market_reference: MarketReference
    economics: ContractEconomics
    settlement_terms: FuturesSettlementTerms
    maturity_type: MaturityType = MaturityType.MONTHLY
    delivery_terms: FuturesDeliveryTerms | None = None
    price_limits: FuturesPriceLimits | None = None
    position_limits: tuple[PositionLimitReference, ...] = ()
    conventions: FuturesConventions = field(default_factory=FuturesConventions)
    listing_cycle_id: str | None = None  # the core ContractCycle the product lists under
    variants: tuple[ContractVariantTerms, ...] = ()  # contract variants (futures.contracts)
    metadata: InstrumentMetadata | None = None
    version: InstrumentVersion | int = 1

    def __post_init__(self):
        object.__setattr__(self, "product_id", ProductId(self.product_id))
        object.__setattr__(self, "maturity_type", MaturityType(self.maturity_type))
        object.__setattr__(self, "position_limits", tuple(self.position_limits))
        object.__setattr__(self, "version", _version(self.version))
        _check_references(self)
        _check_terms("A futures product", self.settlement_terms, self.delivery_terms, self.price_limits,
                     self.position_limits, self.economics)
        if not isinstance(self.conventions, FuturesConventions):
            raise InvalidFuturesContractError("conventions must be FuturesConventions")
        object.__setattr__(self, "variants", check_variants(self.variants))
        for variant in self.variants:
            variant.check_product(self)

    def variant(self, kind: ContractVariant) -> ContractVariantTerms | None:
        return _variant(self.variants, kind)

    def instrument_id_for(self, maturity: FuturesMaturity) -> InstrumentId:
        """The default identity of a listed maturity, e.g. ``CL-2027-03``."""
        return InstrumentId(f"{self.product_id}-{maturity.name}")

    def create_instrument(self, *, maturity: FuturesMaturity, lifecycle: ContractLifecycle,
                          instrument_id: InstrumentId | str | None = None, **overrides) -> FuturesInstrument:
        """The listed maturity ``maturity``, inheriting every product term unless overridden.

        Overrides are for listed-contract specifics such as a maturity's own
        delivery window; the product itself is unchanged. Each contract
        variant then specialises the terms for ``maturity`` (for example by
        pinning the same-month reference contract).
        """
        if maturity.maturity_type is not self.maturity_type:
            raise InvalidFuturesContractError(
                f"{self.product_id} lists {self.maturity_type.value} maturities, not {maturity.maturity_type.value}")
        terms = {"product_id": self.product_id, "specification": self.specification, "commodity": self.commodity,
                 "market_reference": self.market_reference, "economics": self.economics,
                 "settlement_terms": self.settlement_terms, "delivery_terms": self.delivery_terms,
                 "price_limits": self.price_limits, "position_limits": self.position_limits,
                 "conventions": self.conventions, "variants": self.variants, "metadata": self.metadata}
        unknown = set(overrides) - set(terms) - {"version"}
        if unknown:
            raise InvalidFuturesContractError(f"Unknown instrument terms: {', '.join(sorted(unknown))}")
        if "product_id" in overrides and overrides["product_id"] != self.product_id:
            raise InvalidFuturesContractError("A listed contract belongs to the product that creates it")
        terms = {**terms, **overrides}
        for variant in check_variants(terms["variants"]):
            terms = variant.specialise(self, maturity, terms)
        return FuturesInstrument(instrument_id=instrument_id or self.instrument_id_for(maturity), maturity=maturity,
                                 lifecycle=lifecycle, **terms)


def _variant(variants, kind) -> ContractVariantTerms | None:
    kind = ContractVariant(kind)
    return next((v for v in variants if v.variant is kind), None)


def replace_variant(terms: dict, old: ContractVariantTerms, new: ContractVariantTerms) -> dict:
    """``terms`` with variant ``old`` replaced by ``new`` (used by ``specialise`` hooks)."""
    return {**terms, "variants": tuple(new if v is old else v for v in terms["variants"])}


def _check_references(owner) -> None:
    for value, model in ((owner.specification, SpecificationReference), (owner.commodity, CommodityReference),
                         (owner.market_reference, MarketReference),
                         (owner.metadata, (InstrumentMetadata, type(None)))):
        if not isinstance(value, model):
            raise InvalidFuturesContractError("Invalid futures specification, commodity, market or metadata")


# ------------------------------------------------------------------------------------------------ instrument


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesInstrument:
    """One listed maturity of a product.

    It has no price and no direction: those belong to trades and holdings.
    Its key dates come from ``lifecycle`` (the shared core contract
    lifecycle), and it builds the internal Base instrument the same way
    forwards do, so existing consumers need no special case.
    """

    instrument_type: ClassVar[InstrumentType] = InstrumentType.FUTURE
    instrument_id: InstrumentId
    product_id: ProductId
    specification: SpecificationReference
    commodity: CommodityReference
    market_reference: MarketReference

    maturity: FuturesMaturity
    economics: ContractEconomics
    settlement_terms: FuturesSettlementTerms
    lifecycle: ContractLifecycle

    delivery_terms: FuturesDeliveryTerms | None = None
    price_limits: FuturesPriceLimits | None = None
    position_limits: tuple[PositionLimitReference, ...] = ()
    conventions: FuturesConventions = field(default_factory=FuturesConventions)
    variants: tuple[ContractVariantTerms, ...] = ()

    metadata: InstrumentMetadata | None = None
    version: InstrumentVersion | int = 1
    _base: BaseInstrument = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "product_id", ProductId(self.product_id))
        object.__setattr__(self, "position_limits", tuple(self.position_limits))
        object.__setattr__(self, "version", _version(self.version))
        _check_references(self)
        if not isinstance(self.maturity, FuturesMaturity):
            raise InvalidFuturesContractError("A listed future needs its maturity")
        if not isinstance(self.lifecycle, ContractLifecycle):
            raise InvalidFuturesContractError("A listed future needs its contract lifecycle")
        if not isinstance(self.conventions, FuturesConventions):
            raise InvalidFuturesContractError("conventions must be FuturesConventions")
        if self.lifecycle.contract.product_id != str(self.product_id):
            raise InvalidFuturesContractError(
                f"The lifecycle belongs to product {self.lifecycle.contract.product_id}, not {self.product_id}")
        _check_terms("A listed future", self.settlement_terms, self.delivery_terms, self.price_limits,
                     self.position_limits, self.economics)
        self._fill_period_windows()
        delivery = self.delivery_terms
        if delivery is not None and delivery.delivery_start is not None and delivery.delivery_end is not None \
                and (delivery.delivery_end < self.maturity.start or delivery.delivery_start > self.maturity.end + _MAX_LAG):
            raise InvalidFuturesContractError("The delivery window does not belong to this maturity")
        last_trade, final = self.last_trading_date, self.final_settlement_date
        if last_trade and final and final < last_trade:
            raise InvalidFuturesContractError("Final settlement cannot precede the last trading day")
        object.__setattr__(self, "variants", check_variants(self.variants))
        for variant in self.variants:
            variant.check(self)
        object.__setattr__(self, "_base", self._build_base())

    def _fill_period_windows(self) -> None:
        """A period average or full-period delivery left open by the product covers this maturity's period."""
        final = self.settlement_terms.final_price
        if final.source is FinalPriceSource.PERIOD_AVERAGE and final.window_start is None:
            object.__setattr__(self, "settlement_terms",
                               self.settlement_terms.with_window(self.maturity.start, self.maturity.end))
        delivery = self.delivery_terms
        if delivery is not None and delivery.delivery_style is DeliveryStyle.FULL_PERIOD \
                and delivery.delivery_start is None:
            object.__setattr__(self, "delivery_terms", delivery.with_window(self.maturity.start, self.maturity.end))

    def variant(self, kind: ContractVariant) -> ContractVariantTerms | None:
        """This contract's variant of ``kind``, or None."""
        return _variant(self.variants, kind)

    def _build_base(self) -> BaseInstrument:
        economics, settlement = self.economics, self.settlement_terms
        calendars = tuple(dict.fromkeys(c for c in (settlement.calendar_reference, self.conventions.settlement_calendar,
                                                    self.delivery_terms.calendar_reference if self.delivery_terms
                                                    else None) if c is not None))
        references = tuple(dict.fromkeys(r for r in (*self.conventions.references, settlement.convention_reference)
                                         if r is not None))
        # Crude and other contracts stop trading before their delivery month, so the maturity date can
        # precede the period start; the effective date never falls after it.
        maturity_date = self.final_settlement_date or self.last_trading_date or self.maturity.end
        terms = InstrumentTerms(
            effective_date=self.first_trading_date or min(self.maturity.start, maturity_date),
            maturity_date=maturity_date,
            currency=economics.currency,
            quantity_definition=InstrumentQuantity(quantity=economics.contract_size, unit=economics.size_unit,
                                                   basis="fixed", multiplier=economics.price_scale * economics.unit_factor,
                                                   commodity_id=self.commodity.commodity_id),
            settlement_definition=settlement.settlement_definition(economics.currency),
            settlement=settlement, delivery=self.delivery_terms, lifecycle=self.lifecycle,
            calendar_references=calendars, convention_references=references,
            parameters={
                "product_id": str(self.product_id), "maturity": self.maturity.name,
                "maturity_type": self.maturity.maturity_type.value, "maturity_code": self.maturity.code,
                "commodity_id": str(self.commodity.commodity_id), "market_id": self.market_reference.market_id,
                "quotation_unit": economics.quotation_unit, "tick_size": str(economics.tick_size),
                "point_value": str(economics.point_value), "final_settlement": settlement.final_settlement.value,
                "variation": settlement.variation.value,
                "variants": [v.variant.value for v in self.variants],
                "clearing_house_id": str(self.conventions.clearing_house_id)
                if self.conventions.clearing_house_id else None,
            },
        )
        return BaseInstrument(
            instrument_id=self.instrument_id, instrument_type=self.instrument_type, version=self.version,
            specification_reference=self.specification, product_id=self.product_id, terms=terms,
            metadata=self.metadata,
        )

    # -- key dates from the lifecycle ------------------------------------------------------------

    def event_date(self, event_type: ContractEventType) -> date | None:
        """The (first) date of a lifecycle event, or None if the lifecycle does not give it."""
        days = [e.value if type(e.value) is date else e.value.date() for e in self.lifecycle.events
                if e.event_type is ContractEventType(event_type) and e.value is not None and e.status not in _GONE]
        return min(days) if days else None

    def event_dates(self, event_type: ContractEventType) -> tuple[date, ...]:
        """Every live date of a lifecycle event, in order (empty if the lifecycle does not give it)."""
        return tuple(sorted({e.value if type(e.value) is date else e.value.date() for e in self.lifecycle.events
                             if e.event_type is ContractEventType(event_type) and e.value is not None
                             and e.status not in _GONE}))

    @property
    def first_trading_date(self) -> date | None:
        return self.event_date(ContractEventType.FTD)

    @property
    def last_trading_date(self) -> date | None:
        return self.event_date(ContractEventType.LTD)

    @property
    def first_notice_date(self) -> date | None:
        return self.event_date(ContractEventType.FND) if self.settlement_terms.deliverable else None

    @property
    def final_settlement_date(self) -> date | None:
        return self.event_date(ContractEventType.FSD)

    # -- shared instrument interface -------------------------------------------------------------

    @property
    def specification_reference(self):
        return self.specification

    @property
    def classification(self):
        return classify_future(self)

    def classify(self, on: date | None = None):
        return classify_future(self, on=on)

    def get_requirements(self) -> FuturesRequirements:
        return requirements_for(self)

    def get_terms(self):
        return self._base.terms

    def get_identity(self):
        return self._base.get_identity()

    def get_capabilities(self):
        return self._base.get_capabilities()

    def as_base_instrument(self) -> BaseInstrument:
        return self._base

    def get_quantity_definition(self):
        return self._base.get_quantity_definition()

    def get_settlement_definition(self):
        return self._base.terms.settlement_definition

    # Public interface (generation.api). A contract has no direction or quantity, so no cash flows.

    def required_observables(self, context, inputs=None):
        """Settlement prices and fixings the contract needs, and whether each is known at the cutoff."""
        from .generation.observables import required_observables

        return required_observables(self, context, inputs)

    def required_inputs(self, context, inputs=None):
        """Every requirement still unmet at the cutoff."""
        from .generation.observables import required_inputs

        return required_inputs(self, context, inputs)

    def generate_lifecycle(self, context, inputs=None):
        """Occurred and upcoming events, listing status and phase at the evaluated time."""
        from .generation.lifecycle import generate_lifecycle

        return generate_lifecycle(self, context, inputs)

    def resolve(self, context, inputs=None):
        """The full resolution (``resolution.resolve_future``)."""
        from .resolution.engine import resolve_future

        return resolve_future(self, context, inputs)


# ------------------------------------------------------------------------------------------------ trade


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesTrade:
    """One execution in a listed contract: price, side and whole number of contracts.

    ``trade_date`` defaults to the product's trade-date convention applied to
    ``executed_at``. ``price`` must lie on the tick grid unless
    ``off_tick`` is set (some settlement-relative and average-price trades
    clear off the grid). After registration the counterparty is the
    clearing house, recorded in ``cleared_with``.
    """

    trade_id: TradeId
    instrument: FuturesInstrument
    account_id: AccountId
    side: TradeSide
    contracts: int
    price: Decimal
    executed_at: datetime
    trade_date: date | None = None
    clearing_date: date | None = None  # when the clearing house registers it (defaults to the trade date)
    cleared_with: PartyReference | None = None
    off_tick: bool = False
    metadata: InstrumentMetadata | None = None

    def __post_init__(self):
        object.__setattr__(self, "trade_id", TradeId(self.trade_id))
        object.__setattr__(self, "account_id", AccountId(self.account_id))
        object.__setattr__(self, "side", TradeSide(self.side))
        if not isinstance(self.instrument, FuturesInstrument):
            raise FuturesValidationError("A futures trade is in a listed FuturesInstrument")
        if type(self.contracts) is not int or self.contracts <= 0:
            raise InvalidFuturesQuantityError("A trade is for a positive whole number of contracts")
        price = exact_decimal(self.price, "price")
        if not self.off_tick:
            price = self.instrument.economics.check_on_tick(price)
        object.__setattr__(self, "price", price)
        if not isinstance(self.executed_at, datetime) or self.executed_at.utcoffset() is None:
            raise FuturesValidationError("executed_at must be a timezone-aware datetime")
        if self.trade_date is None:
            object.__setattr__(self, "trade_date", self.instrument.conventions.trade_date_for(self.executed_at))
        elif type(self.trade_date) is not date:
            raise FuturesValidationError("trade_date must be a date")
        if self.clearing_date is None:
            object.__setattr__(self, "clearing_date", self.trade_date)
        elif type(self.clearing_date) is not date or self.clearing_date < self.trade_date:
            raise FuturesValidationError("A trade is cleared on or after its trade date")
        last = self.instrument.last_trading_date
        if last is not None and self.trade_date > last:
            raise FuturesValidationError(f"{self.instrument.instrument_id} stopped trading on {last}")
        from .classification import (
            listing_status,  # trading is blocked while the contract is suspended
        )

        if listing_status(self.instrument.lifecycle, self.trade_date) is ListingStatus.SUSPENDED:
            raise FuturesValidationError(f"{self.instrument.instrument_id} is suspended on {self.trade_date}; "
                                         f"no trade can be executed (settlement continues where prices are supplied)")
        if self.cleared_with is not None and not isinstance(self.cleared_with, PartyReference):
            raise FuturesValidationError("cleared_with must be a PartyReference")

    @property
    def signed_contracts(self) -> int:
        return self.side.sign * self.contracts

    @property
    def notional(self) -> Decimal:
        """Contract value at the trade price, signed by side (positive for a purchase)."""
        return self.instrument.economics.notional(self.price, self.signed_contracts)


# ------------------------------------------------------------------------------------------------ holding


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesHolding:
    """The net position of one account in one listed contract at ``as_of``.

    ``long_contracts``/``short_contracts`` keep gross positions for accounts
    that hold both sides; ``net_contracts`` is derived. A holding is closed
    at expiry: a cash-settled one becomes ``EXPIRED`` with no open contracts
    (``expired_contracts`` records what was settled); a deliverable one held
    through expiry is ``IN_DELIVERY`` and keeps its contracts for delivery.
    """

    holding_id: HoldingId
    account_id: AccountId
    instrument: FuturesInstrument
    as_of: datetime
    long_contracts: int = 0
    short_contracts: int = 0
    status: HoldingStatus | None = None
    expired_contracts: int = 0  # signed contracts closed by final settlement

    def __post_init__(self):
        object.__setattr__(self, "holding_id", HoldingId(self.holding_id))
        object.__setattr__(self, "account_id", AccountId(self.account_id))
        if not isinstance(self.instrument, FuturesInstrument):
            raise FuturesHoldingError("A holding is in a listed FuturesInstrument")
        if not isinstance(self.as_of, datetime) or self.as_of.utcoffset() is None:
            raise FuturesHoldingError("as_of must be a timezone-aware datetime")
        for name in ("long_contracts", "short_contracts"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise FuturesHoldingError(f"{name} is a non-negative whole number")
        if type(self.expired_contracts) is not int:
            raise FuturesHoldingError("expired_contracts is a whole number")
        status = HoldingStatus(self.status) if self.status is not None else (
            HoldingStatus.OPEN if self.long_contracts or self.short_contracts else HoldingStatus.FLAT)
        if status is HoldingStatus.EXPIRED and (self.long_contracts or self.short_contracts):
            raise FuturesHoldingError("An expired holding has no open contracts")
        if status is HoldingStatus.FLAT and self.net_contracts:
            raise FuturesHoldingError("A flat holding has no net position")
        if status is HoldingStatus.IN_DELIVERY and not self.instrument.settlement_terms.deliverable:
            raise FuturesHoldingError("A cash-settled holding cannot go to delivery")
        if status is HoldingStatus.OPEN and not (self.long_contracts or self.short_contracts):
            raise FuturesHoldingError("An open holding has contracts")
        object.__setattr__(self, "status", status)

    @property
    def net_contracts(self) -> int:
        return self.long_contracts - self.short_contracts

    @property
    def is_open(self) -> bool:
        return self.status is HoldingStatus.OPEN

    @classmethod
    def from_trades(cls, *, holding_id, account_id, instrument: FuturesInstrument, trades: Iterable[FuturesTrade],
                    as_of: datetime, gross: bool = False) -> FuturesHolding:
        """The holding produced by ``trades`` executed up to ``as_of``.

        By default a purchase offsets an open short (and vice versa), so the
        holding is net. ``gross=True`` keeps both sides open, as some
        accounts are required to.
        """
        long = short = 0
        for trade in sorted(trades, key=lambda t: (t.executed_at, str(t.trade_id))):
            if trade.executed_at > as_of:
                continue
            if trade.instrument.instrument_id != instrument.instrument_id or trade.account_id != AccountId(account_id):
                raise FuturesHoldingError(f"Trade {trade.trade_id} is for another account or contract")
            if gross:
                long, short = (long + trade.contracts, short) if trade.side is TradeSide.BUY else \
                    (long, short + trade.contracts)
                continue
            net = long - short + trade.signed_contracts
            long, short = max(net, 0), max(-net, 0)
        return cls(holding_id=holding_id, account_id=account_id, instrument=instrument, as_of=as_of,
                   long_contracts=long, short_contracts=short)

    # Public interface (generation.api): cash flows, obligations and exposure come from the holding.

    def generate_settlements(self, context, inputs=None):
        """The settlement chain of this account in this contract."""
        from .generation.cashflows import generate_settlements

        return generate_settlements(self, context, inputs)

    def generate_cashflows(self, context, inputs=None):
        """Variation, corrections and delivery payments."""
        from .generation.cashflows import generate_cashflows

        return generate_cashflows(self, context, inputs)

    def generate_obligations(self, context, inputs=None):
        """Delivery obligations as Lifecycle records."""
        from .generation.obligations import generate_obligations

        return generate_obligations(self, context, inputs)

    def generate_exposures(self, context, inputs=None):
        """Open-contract and delivery exposure."""
        from .generation.exposures import generate_exposures

        return generate_exposures(self, context, inputs)

    def generate_all(self, context, inputs=None):
        """Settlements, cash flows, obligations, exposures and payoff from one resolution."""
        from .generation.cashflows import generate_holding_outputs

        return generate_holding_outputs(self, context, inputs)

    def generate_payoff(self):
        """The one-period variation payoff from the shared Payoffs engine."""
        from .generation.payoffs import holding_payoff

        return holding_payoff(self)

    def resolve(self, context, inputs=None):
        """The full resolution of this account in this contract."""
        from .generation.cashflows import resolve_holding_future

        return resolve_holding_future(self, context, inputs)

    def at_expiry(self, as_of: datetime) -> FuturesHolding:
        """The holding once the contract expires: closed (cash) or carried into delivery (physical).

        An elective contract follows its default outcome here; an election
        recorded by the delivery layer replaces it.
        """
        if self.status is not HoldingStatus.OPEN:
            return replace(self, as_of=as_of)
        terms = self.instrument.settlement_terms
        outcome = terms.elective_default if terms.final_settlement is FinalSettlementStyle.ELECTIVE \
            else terms.final_settlement
        if outcome is FinalSettlementStyle.CASH:
            return replace(self, as_of=as_of, long_contracts=0, short_contracts=0, status=HoldingStatus.EXPIRED,
                           expired_contracts=self.net_contracts)
        return replace(self, as_of=as_of, status=HoldingStatus.IN_DELIVERY)


# ------------------------------------------------------------------------------------------------ strategy


@dataclass(frozen=True, slots=True, kw_only=True)
class StrategyLeg:
    """One listed contract in a package, with its signed ratio (+1 bought, -1 sold per package)."""

    instrument: FuturesInstrument
    ratio: int

    def __post_init__(self):
        if not isinstance(self.instrument, FuturesInstrument):
            raise InvalidFuturesStrategyError("A strategy leg is a listed FuturesInstrument")
        if type(self.ratio) is not int or self.ratio == 0:
            raise InvalidFuturesStrategyError("A leg ratio is a non-zero whole number")


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesStrategy:
    """Several listed contracts traded as one package.

    A spread has two legs of opposite sign; a strip buys (or sells)
    consecutive maturities of one product in equal size; a multi-leg package
    is any other combination (butterflies, crack and crush spreads).
    """

    strategy_id: StrategyId
    structure: FuturesStructure
    legs: tuple[StrategyLeg, ...]
    description: str = ""

    def __post_init__(self):
        object.__setattr__(self, "strategy_id", StrategyId(self.strategy_id))
        structure = FuturesStructure(self.structure)
        object.__setattr__(self, "structure", structure)
        legs = tuple(self.legs)
        object.__setattr__(self, "legs", legs)
        if structure is FuturesStructure.OUTRIGHT:
            raise InvalidFuturesStrategyError("An outright is a FuturesInstrument, not a strategy")
        if len(legs) < 2 or not all(isinstance(leg, StrategyLeg) for leg in legs):
            raise InvalidFuturesStrategyError("A strategy has at least two StrategyLeg records")
        ids = [leg.instrument.instrument_id for leg in legs]
        if len(set(ids)) != len(ids):
            raise InvalidFuturesStrategyError("Each listed contract appears once in a strategy")
        if structure is FuturesStructure.SPREAD and (len(legs) != 2 or legs[0].ratio * legs[1].ratio > 0):
            raise InvalidFuturesStrategyError("A spread has two legs of opposite sign")
        if structure is FuturesStructure.STRIP:
            self._check_strip(legs)

    @staticmethod
    def _check_strip(legs) -> None:
        if len({leg.instrument.product_id for leg in legs}) != 1:
            raise InvalidFuturesStrategyError("A strip is one product across consecutive maturities")
        if len({leg.ratio for leg in legs}) != 1:
            raise InvalidFuturesStrategyError("A strip trades every maturity in the same size and direction")
        ordered = sorted(legs, key=lambda leg: leg.instrument.maturity.start)
        if list(ordered) != list(legs):
            raise InvalidFuturesStrategyError("List strip legs in maturity order")
        for before, after in pairwise(ordered):
            gap = (after.instrument.maturity.start - before.instrument.maturity.end).days
            if gap != 1:
                raise InvalidFuturesStrategyError("Strip maturities must be consecutive")

    @property
    def instruments(self) -> tuple[FuturesInstrument, ...]:
        return tuple(leg.instrument for leg in self.legs)

    def contracts_for(self, packages: int) -> dict[InstrumentId, int]:
        """Signed contracts per leg for ``packages`` packages (negative packages sell the package)."""
        if type(packages) is not int or packages == 0:
            raise InvalidFuturesQuantityError("Packages are a non-zero whole number")
        return {leg.instrument.instrument_id: leg.ratio * packages for leg in self.legs}

    def package_price(self, leg_prices) -> Decimal:
        """The package price from per-leg prices: the ratio-weighted sum (a spread quotes near minus far)."""
        prices = {InstrumentId(k): exact_decimal(v, "price") for k, v in dict(leg_prices).items()}
        missing = [str(i) for i in (leg.instrument.instrument_id for leg in self.legs) if i not in prices]
        if missing:
            raise FuturesValidationError(f"Missing leg prices: {', '.join(missing)}")
        return sum((prices[leg.instrument.instrument_id] * leg.ratio for leg in self.legs), Decimal(0))

    @property
    def classification(self):
        return classify_future(self)
