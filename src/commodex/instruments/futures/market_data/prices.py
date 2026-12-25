"""Futures price fields, kept apart.

Seven prices describe a listed contract and none may stand in for another:

==================== ===============================================
``trade_price``      price of one execution
``last_price``       latest traded price
``daily_settlement`` official price used for variation
``prior_settlement`` previous official price
``final_settlement`` price that ends the contract
``delivery_settlement`` price used on the delivery invoice
``continuous_price`` analytical series value (not tradable)
==================== ===============================================

``FuturesPriceSet.get`` answers for one field only: a missing daily
settlement is missing, not replaced by the last trade. A prior settlement
is worked out at query time from the daily settlements visible at that
cutoff, unless one was supplied explicitly. Every price keeps
when it was observed and when it was received, and only prices received by
the cutoff are visible.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from ..base import FuturesTrade
from ..exceptions import FuturesValidationError
from ..settlement.final import FinalPrice, FinalPriceKind, FinalPriceStatus
from ..settlement.prices import (
    SettlementPrice,
    SettlementPriceBook,
    SettlementPriceKind,
)
from ..types import exact_decimal

__all__ = [
    "FuturesPrice",
    "FuturesPriceField",
    "FuturesPriceSet",
    "from_final",
    "from_series",
    "from_settlement_book",
    "from_trade",
    "last_price",
]


class FuturesPriceField(StrEnum):
    TRADE_PRICE = "trade_price"
    LAST_PRICE = "last_price"
    DAILY_SETTLEMENT = "daily_settlement"
    PRIOR_SETTLEMENT = "prior_settlement"
    FINAL_SETTLEMENT = "final_settlement"
    DELIVERY_SETTLEMENT = "delivery_settlement"
    CONTINUOUS_PRICE = "continuous_price"

    @property
    def official(self) -> bool:
        """Published by the exchange or clearing house for settlement."""
        return self in (FuturesPriceField.DAILY_SETTLEMENT, FuturesPriceField.PRIOR_SETTLEMENT,
                        FuturesPriceField.FINAL_SETTLEMENT, FuturesPriceField.DELIVERY_SETTLEMENT)

    @property
    def tradable(self) -> bool:
        """Belongs to a listed contract; a continuous series value cannot be traded."""
        return self is not FuturesPriceField.CONTINUOUS_PRICE


def _aware(value, name):
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise FuturesValidationError(f"{name} must be a timezone-aware datetime")


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesPrice:
    """One price of one field for a contract (or, for ``continuous_price``, a series)."""

    subject_id: str  # instrument id; series id for continuous_price
    field: FuturesPriceField
    value: Decimal | None  # None only for an unresolved continuous value
    observed_on: date  # session, fixing or series day
    observed_at: datetime  # trade time, publication time or series cutoff
    received_at: datetime
    source: str
    version: int = 1
    provisional: bool = False  # an estimate (a partial average, an unconfirmed price)
    unit: str | None = None
    reference: str = ""  # trade id, price version, series definition

    def __post_init__(self):
        if not self.subject_id or not self.source:
            raise FuturesValidationError("A price names its subject and its source")
        object.__setattr__(self, "field", FuturesPriceField(self.field))
        if type(self.observed_on) is not date:
            raise FuturesValidationError("observed_on must be a date")
        _aware(self.observed_at, "observed_at")
        _aware(self.received_at, "received_at")
        if self.received_at < self.observed_at and self.field is not FuturesPriceField.CONTINUOUS_PRICE:
            raise FuturesValidationError("A price cannot be received before it is observed")
        if self.value is None:
            if self.field is not FuturesPriceField.CONTINUOUS_PRICE:
                raise FuturesValidationError(f"A {self.field.value} price has a value")
        else:
            object.__setattr__(self, "value", exact_decimal(self.value, "value"))
        if type(self.version) is not int or self.version < 1:
            raise FuturesValidationError("version is a positive whole number")


@dataclass(frozen=True, slots=True)
class FuturesPriceSet:
    prices: tuple[FuturesPrice, ...] = ()

    @classmethod
    def of(cls, prices: Iterable[FuturesPrice]) -> FuturesPriceSet:
        prices = tuple(prices)
        if not all(isinstance(p, FuturesPrice) for p in prices):
            raise FuturesValidationError("A price set holds FuturesPrice records")
        keys = [(p.subject_id, p.field, p.observed_on, p.version, p.reference) for p in prices]
        if len(set(keys)) != len(keys):
            raise FuturesValidationError("A price appears twice in the set")
        return cls(tuple(sorted(prices, key=lambda p: (p.subject_id, p.field.value, p.observed_on, p.version,
                                                        p.observed_at, p.reference))))

    def add(self, *prices: FuturesPrice) -> FuturesPriceSet:
        return FuturesPriceSet.of((*self.prices, *prices))

    def visible(self, subject_id: str, field: FuturesPriceField | str, *, known_at: datetime,
                on: date | None = None) -> tuple[FuturesPrice, ...]:
        field = FuturesPriceField(field)
        return tuple(p for p in self.prices if p.subject_id == str(subject_id) and p.field is field
                     and p.received_at <= known_at and (on is None or p.observed_on <= on))

    def get(self, subject_id: str, field: FuturesPriceField | str, *, known_at: datetime,
            on: date | None = None) -> FuturesPrice | None:
        """The latest price of exactly ``field``: latest day, then latest version, then latest observation.

        Never another field: asking for a daily settlement that has not
        arrived gives None, whatever trades are known.
        """
        field = FuturesPriceField(field)
        visible = self.visible(subject_id, field, known_at=known_at, on=on)
        if visible:
            return max(visible, key=lambda p: (p.observed_on, p.version, p.observed_at))
        if field is FuturesPriceField.PRIOR_SETTLEMENT:
            return self._derived_prior(subject_id, known_at=known_at, on=on)
        return None

    def _derived_prior(self, subject_id, *, known_at, on):
        """The previous session's daily settlement, worked out from what is visible at ``known_at``."""
        daily = self.visible(subject_id, FuturesPriceField.DAILY_SETTLEMENT, known_at=known_at, on=on)
        sessions = sorted({p.observed_on for p in daily})
        if len(sessions) < 2:
            return None
        previous = max((p for p in daily if p.observed_on == sessions[-2]), key=lambda p: (p.version, p.observed_at))
        return FuturesPrice(subject_id=previous.subject_id, field=FuturesPriceField.PRIOR_SETTLEMENT,
                            value=previous.value, observed_on=previous.observed_on, observed_at=previous.observed_at,
                            received_at=previous.received_at, source=previous.source, version=previous.version,
                            unit=previous.unit, reference=previous.reference)

    def fields(self, subject_id: str, *, known_at: datetime) -> frozenset[FuturesPriceField]:
        return frozenset(p.field for p in self.prices if p.subject_id == str(subject_id) and p.received_at <= known_at)


# ------------------------------------------------------------------------------------------- extraction


def from_trade(trade: FuturesTrade, *, received_at: datetime | None = None, source: str = "execution"
               ) -> FuturesPrice:
    """The execution price of one trade."""
    return FuturesPrice(subject_id=str(trade.instrument.instrument_id), field=FuturesPriceField.TRADE_PRICE,
                        value=trade.price, observed_on=trade.executed_at.date(), observed_at=trade.executed_at,
                        received_at=received_at or trade.executed_at, source=source, reference=str(trade.trade_id),
                        unit=trade.instrument.economics.quotation_unit)


def last_price(instrument_id: str, price, *, traded_at: datetime, received_at: datetime, source: str,
               unit: str | None = None) -> FuturesPrice:
    """A supplied latest traded price."""
    return FuturesPrice(subject_id=str(instrument_id), field=FuturesPriceField.LAST_PRICE, value=price,
                        observed_on=traded_at.date(), observed_at=traded_at, received_at=received_at, source=source,
                        unit=unit)


def _from_settlement(price: SettlementPrice, field: FuturesPriceField) -> FuturesPrice:
    return FuturesPrice(subject_id=price.instrument_id, field=field, value=price.price, observed_on=price.session,
                        observed_at=price.published_at, received_at=price.received_at, source=price.source,
                        version=price.version, reference=f"{price.session.isoformat()}@v{price.version}")


def from_settlement_book(book: SettlementPriceBook, instrument_id: str) -> tuple[FuturesPrice, ...]:
    """Every daily settlement version in the book, as ``daily_settlement`` prices.

    No ``prior_settlement`` is stored: ``FuturesPriceSet.get`` works it out
    at each query from the daily prices visible at that cutoff, so it is
    always the session before the latest one known then.
    """
    return tuple(_from_settlement(p, FuturesPriceField.DAILY_SETTLEMENT) for p in book.prices
                 if p.instrument_id == str(instrument_id) and p.kind is SettlementPriceKind.DAILY)


def from_final(final: FinalPrice, *, unit: str | None = None) -> FuturesPrice | None:
    """A final price as ``final_settlement``, or ``delivery_settlement`` for physical delivery.

    An estimate (such as a partial average) is marked provisional; a final
    price without a value gives None.
    """
    if final.price is None:
        return None
    field = FuturesPriceField.DELIVERY_SETTLEMENT if final.kind is FinalPriceKind.PHYSICAL_DELIVERY \
        else FuturesPriceField.FINAL_SETTLEMENT
    return FuturesPrice(subject_id=final.instrument_id, field=field, value=final.price, observed_on=final.determined_on,
                        observed_at=final.published_at, received_at=final.received_at, source=final.kind.value,
                        provisional=final.status is not FinalPriceStatus.FINAL, unit=unit, reference=final.kind.value)


def from_series(series) -> tuple[FuturesPrice, ...]:
    """Each value of a built continuous series, received when the series was built."""
    lineage = series.lineage
    return tuple(FuturesPrice(subject_id=series.definition.series_id, field=FuturesPriceField.CONTINUOUS_PRICE,
                              value=v.value, observed_on=v.day, observed_at=lineage.known_at,
                              received_at=lineage.built_at, source=lineage.definition_key,
                              provisional=v.value is None, reference=lineage.fingerprint)
                 for v in series.values)
