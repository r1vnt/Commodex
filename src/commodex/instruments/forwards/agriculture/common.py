"""Shared terms for agricultural forwards: arrangements, basis contracts and production.

**16.2 Classification comes from the economic components.** An
:class:`EconomicComponents` record states what the contract actually fixes,
defers, averages, links to production or leaves optional.
:func:`classify_arrangement` derives the arrangement labels from it (one
contract can be, say, both a basis contract and production-linked). A
minimum-price agreement is a forward plus a price floor: it must carry an
:class:`~..flexibility.EmbeddedOptionReference` of kind ``price``, so it can
never be treated as an ordinary linear forward. Quantity flexibility must
likewise reference its volume or swing right.

**16.3 Basis contracts.** :class:`BasisContract` holds the agreed terms
``P = F_reference + B_agreed`` with either side, both, or neither fixed at
trade. Later events (reference pricings, a basis fixing, reference rolls and
delivery-period changes) are supplied, never inferred, and
:func:`basis_position` replays them to a date. The benchmark contract and the
physical delivery obligation are separate references: rolling the reference
never moves delivery, and changing delivery never rolls the reference.

**16.4 Production and harvest.** :class:`ProductionTerms` describe a
production-linked or minimum commitment; :func:`assess_production` compares a
supplied :class:`HarvestOutcome`, deliveries and replacement supply against
it. Crop forecasting is out of scope: only actual, supplied outcomes are
assessed.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType

from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from .._checks import aware as _aware
from ..commodity import (
    CommodityForward,
    QualityCheck,
    QualityLimit,
    check_quality,
    fraction,
    references,
)
from ..exceptions import ForwardValidationError, MissingForwardInputError
from ..flexibility.embedded_options import EmbeddedOptionKind, EmbeddedOptionReference
from ..quantities.fixed import QuantityAmount

__all__ = [
    "AgriculturalForward",
    "ArrangementClassification",
    "BasisContract",
    "BasisEvent",
    "BasisFixing",
    "BasisPosition",
    "BasisStatus",
    "DeliveryPeriodChange",
    "EconomicComponents",
    "HarvestOutcome",
    "PricingArrangement",
    "ProductionAssessment",
    "ProductionTerms",
    "ReferencePricing",
    "ReferenceRoll",
    "ReplacementSupply",
    "RolloverRule",
    "ShortfallRemedy",
    "assess_production",
    "basis_position",
    "classify_arrangement",
]


def _quantity(value, name: str) -> QuantityAmount:
    if not isinstance(value, QuantityAmount) or value.magnitude < 0:
        raise ForwardValidationError(f"{name} must be a non-negative quantity")
    return value


# --------------------------------------------------------------------------- 16.2 arrangements


class PricingArrangement(StrEnum):
    FIXED_PRICE = "fixed_price"
    BASIS = "basis"
    HEDGE_TO_ARRIVE = "hedge_to_arrive"
    DELAYED_PRICING = "delayed_pricing"
    PRICE_TO_BE_FIXED = "price_to_be_fixed"
    MINIMUM_PRICE = "minimum_price"
    AVERAGE_PRICE = "average_price"
    PRODUCTION_LINKED = "production_linked"
    QUANTITY_FLEXIBLE = "quantity_flexible"


@dataclass(frozen=True, slots=True, kw_only=True)
class EconomicComponents:
    """What the contract fixes, defers, averages or leaves optional.

    ``reference_fixed`` / ``basis_fixed``: whether the benchmark price and the
    differential are agreed at trade. ``delivered_before_pricing``: title
    passes before any price is set (delayed pricing). ``pricing_by_call``: a
    party fixes the reference later by its own call (price-to-be-fixed).
    ``reference_averaged``: the reference is an average over a window.
    ``minimum_price``: a guaranteed floor, which needs a ``price`` option
    reference. ``quantity_flexible`` needs a volume or swing option reference.
    """

    reference_fixed: bool
    basis_fixed: bool
    delivered_before_pricing: bool = False
    pricing_by_call: bool = False
    reference_averaged: bool = False
    production_linked: bool = False
    quantity_flexible: bool = False
    minimum_price: Decimal | None = None
    options: tuple[EmbeddedOptionReference, ...] = ()

    def __post_init__(self):
        for name in ("reference_fixed", "basis_fixed", "delivered_before_pricing", "pricing_by_call",
                     "reference_averaged", "production_linked", "quantity_flexible"):
            if type(getattr(self, name)) is not bool:
                raise ForwardValidationError(f"State {name} explicitly")
        options = tuple(self.options)
        if any(not isinstance(o, EmbeddedOptionReference) for o in options):
            raise ForwardValidationError("Expected embedded option references")
        object.__setattr__(self, "options", options)
        if self.minimum_price is not None:
            object.__setattr__(self, "minimum_price", _exact_decimal(self.minimum_price, "minimum price"))
            if not self._has(EmbeddedOptionKind.PRICE):
                raise ForwardValidationError(
                    "A minimum price is an embedded price option: reference it (kind 'price')")
        if self.quantity_flexible and not self._has(EmbeddedOptionKind.VOLUME, EmbeddedOptionKind.SWING):
            raise ForwardValidationError("Quantity flexibility must reference its volume or swing right")
        if self.reference_fixed and (self.pricing_by_call or self.reference_averaged):
            raise ForwardValidationError("A reference fixed at trade is neither called nor averaged later")
        if self.delivered_before_pricing and self.reference_fixed and self.basis_fixed:
            raise ForwardValidationError("Delayed pricing leaves the price open at delivery")

    def _has(self, *kinds) -> bool:
        return any(o.kind in kinds for o in self.options)


@dataclass(frozen=True, slots=True)
class ArrangementClassification:
    arrangements: tuple[PricingArrangement, ...]
    linear: bool
    options: tuple[EmbeddedOptionReference, ...]

    def __contains__(self, item) -> bool:
        return PricingArrangement(item) in self.arrangements


def classify_arrangement(components: EconomicComponents) -> ArrangementClassification:
    """The arrangement labels the components imply, and whether the contract is linear."""
    if not isinstance(components, EconomicComponents):
        raise ForwardValidationError("Expected economic components")
    c, labels = components, []
    if c.delivered_before_pricing:
        labels.append(PricingArrangement.DELAYED_PRICING)
    elif c.reference_fixed and c.basis_fixed:
        labels.append(PricingArrangement.FIXED_PRICE)
    elif c.basis_fixed:
        labels.append(PricingArrangement.PRICE_TO_BE_FIXED if c.pricing_by_call else PricingArrangement.BASIS)
    elif c.reference_fixed:
        labels.append(PricingArrangement.HEDGE_TO_ARRIVE)
    if c.reference_averaged:
        labels.append(PricingArrangement.AVERAGE_PRICE)
    if c.minimum_price is not None:
        labels.append(PricingArrangement.MINIMUM_PRICE)
    if c.production_linked:
        labels.append(PricingArrangement.PRODUCTION_LINKED)
    if c.quantity_flexible:
        labels.append(PricingArrangement.QUANTITY_FLEXIBLE)
    if not labels:
        raise ForwardValidationError("Neither price component is fixed and no deferred pricing route is stated")
    return ArrangementClassification(tuple(labels), not c.options, c.options)


# --------------------------------------------------------------------------- 16.3 basis contracts


class BasisStatus(StrEnum):
    UNPRICED = "unpriced"
    BASIS_FIXED = "basis_fixed"
    REFERENCE_FIXED = "reference_fixed"
    PARTIALLY_PRICED = "partially_priced"
    FULLY_PRICED = "fully_priced"


@dataclass(frozen=True, slots=True, kw_only=True)
class RolloverRule:
    """Rolling the reference is permitted only into the listed contracts, in order, by ``holder``.

    ``roll_unpriced_remainder`` lets the holder roll the still-unpriced
    quantity after partial pricing. Priced lots keep the reference they were
    priced against and the basis in force when they priced; the roll spread
    and fee apply only to the rolled share, so the reported basis and fee are
    quantity-weighted across tranches.
    """

    holder: str
    eligible_contracts: tuple[str, ...]
    deadline: datetime | None = None
    roll_unpriced_remainder: bool = False

    def __post_init__(self):
        object.__setattr__(self, "holder", _text(self.holder, "holder"))
        contracts = references(self.eligible_contracts, "benchmark contract")
        if len(contracts) < 2 or len(set(contracts)) != len(contracts):
            raise ForwardValidationError("List at least two distinct benchmark contracts in roll order")
        object.__setattr__(self, "eligible_contracts", contracts)
        if self.deadline is not None:
            _aware(self.deadline, "roll deadline")


@dataclass(frozen=True, slots=True, kw_only=True)
class BasisContract:
    """``P = F_reference + B_agreed`` for a quantity of a physical delivery obligation.

    ``reference_contract`` names the benchmark (a futures contract month or
    other benchmark id); ``delivery_obligation_id`` names the physical
    obligation. Either price side may be fixed at trade or left open.
    """

    contract_id: str
    delivery_obligation_id: str
    reference_contract: str
    quantity: QuantityAmount
    currency: str
    delivery_start: date
    delivery_end: date
    basis: Decimal | None = None
    reference_price: Decimal | None = None
    pricing_deadline: datetime | None = None
    rollover: RolloverRule | None = None

    def __post_init__(self):
        for name in ("contract_id", "delivery_obligation_id", "reference_contract", "currency"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        if not isinstance(self.quantity, QuantityAmount) or self.quantity.magnitude <= 0:
            raise ForwardValidationError("A basis contract covers a positive quantity")
        if self.delivery_end < self.delivery_start:
            raise ForwardValidationError("The delivery period ends before it starts")
        for name in ("basis", "reference_price"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, _exact_decimal(getattr(self, name), name))
        if self.pricing_deadline is not None:
            _aware(self.pricing_deadline, "pricing deadline")
        if self.rollover is not None:
            if not isinstance(self.rollover, RolloverRule):
                raise ForwardValidationError("Expected a rollover rule")
            if self.reference_contract not in self.rollover.eligible_contracts:
                raise ForwardValidationError("The reference contract must be in the roll sequence")


@dataclass(frozen=True, slots=True, kw_only=True)
class ReferencePricing:
    """A (partial) pricing of ``quantity`` against the then-current reference contract."""

    pricing_id: str
    priced_at: datetime
    quantity: QuantityAmount
    price: Decimal
    reference_contract: str

    def __post_init__(self):
        object.__setattr__(self, "pricing_id", _text(self.pricing_id, "pricing id"))
        _aware(self.priced_at, "priced_at")
        if not isinstance(self.quantity, QuantityAmount) or self.quantity.magnitude <= 0:
            raise ForwardValidationError("A pricing covers a positive quantity")
        object.__setattr__(self, "price", _exact_decimal(self.price, "reference price"))
        object.__setattr__(self, "reference_contract", _text(self.reference_contract, "reference contract"))

    @property
    def at(self) -> datetime:
        return self.priced_at


@dataclass(frozen=True, slots=True, kw_only=True)
class BasisFixing:
    fixed_at: datetime
    basis: Decimal

    def __post_init__(self):
        _aware(self.fixed_at, "fixed_at")
        object.__setattr__(self, "basis", _exact_decimal(self.basis, "basis"))

    @property
    def at(self) -> datetime:
        return self.fixed_at


@dataclass(frozen=True, slots=True, kw_only=True)
class ReferenceRoll:
    """Unpriced quantity moves to a later benchmark contract.

    ``spread`` is ``F_from - F_to`` at the roll. A fixed basis absorbs it
    (``B + spread``); a fixed reference instead moves by ``-spread``, so the
    flat price is unchanged. ``fee`` is a signed per-unit adjustment to the
    purchase price.
    """

    rolled_at: datetime
    party: str
    from_contract: str
    to_contract: str
    spread: Decimal
    fee: Decimal = Decimal(0)

    def __post_init__(self):
        _aware(self.rolled_at, "rolled_at")
        for name in ("party", "from_contract", "to_contract"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        object.__setattr__(self, "spread", _exact_decimal(self.spread, "roll spread"))
        object.__setattr__(self, "fee", _exact_decimal(self.fee, "roll fee"))

    @property
    def at(self) -> datetime:
        return self.rolled_at


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryPeriodChange:
    """A revised delivery period for the physical obligation, with any agreed basis adjustment."""

    changed_at: datetime
    delivery_start: date
    delivery_end: date
    basis_adjustment: Decimal = Decimal(0)
    reference: str = ""

    def __post_init__(self):
        _aware(self.changed_at, "changed_at")
        if self.delivery_end < self.delivery_start:
            raise ForwardValidationError("The delivery period ends before it starts")
        object.__setattr__(self, "basis_adjustment", _exact_decimal(self.basis_adjustment, "basis adjustment"))

    @property
    def at(self) -> datetime:
        return self.changed_at


BasisEvent = ReferencePricing | BasisFixing | ReferenceRoll | DeliveryPeriodChange


@dataclass(frozen=True, slots=True)
class BasisPosition:
    status: BasisStatus
    reference_contract: str
    delivery_obligation_id: str
    delivery_start: date
    delivery_end: date
    basis: Decimal | None
    reference_price: Decimal | None
    priced: QuantityAmount
    unpriced: QuantityAmount
    adjustments: Decimal
    overdue: bool
    pricings: tuple[ReferencePricing, ...]

    @property
    def purchase_price(self) -> Decimal | None:
        """``reference + basis + adjustments`` once both are determined for the whole quantity."""
        if self.status is not BasisStatus.FULLY_PRICED:
            return None
        return self.reference_price + self.basis + self.adjustments


def basis_position(contract: BasisContract, events: Iterable[BasisEvent], *, as_of: datetime) -> BasisPosition:
    """Replay the supplied events (in time order) up to ``as_of``."""
    if not isinstance(contract, BasisContract):
        raise ForwardValidationError("Expected a basis contract")
    _aware(as_of, "as_of")
    items = sorted((e for e in events if e.at <= as_of), key=lambda e: e.at)
    if any(not isinstance(e, ReferencePricing | BasisFixing | ReferenceRoll | DeliveryPeriodChange) for e in items):
        raise ForwardValidationError("Expected basis contract events")
    basis, fixed_reference = contract.basis, contract.reference_price
    current, start, end = contract.reference_contract, contract.delivery_start, contract.delivery_end
    priced, pricings, adjustments = QuantityAmount.zero(contract.quantity.unit), [], Decimal(0)
    for event in items:
        if contract.pricing_deadline is not None and event.at > contract.pricing_deadline and isinstance(
                event, ReferencePricing | BasisFixing):
            raise ForwardValidationError("Priced after the pricing deadline")
        if isinstance(event, ReferencePricing):
            if fixed_reference is not None:
                raise ForwardValidationError("The reference price was fixed at trade")
            if event.reference_contract != current:
                raise ForwardValidationError(f"Pricing must observe the current reference {current}")
            priced = priced + contract.quantity.compatible(event.quantity)
            if priced.exact > contract.quantity.exact:
                raise ForwardValidationError("Priced quantity exceeds the contract quantity")
            pricings.append(event)
        elif isinstance(event, BasisFixing):
            if basis is not None:
                raise ForwardValidationError("The basis is already fixed")
            basis = event.basis
        elif isinstance(event, ReferenceRoll):
            rule = contract.rollover
            if rule is None:
                raise ForwardValidationError("The contract does not permit rolling the reference")
            if event.party != rule.holder:
                raise ForwardValidationError(f"Only {rule.holder} may roll the reference")
            if rule.deadline is not None and event.at > rule.deadline:
                raise ForwardValidationError("Rolled after the roll deadline")
            order = rule.eligible_contracts
            if event.from_contract != current or event.to_contract not in order or (
                    order.index(event.to_contract) <= order.index(current)):
                raise ForwardValidationError("A roll moves the current reference to a later eligible contract")
            if pricings and not rule.roll_unpriced_remainder:
                raise ForwardValidationError("Priced quantity cannot be rolled; roll before partial pricing")
            share = (contract.quantity - priced).exact / contract.quantity.exact
            if share == 0:
                raise ForwardValidationError("Nothing is left unpriced to roll")
            weight = Decimal(share.numerator) / Decimal(share.denominator)
            if basis is not None:
                basis += event.spread * weight
            elif fixed_reference is not None:
                fixed_reference -= event.spread
            current = event.to_contract
            adjustments += event.fee * weight
        else:
            start, end = event.delivery_start, event.delivery_end
            if event.basis_adjustment:
                if basis is None:
                    raise ForwardValidationError("A basis adjustment needs a fixed basis")
                basis += event.basis_adjustment
    reference = fixed_reference
    if fixed_reference is not None:
        priced = contract.quantity
    elif pricings and priced.exact == contract.quantity.exact:
        total = sum((p.price * p.quantity.magnitude for p in pricings), Decimal(0))
        reference = total / contract.quantity.magnitude
    unpriced = contract.quantity - priced
    reference_done = unpriced.is_zero()
    if reference_done and basis is not None:
        status = BasisStatus.FULLY_PRICED
    elif reference_done:
        status = BasisStatus.REFERENCE_FIXED
    elif pricings:
        status = BasisStatus.PARTIALLY_PRICED
    elif basis is not None:
        status = BasisStatus.BASIS_FIXED
    else:
        status = BasisStatus.UNPRICED
    overdue = bool(contract.pricing_deadline and as_of > contract.pricing_deadline
                   and status is not BasisStatus.FULLY_PRICED)
    return BasisPosition(status, current, contract.delivery_obligation_id, start, end, basis, reference, priced,
                         unpriced, adjustments, overdue, tuple(pricings))


# --------------------------------------------------------------------------- 16.4 production and harvest


class ShortfallRemedy(StrEnum):
    REPLACEMENT_SUPPLY = "replacement_supply"
    CARRY_FORWARD = "carry_forward"
    CASH_COMPENSATION = "cash_compensation"
    PRICE_REDUCTION = "price_reduction"
    TERMINATION = "termination"


@dataclass(frozen=True, slots=True, kw_only=True)
class ProductionTerms:
    """A commitment tied to a future crop or production run.

    ``production_share`` commits a fraction of what is actually harvested
    (a conditional, production-linked obligation); ``minimum`` is a fixed
    floor; with both, the larger applies, capped by ``maximum``.
    ``excused_causes`` lists the causes that reduce the obligation (drought,
    force majeure...). ``remedies`` are the contractual remedies for any
    remaining shortfall.
    """

    harvest_start: date
    harvest_end: date
    locations: frozenset[str] = frozenset()
    minimum: QuantityAmount | None = None
    maximum: QuantityAmount | None = None
    production_share: Decimal | None = None
    excused_causes: frozenset[str] = frozenset()
    remedies: tuple[ShortfallRemedy, ...] = ()
    replacement_origins: frozenset[str] | None = None
    quality: tuple[QualityLimit, ...] = ()

    def __post_init__(self):
        if self.harvest_end < self.harvest_start:
            raise ForwardValidationError("The harvest period ends before it starts")
        object.__setattr__(self, "locations", frozenset(_text(x, "location") for x in self.locations))
        object.__setattr__(self, "excused_causes", frozenset(_text(x, "cause") for x in self.excused_causes))
        object.__setattr__(self, "remedies", tuple(dict.fromkeys(ShortfallRemedy(r) for r in self.remedies)))
        for name in ("minimum", "maximum"):
            if getattr(self, name) is not None:
                _quantity(getattr(self, name), name)
        if self.production_share is not None:
            share = fraction(self.production_share, "production share")
            if share == 0:
                raise ForwardValidationError("A production share must be positive")
            object.__setattr__(self, "production_share", share)
        if self.minimum is None and self.production_share is None:
            raise ForwardValidationError("Give a minimum quantity, a production share, or both")
        if self.minimum is not None and self.maximum is not None and (
                self.minimum.exact > self.minimum.compatible(self.maximum).exact):
            raise ForwardValidationError("The minimum exceeds the maximum")
        if self.replacement_origins is not None:
            if ShortfallRemedy.REPLACEMENT_SUPPLY not in self.remedies:
                raise ForwardValidationError("Replacement origins need a replacement-supply remedy")
            object.__setattr__(self, "replacement_origins", frozenset(self.replacement_origins))
        object.__setattr__(self, "quality", tuple(self.quality))
        if any(not isinstance(q, QualityLimit) for q in self.quality):
            raise ForwardValidationError("Expected quality limits")


@dataclass(frozen=True, slots=True, kw_only=True)
class HarvestOutcome:
    """The actual harvest, as supplied: quantity, place, date, quality and excused losses."""

    harvested: QuantityAmount
    location: str
    harvested_on: date
    measurements: Mapping[str, object] = field(default_factory=dict)
    excused: Mapping[str, QuantityAmount] = field(default_factory=dict)
    evidence_reference: str = ""

    def __post_init__(self):
        _quantity(self.harvested, "harvested quantity")
        object.__setattr__(self, "location", _text(self.location, "location"))
        object.__setattr__(self, "measurements", MappingProxyType(dict(self.measurements)))
        excused = {_text(k, "cause"): _quantity(v, "excused quantity") for k, v in dict(self.excused).items()}
        object.__setattr__(self, "excused", MappingProxyType(excused))


@dataclass(frozen=True, slots=True, kw_only=True)
class ReplacementSupply:
    supply_id: str
    quantity: QuantityAmount
    origin: str

    def __post_init__(self):
        object.__setattr__(self, "supply_id", _text(self.supply_id, "supply id"))
        _quantity(self.quantity, "replacement quantity")
        object.__setattr__(self, "origin", _text(self.origin, "origin"))


@dataclass(frozen=True, slots=True)
class ProductionAssessment:
    obligation: QuantityAmount
    excused: QuantityAmount
    delivered: QuantityAmount
    replacement: QuantityAmount
    shortfall: QuantityAmount
    remedies: tuple[ShortfallRemedy, ...]
    eligible_location: bool
    harvest_in_period: bool
    quality: QualityCheck
    problems: tuple[str, ...]


def assess_production(terms: ProductionTerms, outcome: HarvestOutcome, *, delivered: QuantityAmount,
                      replacements: Iterable[ReplacementSupply] = ()) -> ProductionAssessment:
    """The obligation the actual harvest creates, and any shortfall after excuses and replacement."""
    if not isinstance(terms, ProductionTerms) or not isinstance(outcome, HarvestOutcome):
        raise ForwardValidationError("Expected production terms and a harvest outcome")
    unit = outcome.harvested.unit
    zero = QuantityAmount.zero(unit)
    problems = []
    eligible = not terms.locations or outcome.location in terms.locations
    if not eligible:
        problems.append(f"harvest location {outcome.location} is not an eligible production location")
    in_period = terms.harvest_start <= outcome.harvested_on <= terms.harvest_end
    if not in_period:
        problems.append("harvested outside the expected harvest period")
    linked = outcome.harvested.scaled(terms.production_share) if terms.production_share is not None else None
    # Production from an ineligible location cannot fill a production-linked commitment.
    if linked is not None and not eligible:
        linked = zero
    obligation = linked or zero
    if terms.minimum is not None:
        minimum = terms.minimum.to(unit)
        obligation = minimum if linked is None or minimum.exact > linked.exact else linked
    if terms.maximum is not None and obligation.exact > terms.maximum.to(unit).exact:
        obligation = terms.maximum.to(unit)
    excused = zero
    for cause, amount in outcome.excused.items():
        if cause not in terms.excused_causes:
            problems.append(f"{cause} is not an excused cause")
            continue
        excused = excused + amount.to(unit)
    if excused.exact > obligation.exact:
        excused = obligation
    replacement = zero
    for supply in replacements:
        if not isinstance(supply, ReplacementSupply):
            raise ForwardValidationError("Expected replacement supplies")
        if ShortfallRemedy.REPLACEMENT_SUPPLY not in terms.remedies:
            raise ForwardValidationError("The contract does not provide for replacement supply")
        if terms.replacement_origins is not None and supply.origin not in terms.replacement_origins:
            problems.append(f"replacement {supply.supply_id} is from an ineligible origin")
            continue
        replacement = replacement + supply.quantity.to(unit)
    delivered = _quantity(delivered, "delivered quantity").to(unit)
    remaining = obligation.exact - excused.exact - delivered.exact - replacement.exact
    shortfall = QuantityAmount.from_fraction(max(remaining, 0), unit)
    quality = check_quality(terms.quality, outcome.measurements)
    if terms.quality and quality.conforms is None:
        raise MissingForwardInputError(f"Missing harvest quality measurements {list(quality.missing)}")
    return ProductionAssessment(obligation, excused, delivered, replacement, shortfall,
                                terms.remedies if not shortfall.is_zero() else (), eligible, in_period,
                                quality, tuple(problems))


# --------------------------------------------------------------------------- wrapper


@dataclass(frozen=True, slots=True, kw_only=True)
class AgriculturalForward(CommodityForward):
    """An agricultural forward: crop year, eligible origins, quality, arrangement and production terms."""

    crop_year: int | str | None = None
    origins: frozenset[str] = frozenset()
    quality: tuple[QualityLimit, ...] = ()
    arrangement: EconomicComponents | None = None
    production: ProductionTerms | None = None

    def __post_init__(self):
        CommodityForward.__post_init__(self)
        if isinstance(self.crop_year, str):
            object.__setattr__(self, "crop_year", _text(self.crop_year, "crop year"))
        elif self.crop_year is not None and (type(self.crop_year) is not int or not 1900 <= self.crop_year <= 9999):
            raise ForwardValidationError("Invalid crop year")
        object.__setattr__(self, "origins", frozenset(_text(o, "origin") for o in self.origins))
        object.__setattr__(self, "quality", tuple(self.quality))
        if any(not isinstance(q, QualityLimit) for q in self.quality):
            raise ForwardValidationError("Expected quality limits")
        if self.arrangement is not None and not isinstance(self.arrangement, EconomicComponents):
            raise ForwardValidationError("Expected economic components")
        if self.production is not None:
            if not isinstance(self.production, ProductionTerms):
                raise ForwardValidationError("Expected production terms")
            self.require_physical("Production-linked delivery")

    def classification(self) -> ArrangementClassification:
        if self.arrangement is None:
            raise MissingForwardInputError("No economic components were supplied")
        return classify_arrangement(self.arrangement)

    def check_origin(self, origin: str) -> None:
        if self.origins and origin not in self.origins:
            raise ForwardValidationError(f"Origin {origin} is not eligible")

    def check_quality(self, measurements: Mapping[str, object]) -> QualityCheck:
        return check_quality(self.quality, measurements)
