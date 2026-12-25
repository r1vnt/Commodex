"""Final settlement prices and the final settlement amount.

| Type                | Final price source                                  |
|---------------------|-----------------------------------------------------|
| Exchange settlement | Final daily settlement price                        |
| Index fixing        | Published benchmark on the stated date              |
| Average             | Average of the fixings over the contract period     |
| Another future      | Settlement of the pinned reference contract         |
| Auction             | Published auction result                            |
| Physical            | Delivery settlement price, then an invoice          |

A :class:`FinalPrice` is ``FINAL`` or an ``ESTIMATE``. A running partial
average is an estimate; it never becomes a settlement price and cannot
trigger final settlement. A final price enters the settlement chain as the
``FINAL`` price of the expiry session, so only the last day's change is paid.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from ..base import FuturesInstrument
from ..enums import ContractVariant, FinalPriceSource, PinnedPrice
from ..exceptions import (
    FuturesValidationError,
    InvalidFuturesPriceError,
    InvalidFuturesQuantityError,
)
from ..types import exact_decimal
from .prices import SettlementPrice, SettlementPriceBook, SettlementPriceKind

__all__ = [
    "DeliveryInvoiceAmount",
    "FinalPrice",
    "FinalPriceKind",
    "FinalPriceStatus",
    "delivery_invoice_amount",
    "final_for_physical",
    "final_from_auction",
    "final_from_average",
    "final_from_exchange",
    "final_from_index",
    "final_from_pinned",
]


class FinalPriceKind(StrEnum):
    EXCHANGE_SETTLEMENT = "exchange_settlement"
    INDEX_FIXING = "index_fixing"
    PERIOD_AVERAGE = "period_average"
    PINNED_FUTURE = "pinned_future"
    AUCTION = "auction"
    PHYSICAL_DELIVERY = "physical_delivery"


class FinalPriceStatus(StrEnum):
    FINAL = "final"
    ESTIMATE = "estimate"  # e.g. a partial average: never a settlement price


@dataclass(frozen=True, slots=True, kw_only=True)
class FinalPrice:
    instrument_id: str
    kind: FinalPriceKind
    status: FinalPriceStatus
    price: Decimal | None
    determined_on: date
    published_at: datetime
    received_at: datetime
    evidence: tuple[tuple[str, str], ...] = ()  # (label, value) for audit

    def __post_init__(self):
        if self.price is not None:
            object.__setattr__(self, "price", exact_decimal(self.price, "price"))
        if self.status is FinalPriceStatus.FINAL and self.price is None:
            raise InvalidFuturesPriceError("A final price has a value")
        if self.received_at < self.published_at:
            raise FuturesValidationError("A final price cannot be received before it is published")

    @property
    def is_final(self) -> bool:
        return self.status is FinalPriceStatus.FINAL

    def as_settlement_price(self, session: date | None = None, *, version: int = 1) -> SettlementPrice:
        """The expiry session's ``FINAL`` settlement price. Refused for an estimate."""
        if not self.is_final:
            raise InvalidFuturesPriceError(f"{self.kind.value} price for {self.instrument_id} is an estimate; "
                                           "it cannot trigger final settlement")
        return SettlementPrice(instrument_id=self.instrument_id, session=session or self.determined_on,
                               price=self.price, published_at=self.published_at, received_at=self.received_at,
                               version=version, kind=SettlementPriceKind.FINAL,
                               source=f"{self.kind.value}: " + ", ".join(f"{k}={v}" for k, v in self.evidence))


def _expiry_date(instrument: FuturesInstrument) -> date:
    day = instrument.final_settlement_date or instrument.last_trading_date
    if day is None:
        raise FuturesValidationError(f"{instrument.instrument_id} has no final settlement or last trading date")
    return day


def _require_source(instrument, *sources):
    source = instrument.settlement_terms.final_price.source
    if source not in sources:
        raise FuturesValidationError(f"{instrument.instrument_id} takes its final price from {source.value}")


def final_from_exchange(instrument: FuturesInstrument, prices: SettlementPriceBook, *, session: date | None = None,
                        known_at: datetime | None = None) -> FinalPrice | None:
    """The final daily settlement price; None until it is received."""
    _require_source(instrument, FinalPriceSource.EXCHANGE_SETTLEMENT)
    session = session or _expiry_date(instrument)
    record = prices.latest(instrument.instrument_id, session, known_at=known_at)
    if record is None:
        return None
    return FinalPrice(instrument_id=str(instrument.instrument_id), kind=FinalPriceKind.EXCHANGE_SETTLEMENT,
                      status=FinalPriceStatus.FINAL, price=record.price, determined_on=session,
                      published_at=record.published_at, received_at=record.received_at,
                      evidence=(("daily_settlement_version", str(record.version)),))


def final_from_index(instrument: FuturesInstrument, *, value, fixing_date: date, observable_id: str,
                     published_at: datetime, received_at: datetime) -> FinalPrice:
    """A published benchmark on the stated date (the window end, else the final settlement date)."""
    _require_source(instrument, FinalPriceSource.INDEX_FIXING)
    terms = instrument.settlement_terms.final_price
    if terms.observable_id is not None and observable_id != terms.observable_id:
        raise FuturesValidationError(f"{instrument.instrument_id} settles on {terms.observable_id}, not {observable_id}")
    stated = terms.window_end or _expiry_date(instrument)
    if fixing_date != stated:
        raise FuturesValidationError(f"The fixing is stated for {stated}; {fixing_date} was supplied")
    return FinalPrice(instrument_id=str(instrument.instrument_id), kind=FinalPriceKind.INDEX_FIXING,
                      status=FinalPriceStatus.FINAL, price=value, determined_on=fixing_date,
                      published_at=published_at, received_at=received_at,
                      evidence=(("observable_id", observable_id),))


def final_from_average(instrument: FuturesInstrument, fixings: Mapping[date, object], *, published_at: datetime,
                       received_at: datetime, calendar=None) -> FinalPrice:
    """The average of the fixings over the contract period; an estimate until every fixing is in."""
    _require_source(instrument, FinalPriceSource.PERIOD_AVERAGE)
    rules = instrument.variant(ContractVariant.AVERAGE_PRICE)
    if rules is None:
        raise FuturesValidationError(f"{instrument.instrument_id} has no averaging rules")
    result = rules.average(instrument, fixings, calendar)
    days = rules.fixing_days(instrument, calendar)
    return FinalPrice(instrument_id=str(instrument.instrument_id), kind=FinalPriceKind.PERIOD_AVERAGE,
                      status=FinalPriceStatus.FINAL if result.complete else FinalPriceStatus.ESTIMATE,
                      price=result.value, determined_on=days[-1], published_at=published_at,
                      received_at=received_at,
                      evidence=(("observed", str(result.observed)), ("expected", str(result.expected)),
                                ("missing", ",".join(d.isoformat() for d in result.missing))))


def final_from_pinned(instrument: FuturesInstrument, reference_prices: SettlementPriceBook, *,
                      known_at: datetime | None = None) -> FinalPrice | None:
    """The pinned reference contract's settlement price; None until received.

    The reference is the contract pinned when this contract was created,
    never whichever contract is currently at the front.
    """
    rules = instrument.variant(ContractVariant.CASH_SETTLED)
    pin = getattr(rules, "settles_against", None)
    if pin is None:
        raise FuturesValidationError(f"{instrument.instrument_id} does not settle against a pinned future")
    if pin.price is PinnedPrice.FINAL_SETTLEMENT:
        records = [p for p in reference_prices.prices if p.instrument_id == str(pin.instrument_id)
                   and p.kind is SettlementPriceKind.FINAL and (known_at is None or p.received_at <= known_at)]
        record = max(records, key=lambda p: (p.session, p.version)) if records else None
    else:
        record = reference_prices.latest(pin.instrument_id, _expiry_date(instrument), known_at=known_at)
    if record is None:
        return None
    return FinalPrice(instrument_id=str(instrument.instrument_id), kind=FinalPriceKind.PINNED_FUTURE,
                      status=FinalPriceStatus.FINAL, price=record.price, determined_on=_expiry_date(instrument),
                      published_at=record.published_at, received_at=record.received_at,
                      evidence=(("pinned_instrument", str(pin.instrument_id)), ("pinned_price", pin.price.value),
                                ("reference_version", str(record.version))))


def final_from_auction(instrument: FuturesInstrument, *, price, auction_reference: str, held_on: date,
                       published_at: datetime, received_at: datetime) -> FinalPrice:
    _require_source(instrument, FinalPriceSource.AUCTION)
    stated = instrument.settlement_terms.final_price.auction_reference
    if stated is not None and stated != auction_reference:
        raise FuturesValidationError(f"{instrument.instrument_id} settles on auction {stated}, not {auction_reference}")
    return FinalPrice(instrument_id=str(instrument.instrument_id), kind=FinalPriceKind.AUCTION,
                      status=FinalPriceStatus.FINAL, price=price, determined_on=held_on, published_at=published_at,
                      received_at=received_at, evidence=(("auction_reference", auction_reference),))


def final_for_physical(instrument: FuturesInstrument, *, delivery_settlement_price, determined_on: date,
                       published_at: datetime, received_at: datetime) -> FinalPrice:
    """The delivery settlement price a physical contract is invoiced at."""
    if not instrument.settlement_terms.deliverable:
        raise FuturesValidationError(f"{instrument.instrument_id} is cash-settled; nothing is invoiced")
    return FinalPrice(instrument_id=str(instrument.instrument_id), kind=FinalPriceKind.PHYSICAL_DELIVERY,
                      status=FinalPriceStatus.FINAL, price=delivery_settlement_price, determined_on=determined_on,
                      published_at=published_at, received_at=received_at)


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryInvoiceAmount:
    """The invoice amount for delivered contracts at the delivery settlement price (before grade adjustments)."""

    instrument_id: str
    contracts: int
    quantity: Decimal
    unit: str
    price: Decimal
    amount: Decimal  # paid by the long, received by the short
    currency: str


def delivery_invoice_amount(instrument: FuturesInstrument, contracts: int, final: FinalPrice) -> DeliveryInvoiceAmount:
    if final.kind is not FinalPriceKind.PHYSICAL_DELIVERY or not final.is_final:
        raise InvalidFuturesPriceError("An invoice uses a final delivery settlement price")
    if type(contracts) is not int or contracts <= 0:
        raise InvalidFuturesQuantityError("An invoice is for a positive whole number of contracts")
    economics = instrument.economics
    return DeliveryInvoiceAmount(instrument_id=str(instrument.instrument_id), contracts=contracts,
                                 quantity=economics.quantity(contracts), unit=economics.size_unit, price=final.price,
                                 amount=economics.notional(final.price, contracts), currency=economics.currency)
