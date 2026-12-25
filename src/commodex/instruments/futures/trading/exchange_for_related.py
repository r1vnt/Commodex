"""Exchange for related positions: a futures leg linked to a physical or OTC leg.

In an EFP the parties exchange a futures position for a physical position; in
an EFR for an OTC swap or other derivative. The two legs go in opposite
directions and must be of broadly equivalent size. The related leg is a
reference to its own record (a physical contract, a swap, an
``InstrumentReference``); futures never imports the forward or swap families.
The mechanism names come from the core alternative-settlement conventions.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from ....core.conventions.settlement.alternative import AlternativeSettlementMechanism
from ..base import FuturesTrade
from ..enums import TradeSide
from ..exceptions import FuturesValidationError, InvalidFuturesQuantityError
from ..quotation.economics import unit_conversion_factor
from ..references import CommodityReference, InstrumentReference
from ..types import exact_decimal

__all__ = ["EquivalenceCheck", "ExchangeForRelated", "RelatedLeg", "RelatedLegType"]

Mechanism = AlternativeSettlementMechanism


class RelatedLegType(StrEnum):
    PHYSICAL = "physical"
    OTC_SWAP = "otc_swap"
    OTC_OPTION = "otc_option"
    OTHER = "other"


_ALLOWED = {
    Mechanism.EXCHANGE_FOR_PHYSICAL: {RelatedLegType.PHYSICAL},
    Mechanism.EXCHANGE_FOR_RISK: {RelatedLegType.OTC_SWAP, RelatedLegType.OTC_OPTION},
    Mechanism.EXCHANGE_FOR_RELATED_POSITIONS: set(RelatedLegType),
}


@dataclass(frozen=True, slots=True, kw_only=True)
class RelatedLeg:
    """The non-futures leg: what it is, its size and direction, and where its own record lives."""

    leg_type: RelatedLegType
    reference: InstrumentReference
    commodity: CommodityReference
    side: TradeSide
    quantity: Decimal
    unit: str
    price: Decimal | None = None
    currency: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "leg_type", RelatedLegType(self.leg_type))
        object.__setattr__(self, "side", TradeSide(self.side))
        if not isinstance(self.reference, InstrumentReference):
            raise FuturesValidationError("The related leg is referenced by an InstrumentReference")
        if not isinstance(self.commodity, CommodityReference):
            raise FuturesValidationError("The related leg names its commodity")
        object.__setattr__(self, "quantity", exact_decimal(self.quantity, "quantity", positive=True,
                                                           allow_zero=False))
        if not isinstance(self.unit, str) or not self.unit.strip():
            raise FuturesValidationError("The related leg's quantity has a unit")
        if self.price is not None:
            object.__setattr__(self, "price", exact_decimal(self.price, "price"))


@dataclass(frozen=True, slots=True, kw_only=True)
class EquivalenceCheck:
    equivalent: bool
    futures_quantity: Decimal
    related_quantity: Decimal  # in the futures size unit
    difference: Decimal  # related minus futures, as a fraction of the futures quantity
    reason: str = ""

    def __bool__(self) -> bool:
        return self.equivalent


@dataclass(frozen=True, slots=True, kw_only=True)
class ExchangeForRelated:
    """An EFP, EFR or EFRP: one futures trade and its related leg, agreed together.

    ``unit_factor`` converts the related leg's unit into the futures size
    unit where the units library cannot (it must then name its source).
    """

    efr_id: str
    mechanism: AlternativeSettlementMechanism
    futures_trade: FuturesTrade
    related: RelatedLeg
    agreed_at: datetime
    reported_at: datetime | None = None
    unit_factor: Decimal | None = None
    unit_factor_source: str | None = None

    def __post_init__(self):
        mechanism = AlternativeSettlementMechanism(self.mechanism)
        object.__setattr__(self, "mechanism", mechanism)
        if mechanism not in _ALLOWED:
            raise FuturesValidationError(f"{mechanism.value} is not an exchange for related positions")
        if not isinstance(self.futures_trade, FuturesTrade) or not isinstance(self.related, RelatedLeg):
            raise FuturesValidationError("An exchange links a FuturesTrade and a RelatedLeg")
        if self.related.leg_type not in _ALLOWED[mechanism]:
            raise FuturesValidationError(f"An {mechanism.value} cannot have a {self.related.leg_type.value} leg")
        if self.related.side is self.futures_trade.side:
            raise FuturesValidationError("The futures and related legs go in opposite directions")
        if self.related.commodity != self.futures_trade.instrument.commodity and \
                mechanism is Mechanism.EXCHANGE_FOR_PHYSICAL:
            raise FuturesValidationError("An EFP exchanges the futures commodity for the same physical commodity")
        for name in ("agreed_at", "reported_at"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, datetime) or value.utcoffset() is None):
                raise FuturesValidationError(f"{name} is a timezone-aware datetime")
        if self.unit_factor is not None:
            object.__setattr__(self, "unit_factor", exact_decimal(self.unit_factor, "unit_factor", positive=True,
                                                                  allow_zero=False))
            if not self.unit_factor_source:
                raise FuturesValidationError("A stated unit factor names its contractual source")
        self._related_in_size_unit()  # the related quantity must be comparable

    def _related_in_size_unit(self) -> Decimal:
        """The related quantity in the futures size unit, by whichever conversion is exact.

        Gallons to barrels is 1/42, which no decimal holds exactly, but
        barrels to gallons is 42: the quantity is divided by that instead.
        """
        size_unit = self.futures_trade.instrument.economics.size_unit
        forward = unit_conversion_factor(self.related.unit, size_unit)
        if forward is not None:
            if self.unit_factor is not None and self.unit_factor != forward:
                raise FuturesValidationError(f"{self.related.unit} to {size_unit} is a fixed conversion ({forward})")
            backward = unit_conversion_factor(size_unit, self.related.unit)
            if len(backward.as_tuple().digits) < len(forward.as_tuple().digits):
                return self.related.quantity / backward
            return self.related.quantity * forward
        if self.unit_factor is None:
            raise InvalidFuturesQuantityError(
                f"Comparing {self.related.unit} with {size_unit} needs a stated conversion factor")
        return self.related.quantity * self.unit_factor

    def check_equivalence(self, tolerance=Decimal(0)) -> EquivalenceCheck:
        """Whether the related leg's size is within ``tolerance`` (a fraction) of the futures quantity."""
        tolerance = exact_decimal(tolerance, "tolerance", positive=True)
        futures_qty = self.futures_trade.instrument.economics.quantity(self.futures_trade.contracts)
        related_qty = self._related_in_size_unit()
        difference = (related_qty - futures_qty) / futures_qty
        ok = abs(difference) <= tolerance
        reason = "" if ok else f"the related leg differs by {difference:.4%} (tolerance {tolerance:.4%})"
        return EquivalenceCheck(equivalent=ok, futures_quantity=futures_qty, related_quantity=related_qty,
                                difference=difference, reason=reason)
