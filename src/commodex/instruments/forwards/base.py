"""Forward products, commitments, transactions and externally evaluated views."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from typing import ClassVar

from ...core.calendar.types import IntervalSet, UTCTimestamp
from ...core.calendar.periods.types import PricingPeriod
from .periods.overlapping import strip_coverage
from .periods.strips import StripSettlement
from ..base.base import BaseInstrument
from ..base.legs import validate_leg
from ..base.types import InstrumentDependency, InstrumentTerms
from ..cashflows.base import CashFlow
from ..cashflows.money import _exact_decimal
from ..specifications.identifiers import _text
from .classification import classify_forward
from .conventions import ForwardConventions
from .dependencies import contractual_dependencies, forward_dependencies
from .enums import (
    ForwardContractType, ForwardDeliveryType, ForwardExecutionMethod, InstrumentType,
    PositionDirection, TradeDirection,
)
from .exceptions import ForwardValidationError
from .identifiers import ContractId, InstrumentId, InstrumentVersion, ProductId, TradeId, TransactionId
from .metadata import InstrumentMetadata
from .periods.effective_dates import ForwardPeriods
from .references import CommodityReference, InstrumentReference, MarketReference, PartyReference, SpecificationReference
from .requirements import ForwardRequirements
from .terms import (
    ForwardDeliveryTerms, ForwardFlexibilityTerms, ForwardPricingTerms, ForwardQuantityTerms,
    ForwardSettlementTerms, validate_terms,
)
from .types import ForwardLeg, InstrumentObligation


@dataclass(frozen=True, slots=True, kw_only=True)
class _Definition:
    specification: SpecificationReference
    commodity: CommodityReference
    contract_type: ForwardContractType = ForwardContractType.OUTRIGHT
    conventions: ForwardConventions = field(default_factory=ForwardConventions)
    market_reference: MarketReference | None = None
    metadata: InstrumentMetadata | None = None

    def __post_init__(self):
        for value, model in ((self.specification, SpecificationReference), (self.commodity, CommodityReference),
                             (self.conventions, ForwardConventions), (self.market_reference, (MarketReference, type(None))),
                             (self.metadata, (InstrumentMetadata, type(None)))):
            if not isinstance(value, model):
                raise ForwardValidationError("Invalid forward definition or reference")
        object.__setattr__(self, "contract_type", ForwardContractType(self.contract_type))


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardProduct(_Definition):
    product_id: ProductId

    def __post_init__(self):
        _Definition.__post_init__(self)
        object.__setattr__(self, "product_id", ProductId(self.product_id))

    def create_instrument(self, **terms) -> ForwardInstrument:
        return ForwardInstrument(product_id=self.product_id, commodity=self.commodity,
                                 specification=self.specification, contract_type=self.contract_type,
                                 market_reference=self.market_reference, conventions=self.conventions,
                                 metadata=terms.pop("metadata", self.metadata), **terms)


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardInstrument(_Definition):
    instrument_type: ClassVar[InstrumentType] = InstrumentType.FORWARD
    instrument_id: InstrumentId
    trade_date: date
    effective_date: date | None = None
    maturity_date: date | None = None
    periods: ForwardPeriods = field(default_factory=ForwardPeriods)
    quantity_terms: ForwardQuantityTerms
    pricing_terms: ForwardPricingTerms
    delivery_terms: ForwardDeliveryTerms
    settlement_terms: ForwardSettlementTerms
    delivery_type: ForwardDeliveryType | None = None
    flexibility_terms: ForwardFlexibilityTerms | None = None
    product_id: ProductId | None = None
    contract_id: ContractId | None = None
    version: InstrumentVersion | int = 1
    legs: tuple[ForwardLeg, ...] = ()
    requirements: ForwardRequirements = field(default_factory=ForwardRequirements)
    dependencies: tuple[InstrumentDependency, ...] = ()
    _base: BaseInstrument = field(init=False, repr=False, compare=False)
    _required: ForwardRequirements = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        _Definition.__post_init__(self)
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        for name, kind in (("product_id", ProductId), ("contract_id", ContractId), ("delivery_type", ForwardDeliveryType)):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, kind(getattr(self, name)))
        version = self.version
        if type(version) is int and version > 0:
            version = str(version)
        if not isinstance(version, str):
            raise ForwardValidationError("Supply a version label or positive revision number")
        object.__setattr__(self, "version", InstrumentVersion(version))
        object.__setattr__(self, "legs", tuple(self.legs))
        object.__setattr__(self, "dependencies", tuple(self.dependencies))
        if not isinstance(self.periods, ForwardPeriods) or not isinstance(self.delivery_terms, ForwardDeliveryTerms):
            raise ForwardValidationError("Invalid contractual periods or delivery terms")
        if self.periods.delivery:
            object.__setattr__(self, "delivery_terms", self.periods.project_delivery(self.delivery_terms))
        quantity, definition = self._validated_terms()
        required = self.requirements.for_terms(self, quantity, definition)
        object.__setattr__(self, "_required", required)
        rules, delivery, settlement = self.conventions, self.delivery_terms, self.settlement_terms
        calendars = (*rules.calendars, delivery.calendar_reference, settlement.calendar_reference)
        references = (*rules.references, definition.convention_reference)
        terms = InstrumentTerms(
            effective_date=self.effective_date or self.trade_date, maturity_date=self.maturity_date,
            currency=self.pricing_terms.currency, quantity=self.quantity_terms, pricing=self.pricing_terms,
            delivery=delivery, settlement=settlement, quantity_definition=quantity, legs=self.legs,
            settlement_definition=definition, observation_requirements=required.observations,
            calendar_references=tuple(dict.fromkeys(c for c in calendars if c is not None)),
            convention_references=tuple(dict.fromkeys(r for r in references if r is not None)),
            parameters={
                **({"periods": self.periods.parameters()} if self.periods != ForwardPeriods() else {}),
                "trade_date": self.trade_date.isoformat(), "commodity_id": self.commodity.commodity_id,
                "commodity_version": self.commodity.version, "structure": self.contract_type.value,
                "market_id": self.market_reference.market_id if self.market_reference else None,
                "delivery_type": self.delivery_type, "execution": rules.execution, "clearing": rules.clearing,
                "agreement_id": rules.agreement.agreement_id if rules.agreement else None,
                "agreement_version": rules.agreement.version if rules.agreement else None,
                "flexibility": self.flexibility_terms.mode if self.flexibility_terms else None,
                "required_events": required.events, "required_inputs": required.inputs,
            },
        )
        object.__setattr__(self, "_base", BaseInstrument(
            instrument_id=self.instrument_id, instrument_type=self.instrument_type, version=self.version,
            specification_reference=self.specification, product_id=self.product_id, contract_id=self.contract_id,
            terms=terms, metadata=self.metadata, dependencies=contractual_dependencies(self),
        ))

    def validate(self):
        self._validated_terms()

    def _validated_terms(self):
        if type(self.trade_date) is not date or any(
            day is not None and type(day) is not date for day in (self.effective_date, self.maturity_date)
        ):
            raise ForwardValidationError("Supply contractual dates")
        start = self.periods.forward_start
        if start and (start < (self.effective_date or self.trade_date) or
                      any(day and day < start for day in (self.delivery_terms.delivery_start, self.maturity_date))):
            raise ForwardValidationError("Forward start conflicts with contractual dates")
        if not self.conventions.effective_period.contains(self.trade_date):
            raise ForwardValidationError("Market rules unavailable on the trade date")
        if not isinstance(self.requirements, ForwardRequirements) or not all(
            isinstance(dep, InstrumentDependency) for dep in self.dependencies
        ):
            raise ForwardValidationError("Invalid requirements or dependencies")
        if self.flexibility_terms is not None and not isinstance(self.flexibility_terms, ForwardFlexibilityTerms):
            raise ForwardValidationError("Invalid flexibility terms")
        if any(not isinstance(leg, ForwardLeg) or not validate_leg(leg).is_valid for leg in self.legs):
            raise ForwardValidationError("Invalid forward leg")
        if len({leg.leg_id for leg in self.legs}) != len(self.legs):
            raise ForwardValidationError("Duplicate forward leg")
        if self.contract_type in (ForwardContractType.SPREAD, ForwardContractType.MULTI_LEG) and len(self.legs) < 2:
            raise ForwardValidationError("Supply at least two legs")
        return validate_terms(self)

    @property
    def specification_reference(self):
        return self.specification

    @property
    def classification(self):
        return classify_forward(self)

    def get_terms(self):
        return self._base.terms

    def get_identity(self):
        return self._base.get_identity()

    def get_capabilities(self):
        return self._base.get_capabilities()

    def as_base_instrument(self):
        return self._base

    def get_legs(self):
        return self.legs

    def get_quantity_definition(self):
        return self._base.get_quantity_definition()

    def get_settlement_definition(self):
        return self._base.terms.settlement_definition

    def get_requirements(self):
        return self._required

    def get_required_observations(self):
        return self._required.observations

    def get_dependencies(self):
        return forward_dependencies(self)


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardTrade:
    """One execution, expressed in the instrument's quantity and quotation units."""

    trade_id: TradeId
    instrument: ForwardInstrument
    party: PartyReference
    counterparty: PartyReference
    direction: TradeDirection
    quantity: Decimal
    execution_method: ForwardExecutionMethod
    execution_price: Decimal | None = None
    transaction_id: TransactionId | None = None
    executed_at: datetime | None = None

    def __post_init__(self):
        if not isinstance(self.instrument, ForwardInstrument):
            raise ForwardValidationError("Expected a forward instrument")
        if not all(isinstance(p, PartyReference) for p in (self.party, self.counterparty)) or (
            self.party.party_id == self.counterparty.party_id
        ):
            raise ForwardValidationError("Supply two distinct parties")
        object.__setattr__(self, "trade_id", TradeId(self.trade_id))
        object.__setattr__(self, "direction", TradeDirection(self.direction))
        object.__setattr__(self, "execution_method", ForwardExecutionMethod(self.execution_method))
        if self.instrument.conventions.execution not in (None, self.execution_method):
            raise ForwardValidationError("Execution conflicts with the agreed method")
        object.__setattr__(self, "quantity", _exact_decimal(self.quantity, "quantity"))
        if self.quantity <= 0:
            raise ForwardValidationError("Execution quantity must be positive")
        if self.execution_price is not None:
            object.__setattr__(self, "execution_price", _exact_decimal(self.execution_price, "execution price"))
        if self.transaction_id is not None:
            object.__setattr__(self, "transaction_id", TransactionId(self.transaction_id))
        if self.executed_at is not None:
            object.__setattr__(self, "executed_at", UTCTimestamp(self.executed_at).value)


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardStrip:
    """Ordered commitments. Preserve each period's independent price, quantity and dates."""

    strip_id: str
    forwards: tuple[ForwardInstrument, ...]
    parent_period: PricingPeriod | None = None
    parent_reference: InstrumentReference | None = None
    settlement_mode: StripSettlement = StripSettlement.INDIVIDUAL
    revision: int = 1
    cancelled_child_ids: tuple[InstrumentId, ...] = ()
    allow_gaps: bool = False
    allow_overlaps: bool = False
    gaps: IntervalSet = field(init=False, default_factory=IntervalSet)
    overlaps: IntervalSet = field(init=False, default_factory=IntervalSet)

    def __post_init__(self):
        object.__setattr__(self, "strip_id", _text(self.strip_id, "strip_id"))
        if type(self.revision) is not int or self.revision < 1:
            raise ForwardValidationError("Supply a positive strip revision")
        if self.parent_reference is not None and (
            not isinstance(self.parent_reference, InstrumentReference) or not self.parent_reference.version
        ):
            raise ForwardValidationError("Supply a versioned parent reference")
        if type(self.allow_gaps) is not bool or type(self.allow_overlaps) is not bool:
            raise ForwardValidationError("Supply explicit strip coverage policies")
        items = tuple(self.forwards)
        if not items or not all(isinstance(f, ForwardInstrument) for f in items):
            raise ForwardValidationError("Supply forward commitments")
        if len({f.instrument_id for f in items}) != len(items):
            raise ForwardValidationError("Repeated instrument in strip")
        starts = [f.delivery_terms.delivery_start or f.maturity_date for f in items]
        if None in starts or starts != sorted(starts):
            raise ForwardValidationError("Supply dated commitments in chronological order")
        object.__setattr__(self, "forwards", items)
        object.__setattr__(self, "settlement_mode", StripSettlement(self.settlement_mode))
        cancelled = tuple(InstrumentId(key) for key in self.cancelled_child_ids)
        if len(set(cancelled)) != len(cancelled) or set(cancelled).difference(f.instrument_id for f in items):
            raise ForwardValidationError("Unknown or repeated cancelled child")
        object.__setattr__(self, "cancelled_child_ids", cancelled)
        if self.parent_period is not None:
            if any(f.periods.delivery is None for f in items):
                raise ForwardValidationError("Missing child delivery interval")
            gaps, overlaps = strip_coverage(self.parent_period, (f.periods.delivery for f in items))
            if not self.allow_gaps and not gaps.is_empty():
                raise ForwardValidationError("Missing strip coverage")
            if not self.allow_overlaps and not overlaps.is_empty():
                raise ForwardValidationError("Overlapping strip coverage")
            object.__setattr__(self, "gaps", gaps)
            object.__setattr__(self, "overlaps", overlaps)

    @property
    def active_forwards(self):
        cancelled = set(self.cancelled_child_ids)
        return tuple(child for child in self.forwards if child.instrument_id not in cancelled)

    def _active_child(self, child_id):
        for child in self.active_forwards:
            if child.instrument_id == child_id:
                return child
        raise ForwardValidationError("Unknown or cancelled strip member")

    def cancel(self, child_id):
        child = self._active_child(child_id)
        return replace(self, revision=self.revision + 1,
                       cancelled_child_ids=(*self.cancelled_child_ids, child.instrument_id))

    def amend(self, child_id, *, version, **changes):
        child = self._active_child(child_id)
        if set(changes).difference({"quantity_terms", "pricing_terms", "maturity_date", "periods", "delivery_terms"}):
            raise ForwardValidationError("Unsupported child amendment")
        if "periods" in changes and "delivery_terms" not in changes and changes["periods"].delivery:
            changes["delivery_terms"] = replace(child.delivery_terms, delivery_start=None, delivery_end=None)
        revised = replace(child, version=version, **changes)
        if revised.version == child.version:
            raise ForwardValidationError("Supply a new child version")
        return replace(self, revision=self.revision + 1,
                       forwards=tuple(revised if f is child else f for f in self.forwards))


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardPosition:
    """Externally supplied position view, with unsigned quantity in contractual units."""

    position_id: str
    instrument_reference: InstrumentReference
    direction: PositionDirection
    quantity: Decimal

    def __post_init__(self):
        object.__setattr__(self, "position_id", _text(self.position_id, "position_id"))
        if not isinstance(self.instrument_reference, InstrumentReference) or not self.instrument_reference.version:
            raise ForwardValidationError("Supply a pinned instrument reference")
        object.__setattr__(self, "direction", PositionDirection(self.direction))
        object.__setattr__(self, "quantity", _exact_decimal(self.quantity, "quantity"))
        if self.quantity < 0 or (self.quantity == 0) != (self.direction == PositionDirection.FLAT):
            raise ForwardValidationError("Position quantity conflicts with direction")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedForward:
    """Contractual determinations at an explicit cutoff, without a mark or present value."""

    instrument: ForwardInstrument
    as_of: datetime
    settlement_price: Decimal | None = None
    obligations: tuple[InstrumentObligation, ...] = ()
    cashflows: tuple[CashFlow, ...] = ()
    unresolved_requirements: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.instrument, ForwardInstrument):
            raise ForwardValidationError("Expected a forward definition")
        object.__setattr__(self, "as_of", UTCTimestamp(self.as_of).value)
        if self.settlement_price is not None:
            object.__setattr__(self, "settlement_price", _exact_decimal(self.settlement_price, "settlement price"))
        for name, kind in (("obligations", InstrumentObligation), ("cashflows", CashFlow),
                           ("unresolved_requirements", str)):
            raw = getattr(self, name)
            if isinstance(raw, str):
                raise ForwardValidationError(f"Invalid {name}")
            values = tuple(raw)
            if not all(isinstance(value, kind) for value in values):
                raise ForwardValidationError(f"Invalid {name}")
            object.__setattr__(self, name, values)
