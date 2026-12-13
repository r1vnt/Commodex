"""Quotation eligibility only. Trading limits do not change contractual payoffs."""

from dataclasses import dataclass
from decimal import Decimal

from ....core.conventions import EffectivePeriod
from ....core.conventions.quotation import PriceBounds, NegativePricePolicy, validate_price_bounds
from ....core.conventions.validation import _overlap
from .enums import TickPurpose
from .tick_tables import TickContext
from .validation import decimal


@dataclass(frozen=True, slots=True)
class PriceLimit:
    """Static bounds plus optional downside/upside fractions of abs(reference)."""

    bounds: PriceBounds = PriceBounds(policy=NegativePricePolicy.ALLOWED)
    downside: Decimal | None = None
    upside: Decimal | None = None

    def __post_init__(self):
        if not isinstance(self.bounds, PriceBounds):
            raise TypeError("Expected Core PriceBounds")
        for name in ("downside", "upside"):
            value = getattr(self, name)
            if value is not None:
                value = decimal(value, name)
                if value < 0:
                    raise ValueError("Limit fractions must be nonnegative")
                object.__setattr__(self, name, value)

    def validate(self, price, reference_price=None):
        validate_price_bounds(price, self.bounds)
        if self.downside is not None or self.upside is not None:
            if reference_price is None:
                raise ValueError("Dynamic limits require a reference price")
            ref = decimal(reference_price)
            if self.downside is not None and price < ref - abs(ref) * self.downside:
                raise ValueError("Price below dynamic limit")
            if self.upside is not None and price > ref + abs(ref) * self.upside:
                raise ValueError("Price above dynamic limit")


@dataclass(frozen=True, slots=True)
class PriceLimitAmendment:
    period: EffectivePeriod
    limit: PriceLimit
    settlement: bool = False

    def __post_init__(self):
        if not isinstance(self.period, EffectivePeriod) or not isinstance(self.limit, PriceLimit):
            raise TypeError("Expected an effective period and price limit")
        if type(self.settlement) is not bool:
            raise TypeError("settlement must be boolean")


@dataclass(frozen=True, slots=True)
class PriceBoundsSpecification:
    """Amendments replace the corresponding operational limit, preserving absolute bounds."""

    absolute: PriceBounds = PriceBounds()
    order_entry: PriceLimit | None = None
    settlement: PriceLimit | None = None
    amendments: tuple[PriceLimitAmendment, ...] = ()

    def __post_init__(self):
        if not isinstance(self.absolute, PriceBounds):
            raise TypeError("Expected Core PriceBounds")
        if any(x is not None and not isinstance(x, PriceLimit) for x in (self.order_entry, self.settlement)):
            raise TypeError("Expected PriceLimit records")
        amendments = tuple(self.amendments)
        for i, item in enumerate(amendments):
            if not isinstance(item, PriceLimitAmendment):
                raise TypeError("Expected PriceLimitAmendment")
            if any(other.settlement == item.settlement and _overlap(other.period, item.period)
                   for other in amendments[:i]):
                raise ValueError("Overlapping price limit amendments")
        object.__setattr__(self, "amendments", amendments)

    def validate(self, price, *, context=None, reference_price=None):
        context = context or TickContext()
        validate_price_bounds(price, self.absolute)
        settlement = context.purpose == TickPurpose.SETTLEMENT
        limit = self.settlement if settlement else self.order_entry
        for amendment in self.amendments:
            if amendment.settlement == settlement:
                if context.effective_date is None:
                    raise ValueError("Amended limits require an effective date")
                if amendment.period.contains(context.effective_date):
                    limit = amendment.limit
                    break
        if limit is not None:
            limit.validate(price, reference_price)
