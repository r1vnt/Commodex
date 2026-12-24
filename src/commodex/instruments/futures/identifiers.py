"""Identities for futures products, contracts, trades, holdings, tenders and series.

Product, instrument and contract identities are the shared specification
identifiers and trades use the shared cash-flow ``TradeId``, so a futures
record joins every other layer without translation. The identities below are
specific to listed futures.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..base.types import InstrumentVersion, LegId
from ..cashflows.identifiers import TradeId
from ..specifications.identifiers import (
    CommodityId,
    ContractId,
    InstrumentId,
    ProductId,
    _Identifier,
)

__all__ = [
    "AccountId",
    "ClearingHouseId",
    "CommodityId",
    "ContractId",
    "ContractIdentity",
    "HoldingId",
    "InstrumentId",
    "InstrumentVersion",
    "LegId",
    "ProductId",
    "SeriesId",
    "StrategyId",
    "TenderId",
    "TradeId",
]


class AccountId(_Identifier):
    """A clearing or trading account holding futures positions."""

    __slots__ = ()


class ClearingHouseId(_Identifier):
    __slots__ = ()


class HoldingId(_Identifier):
    """One account's holding in one listed contract."""

    __slots__ = ()


class StrategyId(_Identifier):
    """A package of contracts traded as one (spread, strip, multi-leg)."""

    __slots__ = ()


class TenderId(_Identifier):
    """A delivery tender or notice."""

    __slots__ = ()


class SeriesId(_Identifier):
    """A continuous or constant-maturity price series."""

    __slots__ = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class ContractIdentity:
    """The internal identity of a listed contract: venue, product, maturity and specification version.

    A display symbol such as ``CLZ7`` is only an alias of this identity: a
    symbol can be renamed or reused by the exchange, the identity cannot.
    """

    venue_id: str
    product_id: ProductId
    maturity: str
    specification_version: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "product_id", ProductId(self.product_id))
        for name in ("venue_id", "maturity"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"ContractIdentity.{name} is required")
            object.__setattr__(self, name, value.strip())
        if self.specification_version is not None:
            object.__setattr__(self, "specification_version", str(self.specification_version))

    @classmethod
    def of(cls, instrument) -> ContractIdentity:
        """The identity of a listed FuturesInstrument (its venue, or else its market)."""
        market = instrument.market_reference
        version = instrument.specification.version
        return cls(venue_id=str(market.venue_id or market.market_id), product_id=instrument.product_id,
                   maturity=instrument.maturity.name, specification_version=None if version is None else str(version))

    @property
    def key(self) -> str:
        version = f"@{self.specification_version}" if self.specification_version else ""
        return f"{self.venue_id}:{self.product_id}:{self.maturity}{version}"
