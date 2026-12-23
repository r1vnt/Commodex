"""Shared terms for metal forwards: the metal wrapper and flexible delivery dates.

**Delivery dates are contractual, not a futures cycle.** A
:class:`MetalDeliveryTerms` holds the prompt dates the contract actually
allows: one exact date, a monthly prompt built from an agreed day-of-month
rule (:func:`monthly_prompt_dates`), or an irregular list. Nothing assumes
third-Wednesday or any other exchange expiry pattern.

It also holds the eligible delivery locations (warehouses or vaults), each
with an optional signed location differential, whether partial delivery is
allowed, and a :class:`PostponementRule`. A postponement is accepted only
under the supplied rule (who may request it, how much notice, how far, and
any carrying charge); there is no default right to postpone.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType

from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ...spot.pricing import PriceAdjustment, location_adjustment
from ..commodity import CommodityForward, is_mass
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount

__all__ = [
    "MetalDeliveryTerms",
    "MetalForward",
    "PartialDelivery",
    "Postponement",
    "PostponementRule",
    "PromptKind",
    "monthly_prompt_dates",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class MetalForward(CommodityForward):
    """A metal forward: priced per unit of mass (tonne, kilogram, troy ounce, carat...)."""

    def __post_init__(self):
        CommodityForward.__post_init__(self)
        self.require_price_basis("kg")
        self.require_quantity_unit(is_mass, "a mass")


class PromptKind(StrEnum):
    EXACT_DATE = "exact_date"
    MONTHLY = "monthly"
    IRREGULAR = "irregular"


def monthly_prompt_dates(first_year: int, first_month: int, count: int, *, day: int,
                         calendar=None, roll: str = "following") -> tuple[date, ...]:
    """One prompt a month on an agreed ``day``, moved off non-business days if a calendar is given.

    A ``day`` past the month's end uses the last day of that month. ``roll``
    is "following" or "preceding"; it applies only with a ``calendar``
    (anything with ``is_business_day(date)``).
    """
    if type(count) is not int or count < 1 or type(day) is not int or not 1 <= day <= 31:
        raise ForwardValidationError("Give a positive count and a day of month from 1 to 31")
    if roll not in ("following", "preceding"):
        raise ForwardValidationError("roll must be 'following' or 'preceding'")
    step = 1 if roll == "following" else -1
    dates = []
    for index in range(count):
        year, month = divmod(first_month - 1 + index, 12)
        year, month = first_year + year, month + 1
        nxt = date(year + (month == 12), month % 12 + 1, 1)
        prompt = min(date(year, month, 1) + timedelta(days=day - 1), nxt - timedelta(days=1))
        if calendar is not None:
            while not calendar.is_business_day(prompt):
                prompt += timedelta(days=step)
        dates.append(prompt)
    return tuple(dates)


@dataclass(frozen=True, slots=True, kw_only=True)
class PostponementRule:
    """When and how a prompt may be postponed. ``carrying_charge`` is per unit per day, if any."""

    requested_by: frozenset[str]
    notice: timedelta
    maximum: timedelta
    carrying_charge: Decimal | None = None
    reference: str = ""

    def __post_init__(self):
        object.__setattr__(self, "requested_by", frozenset(_text(p, "party") for p in self.requested_by))
        if not self.requested_by:
            raise ForwardValidationError("Name who may request a postponement")
        if self.notice < timedelta() or self.maximum <= timedelta():
            raise ForwardValidationError("Notice cannot be negative and the maximum must be positive")
        if self.carrying_charge is not None:
            object.__setattr__(self, "carrying_charge", _exact_decimal(self.carrying_charge, "carrying charge"))


@dataclass(frozen=True, slots=True, kw_only=True)
class Postponement:
    original: date
    revised: date
    requested_by: str
    requested_at: datetime
    carrying_charge_per_unit: Decimal | None


@dataclass(frozen=True, slots=True, kw_only=True)
class PartialDelivery:
    delivered: QuantityAmount
    outstanding: QuantityAmount
    complete: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class MetalDeliveryTerms:
    kind: PromptKind
    prompt_dates: tuple[date, ...]
    locations: frozenset[str] = frozenset()
    differentials: Mapping[str, Decimal] = field(default_factory=dict)
    warehouse_delivery: bool = False
    partial_permitted: bool = False
    postponement: PostponementRule | None = None

    def __post_init__(self):
        object.__setattr__(self, "kind", PromptKind(self.kind))
        dates = tuple(self.prompt_dates)
        if not dates or any(type(d) is not date for d in dates):
            raise ForwardValidationError("Supply the contractual prompt dates")
        if len(set(dates)) != len(dates) or list(dates) != sorted(dates):
            raise ForwardValidationError("Prompt dates must be distinct and in order")
        if self.kind is PromptKind.EXACT_DATE and len(dates) != 1:
            raise ForwardValidationError("An exact-date forward has a single prompt date")
        object.__setattr__(self, "prompt_dates", dates)
        object.__setattr__(self, "locations", frozenset(_text(loc, "location") for loc in self.locations))
        differentials = {_text(k, "location"): _exact_decimal(v, "location differential")
                         for k, v in dict(self.differentials).items()}
        if set(differentials) - self.locations:
            raise ForwardValidationError("Differentials must name eligible locations")
        object.__setattr__(self, "differentials", MappingProxyType(differentials))
        if self.warehouse_delivery and not self.locations:
            raise ForwardValidationError("Warehouse delivery names the eligible warehouses")
        if self.postponement is not None and not isinstance(self.postponement, PostponementRule):
            raise ForwardValidationError("Expected a postponement rule")

    def check_location(self, location: str) -> None:
        if self.locations and location not in self.locations:
            raise ForwardValidationError(f"{location} is not an eligible delivery location")

    def location_adjustment(self, location: str) -> PriceAdjustment | None:
        """The signed per-unit differential for delivery at ``location``, or None if it has none."""
        self.check_location(location)
        amount = self.differentials.get(location)
        return None if amount is None else location_adjustment(amount, f"location differential {location}")

    def postpone(self, prompt: date, revised: date, *, requested_by: str, requested_at: datetime) -> Postponement:
        """A postponement accepted under the contractual rule; anything else is refused."""
        rule = self.postponement
        if rule is None:
            raise ForwardValidationError("The contract gives no right to postpone delivery")
        if prompt not in self.prompt_dates:
            raise ForwardValidationError(f"{prompt} is not a contractual prompt date")
        if requested_by not in rule.requested_by:
            raise ForwardValidationError(f"{requested_by} may not request a postponement")
        if revised <= prompt or revised - prompt > rule.maximum:
            raise ForwardValidationError("The revised date must be later, within the agreed maximum")
        if requested_at.tzinfo is None:
            raise ForwardValidationError("Use a timezone-aware request time")
        if datetime.combine(prompt, datetime.min.time(), requested_at.tzinfo) - requested_at < rule.notice:
            raise ForwardValidationError("Postponement requested with too little notice")
        charge = None if rule.carrying_charge is None else rule.carrying_charge * (revised - prompt).days
        return Postponement(original=prompt, revised=revised, requested_by=requested_by,
                            requested_at=requested_at, carrying_charge_per_unit=charge)

    def partial(self, contracted: QuantityAmount, deliveries: Iterable[QuantityAmount]) -> PartialDelivery:
        """Delivered and outstanding quantity; part deliveries only where permitted."""
        items = tuple(deliveries)
        delivered = QuantityAmount.zero(contracted.unit)
        for item in items:
            delivered = delivered + item.to(contracted.unit)
        if delivered.magnitude > contracted.magnitude:
            raise ForwardValidationError("Deliveries exceed the contracted quantity")
        complete = delivered.magnitude == contracted.magnitude
        if not self.partial_permitted and (len(items) > 1 or (items and not complete)):
            raise ForwardValidationError("The contract does not permit partial delivery")
        return PartialDelivery(delivered=delivered, outstanding=contracted - delivered, complete=complete)
