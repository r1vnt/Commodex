"""Cascading: a delivery-period contract replaced at expiry by shorter maturities.

The cascade map is product configuration. A :class:`CascadeRule` lists
steps that consume the parent's delivery period in order: for example a
calendar year as three single months and then quarters for the rest. No
year, quarter or season pattern is built in; a rule that does not tile the
parent's period exactly is refused.

At expiry every holding in the parent closes at the parent's final
settlement price and the same number of contracts opens in every child at
that same price. Because the children's delivery quantities add up to the
parent's, the notional is unchanged and the cascade creates no profit or
loss. Children keep a reference to the parent both in their metadata and on
every ledger event that opens them.
"""

from __future__ import annotations

import calendar as _calendar
import dataclasses
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType

from ....core.calendar.types import YearMonth
from ...base.types import InstrumentMetadata, InstrumentReference
from ..base import FuturesInstrument, FuturesProduct
from ..enums import ContractVariant, MaturityType, PositionEventKind
from ..exceptions import (
    FuturesValidationError,
    InvalidCascadeError,
    InvalidFuturesContractError,
    InvalidFuturesPriceError,
)
from ..positions.ledger import PositionEvent, PositionLedger
from ..settlement.final import FinalPrice
from ..types import FuturesMaturity

__all__ = [
    "CascadeChild",
    "CascadeMap",
    "CascadePlan",
    "CascadeResult",
    "CascadeRule",
    "CascadeStep",
    "CascadeTransfer",
    "CascadeUnit",
    "apply_cascade",
    "plan_cascade",
]

_DAY = timedelta(days=1)


class CascadeUnit(StrEnum):
    DAY = "day"
    MONTH = "month"


# which maturity types a step may create, by unit and span
def _type_fits(kind: MaturityType, unit: CascadeUnit, span: int) -> bool:
    if unit is CascadeUnit.DAY:
        return (kind in (MaturityType.DAILY, MaturityType.DAILY_PROMPT) and span == 1) or \
            (kind is MaturityType.WEEKLY and span <= 7)
    return {MaturityType.MONTHLY: span == 1, MaturityType.QUARTERLY: span == 3, MaturityType.SEASONAL: span > 1,
            MaturityType.ANNUAL: span == 12}.get(kind, False)


@dataclass(frozen=True, slots=True, kw_only=True)
class CascadeStep:
    """``count`` children of ``span`` units each, listed by ``child_product`` (``count=None``: the rest)."""

    child_product: FuturesProduct
    unit: CascadeUnit
    span: int = 1
    count: int | None = None

    def __post_init__(self):
        object.__setattr__(self, "unit", CascadeUnit(self.unit))
        if not isinstance(self.child_product, FuturesProduct):
            raise FuturesValidationError("A cascade step names the product that lists its children")
        if type(self.span) is not int or self.span < 1:
            raise FuturesValidationError("span is a positive whole number of units")
        if self.count is not None and (type(self.count) is not int or self.count < 1):
            raise FuturesValidationError("count is a positive whole number, or None for the rest of the period")
        if not _type_fits(self.child_product.maturity_type, self.unit, self.span):
            raise FuturesValidationError(
                f"{self.child_product.product_id} lists {self.child_product.maturity_type.value} maturities; "
                f"a step of {self.span} {self.unit.value}(s) cannot create them")


@dataclass(frozen=True, slots=True, kw_only=True)
class CascadeRule:
    """How one parent product's maturities cascade. Product configuration, versioned."""

    rule_id: str
    parent_product_id: str
    steps: tuple[CascadeStep, ...]
    version: int = 1
    effective_from: date | None = None  # applies to parents expiring on or after this date
    source: str = "product configuration"

    def __post_init__(self):
        for name in ("rule_id", "parent_product_id", "source"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise FuturesValidationError(f"{name} is required")
        object.__setattr__(self, "steps", tuple(self.steps))
        if not self.steps or not all(isinstance(s, CascadeStep) for s in self.steps):
            raise FuturesValidationError("A cascade rule has at least one CascadeStep")
        if any(s.count is None for s in self.steps[:-1]):
            raise FuturesValidationError("Only the last step may take the rest of the period")
        if type(self.version) is not int or self.version < 1:
            raise FuturesValidationError("version is a positive whole number")


@dataclass(frozen=True, slots=True, kw_only=True)
class CascadeMap:
    """The cascade rules in force, by parent product."""

    rules: tuple[CascadeRule, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "rules", tuple(self.rules))
        seen = set()
        for rule in self.rules:
            if not isinstance(rule, CascadeRule):
                raise FuturesValidationError("Expected CascadeRule records")
            key = (rule.parent_product_id, rule.effective_from)
            if key in seen:
                raise FuturesValidationError(
                    f"Two cascade rules for {rule.parent_product_id} take effect on {rule.effective_from}")
            seen.add(key)

    def rule_for(self, parent: FuturesInstrument) -> CascadeRule | None:
        """The rule for ``parent``: the latest taking effect by its expiry. None if it does not cascade."""
        expiry = parent.last_trading_date or parent.maturity.start
        candidates = [r for r in self.rules if r.parent_product_id == str(parent.product_id)
                      and (r.effective_from is None or r.effective_from <= expiry)]
        if not candidates:
            return None
        return max(candidates, key=lambda r: (r.effective_from or date.min, r.version))


@dataclass(frozen=True, slots=True, kw_only=True)
class CascadeChild:
    instrument: FuturesInstrument
    parent: InstrumentReference
    step_index: int
    listed: bool  # True if supplied as an existing listing, False if created from the product


@dataclass(frozen=True, slots=True, kw_only=True)
class CascadePlan:
    parent: FuturesInstrument
    rule: CascadeRule
    children: tuple[CascadeChild, ...]
    parent_quantity: Decimal  # per contract, in the size unit
    children_quantity: Decimal
    parent_intervals: int | None  # delivery hours or days, for delivery-period products
    children_intervals: int | None

    @property
    def parent_reference(self) -> InstrumentReference:
        return InstrumentReference(instrument_id=self.parent.instrument_id, role="cascade_parent")

    @property
    def child_instruments(self) -> tuple[FuturesInstrument, ...]:
        return tuple(c.instrument for c in self.children)

    @property
    def unlisted_children(self) -> tuple[CascadeChild, ...]:
        """Children created from their product rather than taken from an exchange listing."""
        return tuple(c for c in self.children if not c.listed)


@dataclass(frozen=True, slots=True, kw_only=True)
class CascadeTransfer:
    account_id: str
    side: str  # "long" or "short"
    contracts: int
    price: Decimal
    parent_notional: Decimal
    children_notional: Decimal

    @property
    def profit_or_loss(self) -> Decimal:
        return self.children_notional - self.parent_notional


@dataclass(frozen=True, slots=True, kw_only=True)
class CascadeResult:
    ledger: PositionLedger
    plan: CascadePlan
    final_price: FinalPrice
    transfers: tuple[CascadeTransfer, ...]
    event_ids: tuple[str, ...]

    @property
    def child_opening_price(self) -> Decimal:
        """The prior price for each child's first variation period."""
        return self.final_price.price


# ------------------------------------------------------------------------------------------------ plan


def _add_months(day: date, months: int) -> date:
    index = day.month - 1 + months
    year, month = day.year + index // 12, index % 12 + 1
    return date(year, month, min(day.day, _calendar.monthrange(year, month)[1]))


def _period(instrument: FuturesInstrument) -> tuple[date, date]:
    delivery = instrument.delivery_terms
    if delivery is not None and delivery.delivery_start is not None:
        return delivery.delivery_start, delivery.delivery_end
    return instrument.maturity.start, instrument.maturity.end


def _maturity(kind: MaturityType, start: date, end: date) -> FuturesMaturity:
    if kind is MaturityType.MONTHLY:
        return FuturesMaturity.monthly(start.year, start.month)
    if kind is MaturityType.QUARTERLY and start.month in (1, 4, 7, 10):
        return FuturesMaturity.quarterly(start.year, (start.month + 2) // 3)
    if kind in (MaturityType.DAILY, MaturityType.DAILY_PROMPT):
        return FuturesMaturity.daily(start, prompt=kind is MaturityType.DAILY_PROMPT)
    return FuturesMaturity(maturity_type=kind, start=start, end=end, contract_month=YearMonth(start.year, start.month))


def _segments(rule: CascadeRule, start: date, end: date) -> list[tuple[int, date, date]]:
    cursor, found = start, []
    for index, step in enumerate(rule.steps):
        made = 0
        while (step.count is None and cursor <= end) or (step.count is not None and made < step.count):
            if cursor > end:
                raise InvalidCascadeError(f"Cascade rule {rule.rule_id} runs past the parent's period")
            if step.unit is CascadeUnit.MONTH:
                finish = _add_months(cursor, step.span) - _DAY
            else:
                finish = cursor + _DAY * (step.span - 1)
            if finish > end:
                raise InvalidFuturesContractError(
                    f"Cascade rule {rule.rule_id}: a child from {cursor} to {finish} overruns the parent's period "
                    f"ending {end}")
            found.append((index, cursor, finish))
            cursor, made = finish + _DAY, made + 1
    if cursor != end + _DAY:
        raise InvalidFuturesContractError(
            f"Cascade rule {rule.rule_id} leaves {cursor} to {end} of the parent's period uncovered")
    return found


def _rules_of(instrument):
    return instrument.variant(ContractVariant.DELIVERY_PERIOD)


def _same_basis(parent: FuturesInstrument, child: FuturesInstrument) -> None:
    a, b = parent.economics, child.economics
    for name in ("currency", "quotation_unit", "price_scale", "size_unit"):
        if getattr(a, name) != getattr(b, name):
            raise InvalidFuturesContractError(
                f"{child.instrument_id} has {name} {getattr(b, name)}, the parent {getattr(a, name)}; a cascade opens "
                "children at the parent's price, so both must be quoted and sized alike")
    parent_rules, child_rules = _rules_of(parent), _rules_of(child)
    if (parent_rules is None) != (child_rules is None):
        raise InvalidFuturesContractError(f"{child.instrument_id} and its parent are not both delivery-period contracts")
    if parent_rules is not None:
        for name in ("rate", "rate_unit", "interval", "quantity_unit", "timezone", "shape", "day_start_hour"):
            if getattr(parent_rules, name) != getattr(child_rules, name):
                raise InvalidFuturesContractError(
                    f"{child.instrument_id} delivers with a different {name} from its parent")


def plan_cascade(parent: FuturesInstrument, cascade_map: CascadeMap | CascadeRule, *,
                 lifecycle_for: Callable[[FuturesProduct, FuturesMaturity], object] | None = None,
                 listed: Iterable[FuturesInstrument] = ()) -> CascadePlan:
    """The children ``parent`` cascades into, checked to preserve its delivery quantity exactly.

    Children already listed are taken from ``listed``; any others are
    created from their product with ``lifecycle_for(product, maturity)``.
    """
    if not isinstance(parent, FuturesInstrument):
        raise FuturesValidationError("Expected a listed FuturesInstrument")
    rule = cascade_map if isinstance(cascade_map, CascadeRule) else cascade_map.rule_for(parent)
    if rule is None:
        raise FuturesValidationError(f"{parent.product_id} has no cascade rule; it settles at expiry")
    if rule.parent_product_id != str(parent.product_id):
        raise FuturesValidationError(f"Cascade rule {rule.rule_id} is for {rule.parent_product_id}, "
                                     f"not {parent.product_id}")
    reference = InstrumentReference(instrument_id=parent.instrument_id, role="cascade_parent")
    existing = {(str(i.product_id), i.maturity.start, i.maturity.end): i for i in listed}
    start, end = _period(parent)
    children = []
    for index, child_start, child_end in _segments(rule, start, end):
        product = rule.steps[index].child_product
        maturity = _maturity(product.maturity_type, child_start, child_end)
        instrument = existing.get((str(product.product_id), maturity.start, maturity.end))
        was_listed = instrument is not None
        if instrument is None:
            if lifecycle_for is None:
                raise FuturesValidationError(f"{product.product_id} {maturity.name} is not listed; "
                                             "pass lifecycle_for to create it")
            base = product.metadata or InstrumentMetadata()
            metadata = dataclasses.replace(base, attributes=MappingProxyType({
                **dict(base.attributes), "cascaded_from": str(parent.instrument_id), "cascade_rule": rule.rule_id,
                "cascade_rule_version": rule.version, "listing_status": "created_for_cascade"}))
            instrument = product.create_instrument(maturity=maturity, lifecycle=lifecycle_for(product, maturity),
                                                   metadata=metadata)
        _same_basis(parent, instrument)
        children.append(CascadeChild(instrument=instrument, parent=reference, step_index=index, listed=was_listed))
    parent_quantity = parent.economics.contract_size
    children_quantity = sum((c.instrument.economics.contract_size for c in children), Decimal(0))
    parent_rules = _rules_of(parent)
    parent_intervals = children_intervals = None
    if parent_rules is not None:
        parent_intervals = parent_rules.intervals(start, end)
        children_intervals = sum(parent_rules.intervals(*_period(c.instrument)) for c in children)
    if children_quantity != parent_quantity or parent_intervals != children_intervals:
        raise InvalidFuturesContractError(
            f"{parent.instrument_id} delivers {parent_quantity} {parent.economics.size_unit} per contract but its "
            f"children deliver {children_quantity}; a cascade must preserve the delivery quantity")
    return CascadePlan(parent=parent, rule=rule, children=tuple(children), parent_quantity=parent_quantity,
                       children_quantity=children_quantity, parent_intervals=parent_intervals,
                       children_intervals=children_intervals)


# ----------------------------------------------------------------------------------------------- apply


def apply_cascade(ledger: PositionLedger, plan: CascadePlan, final: FinalPrice, *, at: datetime,
                  recorded_at: datetime | None = None, prefix: str = "CASC", complete: bool = True,
                  allow_unlisted: bool = False) -> CascadeResult:
    """Close every parent holding at the final price and open the same contracts in every child at that price.

    Positions only move into children the exchange has listed. A child
    created from its product (not yet confirmed as listed) is refused unless
    ``allow_unlisted`` is set, for example in simulation.
    """
    parent = plan.parent
    if plan.unlisted_children and not allow_unlisted:
        names = ", ".join(str(c.instrument.instrument_id) for c in plan.unlisted_children)
        raise FuturesValidationError(f"Children not confirmed as listed: {names}. Pass their listings to "
                                     "plan_cascade, or allow_unlisted=True to cascade into them anyway")
    if not isinstance(final, FinalPrice) or final.instrument_id != str(parent.instrument_id):
        raise InvalidFuturesPriceError(f"A cascade needs {parent.instrument_id}'s final price record")
    if not final.is_final or final.price is None:
        raise InvalidFuturesPriceError("The parent's final price is an estimate; the cascade waits for the final value")
    recorded = recorded_at or at
    if final.received_at > recorded:
        raise InvalidFuturesPriceError("The final price was not yet received when the cascade was processed")
    price = final.price
    events, transfers = [], []
    for holding in ledger.open_holdings(parent, at):
        for size, side, sign in ((holding.long_contracts, "long", 1), (holding.short_contracts, "short", -1)):
            if not size:
                continue
            account = holding.account_id
            events.append(PositionEvent(
                event_id=f"{prefix}:{parent.instrument_id}:{account}:{side}", kind=PositionEventKind.CASCADE_OUT,
                account_id=account, instrument=parent, occurred_at=at, recorded_at=recorded, contracts=-sign * size,
                effect=ledger._effect(account, "close"), price=price, note=f"cascade {plan.rule.rule_id}"))
            for child in plan.children:
                events.append(PositionEvent(
                    event_id=f"{prefix}:{child.instrument.instrument_id}:{account}:{side}",
                    kind=PositionEventKind.CASCADE_IN, account_id=account, instrument=child.instrument,
                    occurred_at=at, recorded_at=recorded, contracts=sign * size,
                    effect=ledger._effect(account, "open"), price=price, related=child.parent,
                    note=f"cascaded from {parent.instrument_id}"))
            parent_notional = parent.economics.notional(price, size)
            children_notional = sum((c.instrument.economics.notional(price, size) for c in plan.children), Decimal(0))
            if parent_notional != children_notional:
                raise InvalidFuturesContractError(
                    f"Cascading {size} {side} contracts would change the notional from {parent_notional} to "
                    f"{children_notional}; a cascade creates no profit or loss")
            transfers.append(CascadeTransfer(account_id=str(account), side=side, contracts=size, price=price,
                                             parent_notional=parent_notional, children_notional=children_notional))
    if events:
        ledger = ledger.append(*events)
    if complete:
        ledger = ledger.complete_expiry(parent, at=recorded)
    return CascadeResult(ledger=ledger, plan=plan, final_price=final, transfers=tuple(transfers),
                         event_ids=tuple(e.event_id for e in events))
