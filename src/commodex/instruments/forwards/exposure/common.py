"""The contractual exposure record shared by every exposure dimension (section 21).

:class:`ForwardExposure` describes one contractual commitment: what is
owed, in which direction, for which delivery period, against which price
reference and in which currencies. It is a statement of contract terms and
supplied fulfilment, not a risk measure: nothing in this package computes
deltas, sensitivities, values or probabilities.

:data:`DOWNSTREAM_USES` records which future calculations each exposure type
is meant to feed (forward-curve sensitivities, delivery buckets, commodity
delta, basis and calendar spread risk, FX, volume, credit, liquidity and
hedge effectiveness), so those packages can select their inputs.

The helpers accept a :class:`~..contracts.outright.ForwardContract`, any
sector wrapper with a ``contract`` attribute, or a section 13
:class:`~..structures.multi_leg.ForwardStructure` (one record set per leg).
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from ...base.enums import TradeDirection
from ...cashflows.money import Money
from ...observables.types import ObservableReference
from ...specifications.identifiers import _text
from ..contracts.outright import ForwardContract
from ..exceptions import ForwardValidationError, MissingForwardInputError
from ..quantities.fixed import QuantityAmount, contracted_total
from ..references import CommodityReference, GradeReference, LocationReference
from ..structures.multi_leg import ForwardStructure

__all__ = [
    "DOWNSTREAM_USES",
    "CalculationStatus",
    "ForwardExposure",
    "ForwardExposureType",
    "contract_legs",
]


class ForwardExposureType(StrEnum):
    QUANTITY = "quantity"
    COMMODITY = "commodity"
    DELIVERY = "delivery"
    FIXING = "fixing"
    BASIS = "basis"
    CURRENCY = "currency"
    FX_SETTLEMENT = "fx_settlement"
    OUTSTANDING_DELIVERY = "outstanding_delivery"
    UNSETTLED_PAYMENT = "unsettled_payment"


class CalculationStatus(StrEnum):
    """Whether the exposure's quantity or amount is contractually determined yet."""

    DETERMINED = "determined"
    PARTIALLY_DETERMINED = "partially_determined"
    UNDETERMINED = "undetermined"


DOWNSTREAM_USES = {
    ForwardExposureType.QUANTITY: ("volume_risk", "credit_exposure"),
    ForwardExposureType.COMMODITY: ("commodity_delta", "hedge_effectiveness"),
    ForwardExposureType.DELIVERY: ("delivery_bucket_exposure", "calendar_spread_risk", "forward_curve_sensitivity",
                                   "liquidity_risk"),
    ForwardExposureType.FIXING: ("forward_curve_sensitivity", "commodity_delta"),
    ForwardExposureType.BASIS: ("basis_risk", "hedge_effectiveness"),
    ForwardExposureType.CURRENCY: ("fx_risk",),
    ForwardExposureType.FX_SETTLEMENT: ("fx_risk",),
    ForwardExposureType.OUTSTANDING_DELIVERY: ("volume_risk", "liquidity_risk"),
    ForwardExposureType.UNSETTLED_PAYMENT: ("credit_exposure", "liquidity_risk"),
}


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardExposure:
    """One contractual commitment.

    ``quantity`` is unsigned; ``direction`` gives the side (see
    :attr:`signed_quantity`). ``amount`` is signed: it is the money owed by
    the buyer to the seller, so a negative amount (for example a negative
    contract price) is money the seller pays the buyer. :attr:`payer` names
    who pays and :attr:`signed_amount` gives the amount from the contract
    holder's side.

    Delivery dates are inclusive. ``counter_reference`` is the other leg of
    a basis exposure. ``physical`` is False for cash-settled commitments,
    whose delivery period is the settlement period.
    """

    instrument_id: str
    leg_id: str | None
    exposure_type: ForwardExposureType
    direction: TradeDirection
    commodity: CommodityReference
    calculation_status: CalculationStatus
    physical: bool
    quantity: QuantityAmount | None = None
    amount: Money | None = None
    grade: GradeReference | None = None
    delivery_start: date | None = None
    delivery_end: date | None = None
    delivery_location: LocationReference | None = None
    pricing_reference: ObservableReference | None = None
    counter_reference: ObservableReference | None = None
    fixing_date: date | None = None
    quotation_currency: str | None = None
    settlement_currency: str | None = None
    notes: tuple[str, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "instrument_id", _text(str(self.instrument_id), "instrument_id"))
        if self.leg_id is not None:
            object.__setattr__(self, "leg_id", _text(self.leg_id, "leg_id"))
        object.__setattr__(self, "exposure_type", ForwardExposureType(self.exposure_type))
        object.__setattr__(self, "direction", TradeDirection(self.direction))
        object.__setattr__(self, "calculation_status", CalculationStatus(self.calculation_status))
        if self.quantity is not None and (not isinstance(self.quantity, QuantityAmount) or self.quantity.magnitude < 0):
            raise ForwardValidationError("An exposure quantity is a non-negative QuantityAmount")
        if self.amount is not None and not isinstance(self.amount, Money):
            raise ForwardValidationError("An exposure amount is Money (signed: owed by the buyer to the seller)")
        if self.delivery_start and self.delivery_end and self.delivery_end < self.delivery_start:
            raise ForwardValidationError("A delivery period cannot end before it starts")
        object.__setattr__(self, "notes", tuple(self.notes))

    @property
    def signed_quantity(self) -> QuantityAmount | None:
        """Positive for purchases, negative for sales."""
        if self.quantity is None:
            return None
        return self.quantity if self.direction is TradeDirection.BUY else -self.quantity

    @property
    def payer(self) -> str | None:
        """``"buyer"`` or ``"seller"``: who pays :attr:`amount`; None without an amount or when it is zero."""
        if self.amount is None or self.amount.amount == 0:
            return None
        return "buyer" if self.amount.amount > 0 else "seller"

    @property
    def signed_amount(self) -> Money | None:
        """The amount from the contract holder's side: negative when the holder pays, positive when it receives."""
        if self.amount is None:
            return None
        sign = -1 if self.direction is TradeDirection.BUY else 1
        return Money(amount=sign * self.amount.amount, currency=self.amount.currency)

    @property
    def uses(self) -> tuple[str, ...]:
        return DOWNSTREAM_USES[self.exposure_type]


def contract_legs(items) -> Iterator[tuple[str | None, ForwardContract]]:
    """``(leg_id, contract)`` for a contract, a sector wrapper, a structure, or a collection of them."""
    if isinstance(items, ForwardContract):
        yield None, items
    elif isinstance(items, ForwardStructure):
        for leg in items.legs:
            yield leg.leg_id, leg.contract
    elif isinstance(getattr(items, "contract", None), ForwardContract):
        yield None, items.contract
    elif isinstance(items, Iterable) and not isinstance(items, (str, bytes)):
        for item in items:
            yield from contract_legs(item)
    else:
        raise ForwardValidationError(f"Cannot read forward exposure from {type(items).__name__}")


def base_fields(contract: ForwardContract, leg_id: str | None) -> dict:
    """Fields every exposure record of ``contract`` shares."""
    instrument = contract.instrument
    delivery = instrument.delivery_terms
    return {
        "instrument_id": instrument.instrument_id,
        "leg_id": leg_id,
        "direction": contract.direction,
        "commodity": instrument.commodity,
        "physical": not contract.financial,
        "grade": delivery.grade_reference,
        "delivery_start": delivery.delivery_start,
        "delivery_end": delivery.delivery_end,
        "delivery_location": delivery.location_reference,
        "quotation_currency": instrument.pricing_terms.currency,
        "settlement_currency": instrument.settlement_terms.settlement_currency or instrument.pricing_terms.currency,
    }


def contracted(contract: ForwardContract) -> QuantityAmount | None:
    """The fixed contracted total, or None when the quantity is not fixed (nominated, variable)."""
    try:
        return contracted_total(contract.instrument)
    except (ForwardValidationError, MissingForwardInputError):
        return None


def price_terms(contract: ForwardContract):
    """The terms that determine the contract's floating price: the settlement reference if cash settled."""
    return contract.settlement_reference if contract.financial and contract.settlement_reference else \
        contract.instrument.pricing_terms
