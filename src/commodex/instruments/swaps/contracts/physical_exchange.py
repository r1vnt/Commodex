"""Physical exchanges: location, quality, time and spot-forward swaps.

These exchange commodity, not money. Each is two linked delivery commitments
going opposite ways between the same two parties, plus an optional cash
differential that pays for the difference in location, grade or timing:

* **Location**: the same grade delivered at two different places.
* **Quality**: two grades of one commodity at the same place.
* **Time**: the same grade and place, delivered in two different windows.
* **Spot-forward**: a sale at the near date and a purchase at the far date,
  each at a stated price (precious metals). The price difference is the
  forward premium, so no separate differential is paid. Metal lending and
  leasing belong to ``financing/``.

An exchange is not a ``SwapInstrument``: it has no payment legs to net. A
hybrid swap links one through ``SwapSettlementTerms.linked_physical`` using
``exchange.reference``. Its lifecycle follows
``PHYSICAL_EXCHANGE_LIFECYCLE_PROFILE``, not the cash swap profile.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ....core.conventions.settlement.enums import SettlementMethod
from ...base.parties import PartyRole
from ...base.types import InstrumentReference
from ...lifecycle.enums import LifecycleEventCategory, LifecycleEventType
from ...lifecycle.profiles.base import (
    DependencyRule,
    InstrumentLifecycleProfile,
    LifecyclePattern,
    TransitionRule,
)
from ...observables.types import CommodityReference
from ...specifications.types import SpecificationReference
from ..exceptions import InvalidSwapContractError
from ..types import _decimal, currency_minor_digits

__all__ = [
    "PHYSICAL_EXCHANGE_LIFECYCLE_PROFILE",
    "CashDifferential",
    "DeliveryCommitment",
    "ExchangeKind",
    "ExchangeObligation",
    "ObligationKind",
    "PhysicalExchange",
]


class ExchangeKind(StrEnum):
    LOCATION = "location"
    QUALITY = "quality"
    TIME = "time"
    SPOT_FORWARD = "spot_forward"


class ObligationKind(StrEnum):
    DELIVERY = "delivery"
    PAYMENT = "payment"


def _amount(value, name: str) -> Decimal:
    return _decimal(value, name, InvalidSwapContractError)


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryCommitment:
    """One party's promise to deliver a quantity of commodity to the other.

    ``price`` (per ``unit``, in ``price_currency``) is only for exchanges where
    the delivery is paid for, such as the two legs of a spot-forward swap;
    payment is due on ``payment_date`` (default: the last delivery day).
    """

    commitment_id: str
    deliverer: PartyRole
    receiver: PartyRole
    commodity: CommodityReference
    quantity: Decimal
    unit: str
    delivery_start: date
    delivery_end: date
    location: str | None = None
    grade: str | None = None
    price: Decimal | None = None
    price_currency: str | None = None
    payment_date: date | None = None

    def __post_init__(self):
        object.__setattr__(self, "deliverer", PartyRole(self.deliverer))
        object.__setattr__(self, "receiver", PartyRole(self.receiver))
        if self.deliverer is self.receiver:
            raise InvalidSwapContractError(f"Commitment {self.commitment_id} delivers to its own deliverer")
        if not isinstance(self.commodity, CommodityReference):
            raise InvalidSwapContractError("commodity must be a CommodityReference")
        object.__setattr__(self, "quantity", _amount(self.quantity, "quantity"))
        if self.quantity <= 0:
            raise InvalidSwapContractError(f"Commitment {self.commitment_id} must deliver a positive quantity")
        if not self.unit:
            raise InvalidSwapContractError("A delivery commitment states its unit")
        for name in ("delivery_start", "delivery_end"):
            if type(getattr(self, name)) is not date:
                raise InvalidSwapContractError(f"{name} must be a date")
        if self.delivery_end < self.delivery_start:
            raise InvalidSwapContractError(f"Commitment {self.commitment_id} ends before it starts")
        if (self.price is None) != (self.price_currency is None):
            raise InvalidSwapContractError("A priced delivery states both price and price_currency")
        if self.price is not None:
            object.__setattr__(self, "price", _amount(self.price, "price"))
        if self.payment_date is not None and (self.price is None or type(self.payment_date) is not date):
            raise InvalidSwapContractError("payment_date is a date, and only a priced delivery has one")

    @property
    def window(self) -> tuple[date, date]:
        return self.delivery_start, self.delivery_end

    @property
    def consideration(self) -> Decimal | None:
        """What the receiver pays for this delivery, rounded to the currency's minor units."""
        if self.price is None:
            return None
        places = currency_minor_digits(self.price_currency)
        return (self.price * self.quantity).quantize(Decimal(1).scaleb(-places))


@dataclass(frozen=True, slots=True, kw_only=True)
class CashDifferential:
    """The cash paid for the difference between the two deliveries.

    Either ``per_unit`` (times the delivered quantity of ``applies_to``) or a
    lump ``amount``; both are positive, and the direction is payer to receiver.
    """

    payer: PartyRole
    receiver: PartyRole
    currency: str
    payment_date: date
    per_unit: Decimal | None = None
    amount: Decimal | None = None
    applies_to: str | None = None  # commitment id whose quantity per_unit multiplies

    def __post_init__(self):
        object.__setattr__(self, "payer", PartyRole(self.payer))
        object.__setattr__(self, "receiver", PartyRole(self.receiver))
        if self.payer is self.receiver:
            raise InvalidSwapContractError("A cash differential is paid between the two parties")
        if (self.per_unit is None) == (self.amount is None):
            raise InvalidSwapContractError("A cash differential is either per_unit or a lump amount")
        for name in ("per_unit", "amount"):
            value = getattr(self, name)
            if value is not None:
                value = _amount(value, name)
                if value <= 0:
                    raise InvalidSwapContractError(
                        f"{name} must be positive; reverse payer and receiver for the other direction")
                object.__setattr__(self, name, value)
        if self.per_unit is None and self.applies_to is not None:
            raise InvalidSwapContractError("applies_to only goes with a per_unit differential")
        if type(self.payment_date) is not date:
            raise InvalidSwapContractError("payment_date must be a date")


@dataclass(frozen=True, slots=True, kw_only=True)
class ExchangeObligation:
    """One delivery or payment the exchange creates."""

    obligation_id: str
    kind: ObligationKind
    obligor: PartyRole
    beneficiary: PartyRole
    due_start: date
    due_end: date
    quantity: Decimal | None = None
    unit: str | None = None
    amount: Decimal | None = None
    currency: str | None = None
    commodity: CommodityReference | None = None
    location: str | None = None
    grade: str | None = None
    source: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class PhysicalExchange:
    """Two linked delivery commitments going opposite ways, with an optional cash differential."""

    exchange_id: str
    kind: ExchangeKind
    specification: SpecificationReference
    trade_date: date
    first: DeliveryCommitment
    second: DeliveryCommitment
    differential: CashDifferential | None = None
    description: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "kind", ExchangeKind(self.kind))
        if not isinstance(self.specification, SpecificationReference):
            raise InvalidSwapContractError("specification must be a SpecificationReference")
        if type(self.trade_date) is not date:
            raise InvalidSwapContractError("trade_date must be a date")
        first, second = self.first, self.second
        if not (isinstance(first, DeliveryCommitment) and isinstance(second, DeliveryCommitment)):
            raise InvalidSwapContractError("first and second are DeliveryCommitment records")
        if first.commitment_id == second.commitment_id:
            raise InvalidSwapContractError("The two commitments share one id")
        if (first.deliverer, first.receiver) != (second.receiver, second.deliverer):
            raise InvalidSwapContractError("The two commitments must go opposite ways between the same two parties")
        if min(first.delivery_start, second.delivery_start) < self.trade_date:
            raise InvalidSwapContractError("Delivery cannot start before the trade date")
        if first.commodity != second.commodity:
            raise InvalidSwapContractError("Both commitments deliver the same commodity")
        if (first.quantity, first.unit) != (second.quantity, second.unit):
            raise InvalidSwapContractError(
                "Both commitments deliver the same quantity in the same unit; pay any volume difference in cash")
        self._check_kind()
        self._check_differential()

    def _check_kind(self) -> None:
        first, second = self.first, self.second
        same_place, same_grade = first.location == second.location, first.grade == second.grade
        same_window = first.window == second.window
        priced = first.price is not None or second.price is not None
        if self.kind is ExchangeKind.LOCATION and (same_place or not same_grade):
            raise InvalidSwapContractError("A location exchange delivers one grade at two different locations")
        if self.kind is ExchangeKind.QUALITY and (same_grade or not same_place):
            raise InvalidSwapContractError("A quality exchange delivers two different grades at one location")
        if self.kind is ExchangeKind.TIME and (same_window or not (same_place and same_grade)):
            raise InvalidSwapContractError("A time exchange delivers one grade at one location in two windows")
        if self.kind is ExchangeKind.SPOT_FORWARD:
            if first.delivery_end >= second.delivery_start:
                raise InvalidSwapContractError("A spot-forward swap's near delivery ends before the far one starts")
            if first.price is None or second.price is None:
                raise InvalidSwapContractError("Both legs of a spot-forward swap state a price")
            if first.price_currency != second.price_currency:
                raise InvalidSwapContractError("Both legs of a spot-forward swap are priced in one currency")
            if self.differential is not None:
                raise InvalidSwapContractError(
                    "A spot-forward swap's premium is the price difference; it pays no separate differential")
        elif priced:
            raise InvalidSwapContractError(
                f"A {self.kind.value} exchange swaps commodity; pay the difference through a cash differential")

    def _check_differential(self) -> None:
        differential = self.differential
        if differential is None:
            return
        if {differential.payer, differential.receiver} != {self.first.deliverer, self.first.receiver}:
            raise InvalidSwapContractError("The cash differential is paid between the exchange's two parties")
        if differential.per_unit is not None and differential.applies_to not in (
                None, self.first.commitment_id, self.second.commitment_id):
            raise InvalidSwapContractError(f"applies_to names unknown commitment {differential.applies_to}")

    @property
    def parties(self) -> frozenset[PartyRole]:
        return frozenset((self.first.deliverer, self.first.receiver))

    @property
    def commitments(self) -> tuple[DeliveryCommitment, DeliveryCommitment]:
        return self.first, self.second

    @property
    def reference(self) -> InstrumentReference:
        """The reference a hybrid swap uses in ``SwapSettlementTerms.linked_physical``."""
        return InstrumentReference(instrument_id=self.exchange_id)

    @property
    def lifecycle_profile(self) -> InstrumentLifecycleProfile:
        return PHYSICAL_EXCHANGE_LIFECYCLE_PROFILE

    @property
    def differential_amount(self) -> Decimal | None:
        differential = self.differential
        if differential is None:
            return None
        if differential.amount is not None:
            raw = differential.amount
        else:
            basis = self.second if differential.applies_to == self.second.commitment_id else self.first
            raw = differential.per_unit * basis.quantity
        return raw.quantize(Decimal(1).scaleb(-currency_minor_digits(differential.currency)))

    def obligations(self) -> tuple[ExchangeObligation, ...]:
        """Both deliveries, any payment for them, and the cash differential, in date order."""
        result = []
        for commitment in self.commitments:
            result.append(ExchangeObligation(
                obligation_id=f"{self.exchange_id}:{commitment.commitment_id}:delivery",
                kind=ObligationKind.DELIVERY, obligor=commitment.deliverer, beneficiary=commitment.receiver,
                due_start=commitment.delivery_start, due_end=commitment.delivery_end, quantity=commitment.quantity,
                unit=commitment.unit, commodity=commitment.commodity, location=commitment.location,
                grade=commitment.grade, source=commitment.commitment_id))
            if commitment.price is not None:
                day = commitment.payment_date or commitment.delivery_end
                result.append(ExchangeObligation(
                    obligation_id=f"{self.exchange_id}:{commitment.commitment_id}:payment",
                    kind=ObligationKind.PAYMENT, obligor=commitment.receiver, beneficiary=commitment.deliverer,
                    due_start=day, due_end=day, amount=commitment.consideration,
                    currency=commitment.price_currency, source=commitment.commitment_id))
        if self.differential is not None:
            differential = self.differential
            result.append(ExchangeObligation(
                obligation_id=f"{self.exchange_id}:differential", kind=ObligationKind.PAYMENT,
                obligor=differential.payer, beneficiary=differential.receiver, due_start=differential.payment_date,
                due_end=differential.payment_date, amount=self.differential_amount, currency=differential.currency,
                source="differential"))
        return tuple(sorted(result, key=lambda o: (o.due_start, o.kind != ObligationKind.DELIVERY,
                                                   o.obligation_id)))


PHYSICAL_EXCHANGE_LIFECYCLE_PROFILE = InstrumentLifecycleProfile(
    profile_id="PROFILE.INST.SWAP.PHYSICAL_EXCHANGE",
    instrument_family="swap",
    name="Physical Exchange",
    description=("Two linked deliveries going opposite ways, with an optional cash differential: Formation -> "
                 "Nomination -> Delivery of each commitment -> Differential payment -> Completion."),
    supported_settlement_methods=frozenset({
        SettlementMethod.PHYSICAL,
        SettlementMethod.GROSS_PHYSICAL,
        SettlementMethod.NET_PHYSICAL,
        SettlementMethod.HYBRID,
    }),
    event_categories=frozenset({
        LifecycleEventCategory.CREATION,
        LifecycleEventCategory.NOMINATIONS,
        LifecycleEventCategory.DELIVERY,
        LifecycleEventCategory.SETTLEMENT,
        LifecycleEventCategory.PAYMENT,
        LifecycleEventCategory.RECONCILIATION,
        LifecycleEventCategory.AMENDMENTS,
        LifecycleEventCategory.TERMINATION,
        LifecycleEventCategory.COMPLETION,
    }),
    required_event_types=frozenset({
        LifecycleEventType.CONTRACT_FORMATION,
        LifecycleEventType.DELIVERY_START,
        LifecycleEventType.DELIVERY_END,
        LifecycleEventType.PHYSICAL_SETTLEMENT,
        LifecycleEventType.COMPLETION,
    }),
    dependencies=(
        DependencyRule(LifecycleEventType.CONTRACT_FORMATION, LifecycleEventType.NOMINATION, required=False),
        DependencyRule(LifecycleEventType.CONTRACT_FORMATION, LifecycleEventType.DELIVERY_START),
        DependencyRule(LifecycleEventType.DELIVERY_START, LifecycleEventType.DELIVERY_END),
        DependencyRule(LifecycleEventType.DELIVERY_END, LifecycleEventType.PHYSICAL_SETTLEMENT),
        DependencyRule(LifecycleEventType.PHYSICAL_SETTLEMENT, LifecycleEventType.PAYMENT_DUE, required=False),
        DependencyRule(LifecycleEventType.PHYSICAL_SETTLEMENT, LifecycleEventType.COMPLETION),
    ),
    permissible_transitions=(
        TransitionRule("created", "active", LifecycleEventType.CONTRACT_FORMATION),
        TransitionRule("active", "in_delivery", LifecycleEventType.DELIVERY_START),
        TransitionRule("in_delivery", "partly_delivered", LifecycleEventType.DELIVERY_END,
                       "One commitment delivered; the other is still to come"),
        TransitionRule("partly_delivered", "in_delivery", LifecycleEventType.DELIVERY_START),
        TransitionRule("partly_delivered", "delivered", LifecycleEventType.PHYSICAL_SETTLEMENT,
                       "Both commitments delivered"),
        TransitionRule("delivered", "completed", LifecycleEventType.COMPLETION),
        TransitionRule("active", "terminated", LifecycleEventType.EARLY_TERMINATION),
        TransitionRule("in_delivery", "terminated", LifecycleEventType.EARLY_TERMINATION),
        TransitionRule("partly_delivered", "terminated", LifecycleEventType.EARLY_TERMINATION),
    ),
    patterns=(
        LifecyclePattern(
            pattern_id="physical_exchange",
            name="Physical Exchange",
            stages=(
                LifecycleEventType.CONTRACT_FORMATION,
                LifecycleEventType.NOMINATION,
                LifecycleEventType.DELIVERY_START,
                LifecycleEventType.DELIVERY_END,
                LifecycleEventType.PHYSICAL_SETTLEMENT,
                LifecycleEventType.PAYMENT_DUE,
                LifecycleEventType.COMPLETION,
            ),
            description="Formation -> Nomination -> Deliveries -> Differential payment -> Completion",
        ),
    ),
    supports_recurring_events=False,
    supports_physical_delivery=True,
    supports_cash_settlement=True,
)
