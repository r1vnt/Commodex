"""Fungibility: when two futures positions offset, and declared conversions between contracts.

Two trades offset only if the instrument, the account and the clearing house
all match. Similar contracts on different venues never offset by default,
even with the same product code. The exceptions are declared, never
inferred: a :class:`FungibilityRule` states that one product offsets or
converts into another at a fixed ratio, at a named clearing house, and whether
across venues.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from ..enums import ContractVariant
from ..exceptions import FuturesValidationError, InvalidFuturesQuantityError
from ..identifiers import ClearingHouseId, ContractIdentity, ProductId
from ..types import exact_decimal

__all__ = ["FungibilityRule", "OffsetDecision", "can_offset", "clearing_house_of", "convert_contracts",
           "rules_from_size_variants"]


@dataclass(frozen=True, slots=True, kw_only=True)
class FungibilityRule:
    """A declared exception: ``from_product`` positions offset or convert into ``to_product``.

    ``ratio`` is ``to_product`` contracts per ``from_product`` contract (0.1
    for a micro contract worth a tenth of the standard one). ``offsets``
    lets positions net directly (as one position); ``converts`` lets a
    holder convert whole multiples. The rule holds only at
    ``clearing_house_id`` (when given), for the same maturity, and across
    venues only if ``cross_venue``.
    """

    from_product: ProductId
    to_product: ProductId
    ratio: Decimal
    clearing_house_id: ClearingHouseId | None = None
    offsets: bool = False
    converts: bool = True
    cross_venue: bool = False
    description: str = ""

    def __post_init__(self):
        object.__setattr__(self, "from_product", ProductId(self.from_product))
        object.__setattr__(self, "to_product", ProductId(self.to_product))
        if self.from_product == self.to_product:
            raise FuturesValidationError("A fungibility rule links two different products")
        object.__setattr__(self, "ratio", exact_decimal(self.ratio, "ratio", positive=True, allow_zero=False))
        if self.clearing_house_id is not None:
            object.__setattr__(self, "clearing_house_id", ClearingHouseId(self.clearing_house_id))
        if not (self.offsets or self.converts):
            raise FuturesValidationError("A rule lets positions offset, convert, or both")

    def links(self, a: ContractIdentity, b: ContractIdentity) -> bool:
        products = {a.product_id, b.product_id}
        return products == {self.from_product, self.to_product} and a.maturity == b.maturity \
            and (self.cross_venue or a.venue_id == b.venue_id)


@dataclass(frozen=True, slots=True, kw_only=True)
class OffsetDecision:
    allowed: bool
    reasons: tuple[str, ...] = ()
    rule: FungibilityRule | None = None

    def __bool__(self) -> bool:
        return self.allowed


def clearing_house_of(trade) -> str | None:
    """The clearing house a trade is registered at: the trade's own record, else the contract's convention."""
    if trade.cleared_with is not None:
        return trade.cleared_with.party_id
    house = trade.instrument.conventions.clearing_house_id
    return None if house is None else str(house)


def can_offset(a, b, rules: Iterable[FungibilityRule] = ()) -> OffsetDecision:
    """Whether trades ``a`` and ``b`` (FuturesTrade) can offset each other.

    Same contract identity, account and clearing house is required; a
    declared rule with ``offsets`` can stand in for the same contract.
    """
    reasons = []
    if a.account_id != b.account_id:
        reasons.append(f"different accounts ({a.account_id}, {b.account_id})")
    house_a, house_b = clearing_house_of(a), clearing_house_of(b)
    if house_a is None or house_b is None:
        reasons.append("the clearing house is not known for both trades")
    elif house_a != house_b:
        reasons.append(f"different clearing houses ({house_a}, {house_b})")
    left, right = ContractIdentity.of(a.instrument), ContractIdentity.of(b.instrument)
    rule = None
    if left != right:
        rule = next((r for r in rules if r.offsets and r.links(left, right)
                     and (r.clearing_house_id is None or r.clearing_house_id == house_a)), None)
        if rule is None:
            if left.venue_id != right.venue_id:
                reasons.append(f"different venues ({left.venue_id}, {right.venue_id})")
            reasons.append(f"different contracts ({left.key}, {right.key})")
    return OffsetDecision(allowed=not reasons, reasons=tuple(reasons), rule=rule)


def convert_contracts(from_instrument, contracts: int, to_instrument, rules: Iterable[FungibilityRule], *,
                      clearing_house_id: str | None = None) -> int:
    """``contracts`` of ``from_instrument`` as whole contracts of ``to_instrument`` under a declared rule."""
    if type(contracts) is not int or contracts < 0:
        raise InvalidFuturesQuantityError("Contracts are a non-negative whole number")
    source, target = ContractIdentity.of(from_instrument), ContractIdentity.of(to_instrument)
    rule = next((r for r in rules if r.converts and r.from_product == source.product_id
                 and r.to_product == target.product_id and r.links(source, target)
                 and (r.clearing_house_id is None or r.clearing_house_id == clearing_house_id)), None)
    if rule is None:
        raise FuturesValidationError(f"No declared rule converts {source.key} into {target.key}")
    result = rule.ratio * contracts
    if result != result.to_integral_value():
        raise InvalidFuturesQuantityError(
            f"{contracts} contracts convert to {result} {target.product_id} contracts, not a whole number")
    return int(result)


def rules_from_size_variants(products: Iterable) -> tuple[FungibilityRule, ...]:
    """Conversion rules declared by size variants marked ``fungible`` with their parent."""
    rules = []
    for product in products:
        variant = product.variant(ContractVariant.SIZE_VARIANT)
        if variant is not None and variant.fungible:
            rules.append(FungibilityRule(
                from_product=product.product_id, to_product=variant.parent_product, ratio=variant.ratio,
                clearing_house_id=product.conventions.clearing_house_id, offsets=False, converts=True,
                description=f"{product.product_id} converts into {variant.parent_product} at {variant.ratio}"))
    return tuple(rules)
