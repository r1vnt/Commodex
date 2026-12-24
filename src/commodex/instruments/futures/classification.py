"""Economic classification of futures from their terms, never from marketing names.

A contract called "Brent Crude Futures" is classified as cash-settled,
settled-to-market, index-fixed, monthly and outright because its terms say so.
The listing status is read from the contract's lifecycle events at a date.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ...core.calendar.lifecycle.enums import ContractEventType, EventResolutionStatus
from .enums import (
    ContractSizeClass,
    DeliveryStyle,
    FinalPriceSource,
    FinalSettlementStyle,
    FuturesStructure,
    ListingStatus,
    MaturityType,
    VariationTreatment,
)

__all__ = ["FuturesClassification", "classify_future", "listing_status", "package_listing_status"]

_GONE = {EventResolutionStatus.CANCELLED, EventResolutionStatus.UNAVAILABLE}


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesClassification:
    final_settlement: FinalSettlementStyle
    variation: VariationTreatment
    final_price: FinalPriceSource
    maturity: MaturityType
    delivery: DeliveryStyle | None  # None for cash-settled contracts
    size: ContractSizeClass
    structure: FuturesStructure
    listing: ListingStatus | None  # None when no date was given

    @property
    def labels(self) -> tuple[str, ...]:
        values = (self.final_settlement, self.variation, self.final_price, self.maturity, self.delivery,
                  self.size, self.structure, self.listing)
        return tuple(v.value for v in values if v is not None)


def classify_future(instrument, *, on: date | None = None) -> FuturesClassification:
    """Classify a :class:`~.base.FuturesInstrument` (or a strategy's first leg's terms) from its terms."""
    structure = getattr(instrument, "structure", FuturesStructure.OUTRIGHT)
    if structure is not FuturesStructure.OUTRIGHT:
        legs = instrument.legs
        base = classify_future(legs[0].instrument, on=on)
        listing = package_listing_status(listing_status(leg.instrument.lifecycle, on) for leg in legs) \
            if on is not None else None
        return FuturesClassification(**{**_fields(base), "structure": structure, "listing": listing})
    settlement = instrument.settlement_terms
    delivery = instrument.delivery_terms.delivery_style if instrument.delivery_terms is not None else None
    return FuturesClassification(
        final_settlement=settlement.final_settlement, variation=settlement.variation,
        final_price=settlement.final_price.source, maturity=instrument.maturity.maturity_type,
        delivery=delivery if settlement.deliverable else None, size=instrument.economics.size_class,
        structure=FuturesStructure.OUTRIGHT,
        listing=listing_status(instrument.lifecycle, on) if on is not None else None,
    )


def _fields(c: FuturesClassification) -> dict:
    return {name: getattr(c, name) for name in FuturesClassification.__dataclass_fields__}


#: From least to most available: a package is only as available as its least available leg.
_AVAILABILITY = (ListingStatus.DELISTED, ListingStatus.EXPIRED, ListingStatus.SUSPENDED, ListingStatus.PROJECTED,
                 ListingStatus.LISTED, ListingStatus.TRADING)


def package_listing_status(statuses) -> ListingStatus:
    """The status of a package of contracts: that of its least available leg."""
    found = tuple(statuses)
    if not found:
        raise ValueError("A package has at least one leg")
    return min(found, key=_AVAILABILITY.index)


def listing_status(lifecycle, on: date) -> ListingStatus:
    """A contract's listing status on ``on`` from its lifecycle events.

    Delisting and expiry (after the last trading day, or the expiry event)
    win; a suspension not followed by a resumption suspends; between the
    first and last trading days the contract trades; before that it is
    listed once announced (or, with no announcement event, once its first
    trading day is set) and projected until then.
    """
    events: dict[ContractEventType, list[date]] = {}
    for event in lifecycle.events:
        if event.status in _GONE or event.value is None:
            continue
        day = event.value if type(event.value) is date else event.value.date()
        events.setdefault(event.event_type, []).append(day)

    def last(kind):
        days = [d for d in events.get(kind, ()) if d <= on]
        return max(days) if days else None

    if last(ContractEventType.DELST):
        return ListingStatus.DELISTED
    final_trade = min(events.get(ContractEventType.LTD, ()) or events.get(ContractEventType.EXP, ()) or [None],
                      key=lambda d: d or date.max)
    if last(ContractEventType.EXP) or (final_trade is not None and on > final_trade):
        return ListingStatus.EXPIRED
    suspended, resumed = last(ContractEventType.SUSP), last(ContractEventType.RESUME)
    if suspended and (resumed is None or resumed < suspended):
        return ListingStatus.SUSPENDED
    if last(ContractEventType.FTD):
        return ListingStatus.TRADING
    announced = last(ContractEventType.ANN) is not None
    # Without an announcement event, a confirmed first trading day means the contract is listed.
    if announced or (ContractEventType.ANN not in events and ContractEventType.FTD in events):
        return ListingStatus.LISTED
    return ListingStatus.PROJECTED
