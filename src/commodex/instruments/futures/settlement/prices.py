"""Settlement prices as published, versioned and received.

Every price keeps two times: ``published_at`` (when the exchange or index
published it) and ``received_at`` (when Commodex learned of it). Revisions
are new versions of the same session's price, never edits, so a settlement
already struck on version 1 stays explainable after version 2 arrives.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from itertools import pairwise

from ..exceptions import FuturesValidationError, InvalidFuturesPriceError
from ..types import exact_decimal

__all__ = [
    "SettlementPrice",
    "SettlementPriceBook",
    "SettlementPriceKind",
]


class SettlementPriceKind(StrEnum):
    DAILY = "daily"
    FINAL = "final"
    INTRADAY_MARK = "intraday_mark"


def _aware(value, name):
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise FuturesValidationError(f"{name} must be a timezone-aware datetime")
    return value


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementPrice:
    """One version of one session's settlement price for one listed contract (in quoted units)."""

    instrument_id: str
    session: date
    price: Decimal
    published_at: datetime
    received_at: datetime
    version: int = 1
    kind: SettlementPriceKind = SettlementPriceKind.DAILY
    source: str = ""
    reason: str = ""  # why a revision was published

    def __post_init__(self):
        object.__setattr__(self, "instrument_id", str(self.instrument_id))
        if type(self.session) is not date:
            raise FuturesValidationError("session is a date")
        object.__setattr__(self, "price", exact_decimal(self.price, "price"))
        _aware(self.published_at, "published_at")
        _aware(self.received_at, "received_at")
        if self.received_at < self.published_at:
            raise FuturesValidationError("A price cannot be received before it is published")
        if type(self.version) is not int or self.version < 1:
            raise FuturesValidationError("version is a whole number from 1")
        object.__setattr__(self, "kind", SettlementPriceKind(self.kind))

    @property
    def key(self) -> tuple[str, date, SettlementPriceKind]:
        return self.instrument_id, self.session, self.kind

    def revise(self, price, *, published_at: datetime, received_at: datetime, reason: str) -> SettlementPrice:
        """The next version of this price."""
        if not reason:
            raise FuturesValidationError("A revised settlement price states why it was revised")
        return replace(self, price=price, published_at=published_at, received_at=received_at,
                       version=self.version + 1, reason=reason)


@dataclass(frozen=True, slots=True)
class SettlementPriceBook:
    """An append-only set of settlement price versions."""

    prices: tuple[SettlementPrice, ...] = ()

    def __post_init__(self):
        seen = {}
        for price in self.prices:
            if not isinstance(price, SettlementPrice):
                raise FuturesValidationError("A settlement price book holds SettlementPrice records")
            versions = seen.setdefault(price.key, [])
            if price.version in {v.version for v in versions}:
                raise FuturesValidationError(
                    f"Version {price.version} of {price.instrument_id} {price.session} is recorded twice")
            versions.append(price)
        for versions in seen.values():
            ordered = sorted(versions, key=lambda p: p.version)
            if [p.version for p in ordered] != list(range(1, len(ordered) + 1)):
                raise FuturesValidationError(f"Versions of {ordered[0].instrument_id} {ordered[0].session} have gaps")
            for earlier, later in pairwise(ordered):
                if later.received_at < earlier.received_at:
                    raise InvalidFuturesPriceError(
                        f"Version {later.version} of {later.instrument_id} {later.session} was received before "
                        f"version {earlier.version}")

    def add(self, *prices: SettlementPrice) -> SettlementPriceBook:
        return SettlementPriceBook(prices=(*self.prices, *prices))

    def versions(self, instrument_id, session: date, kind: SettlementPriceKind | str = SettlementPriceKind.DAILY,
                 *, known_at: datetime | None = None) -> tuple[SettlementPrice, ...]:
        kind = SettlementPriceKind(kind)
        return tuple(sorted((p for p in self.prices
                             if p.instrument_id == str(instrument_id) and p.session == session and p.kind is kind
                             and (known_at is None or p.received_at <= known_at)),
                            key=lambda p: p.version))

    def latest(self, instrument_id, session: date, kind: SettlementPriceKind | str = SettlementPriceKind.DAILY,
               *, known_at: datetime | None = None) -> SettlementPrice | None:
        """The newest version received by ``known_at`` (all versions when omitted)."""
        versions = self.versions(instrument_id, session, kind, known_at=known_at)
        return versions[-1] if versions else None

    def revisions_after(self, instrument_id, session: date, after: datetime, *, known_at: datetime | None = None,
                        kind: SettlementPriceKind | str = SettlementPriceKind.DAILY) -> tuple[SettlementPrice, ...]:
        """Versions received after ``after`` and by ``known_at``, oldest first."""
        return tuple(p for p in self.versions(instrument_id, session, kind, known_at=known_at)
                     if p.received_at > after)

    @staticmethod
    def of(prices: Iterable[SettlementPrice]) -> SettlementPriceBook:
        return SettlementPriceBook(prices=tuple(prices))
