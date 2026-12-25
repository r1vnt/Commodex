"""Protocols for listed futures and the external records they are resolved with.

Every provider is read-only and answers as of an explicit knowledge cutoff
(``known_at``): a record received later must not be returned, so a
resolution can be repeated exactly. Nothing here fetches live data; the
adapters turn exchange and clearing files into the records named below.

Shared protocols are reused where the meaning is the same: observations
come through ``base.context.ObservationProviderProtocol`` and calendars
through ``base.context.CalendarResolverProtocol``.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:  # imported for annotations only, to keep this module free of cycles
    from .base import FuturesInstrument, FuturesProduct
    from .context import FuturesContext
    from .delivery.handoff import DeliveryCase
    from .listing.chain import ChainEntry
    from .margin.requirements import MarginRequirementBook
    from .positions.ledger import PositionLedger
    from .positions.limits import LimitExemption, PositionLimitLevel
    from .resolution.engine import FuturesResolutionInputs
    from .resolution.reconciliation import ClearingStatement
    from .results.resolved_future import ResolvedFuture
    from .settlement.final import FinalPrice
    from .settlement.prices import SettlementPriceBook

__all__ = [
    "ClearingStatementProvider",
    "ContractChainProvider",
    "DeliveryAssignmentProvider",
    "FuturesInstrumentProtocol",
    "FuturesProductProvider",
    "FuturesResolver",
    "FuturesTradeProvider",
    "MarginRequirementProvider",
    "PositionLimitProvider",
    "SettlementPriceProvider",
]


@runtime_checkable
class FuturesInstrumentProtocol(Protocol):
    """One listed maturity: its identity, terms and dates. It carries no price and no direction."""

    @property
    def instrument_id(self): ...
    @property
    def product_id(self): ...
    @property
    def specification(self): ...
    @property
    def commodity(self): ...
    @property
    def maturity(self): ...
    @property
    def economics(self): ...
    @property
    def settlement_terms(self): ...
    @property
    def lifecycle(self): ...
    @property
    def first_trading_date(self) -> date | None: ...
    @property
    def last_trading_date(self) -> date | None: ...

    def event_date(self, event_type) -> date | None: ...


@runtime_checkable
class FuturesProductProvider(Protocol):
    """Product definitions by date and version."""

    def product(self, product_id: str, *, on: date, version: str | None = None) -> FuturesProduct | None:
        """The definition in force on ``on`` (or the stated version); ``None`` if none is known."""
        ...


@runtime_checkable
class ContractChainProvider(Protocol):
    """Listed maturities of a product as known at a cutoff, projected contracts marked as such."""

    def listed_contracts(self, product_id: str, *, known_at: datetime) -> Sequence[ChainEntry]: ...


@runtime_checkable
class SettlementPriceProvider(Protocol):
    """Daily and final settlement prices, with every version received by the cutoff."""

    def settlement_prices(self, instrument_id: str, *, known_at: datetime) -> SettlementPriceBook | None: ...

    def final_price(self, instrument_id: str, *, known_at: datetime) -> FinalPrice | None: ...


@runtime_checkable
class FuturesTradeProvider(Protocol):
    """Executions and their corrections, as the position ledger of a contract."""

    def position_ledger(self, instrument_id: str, *, known_at: datetime) -> PositionLedger | None: ...


@runtime_checkable
class ClearingStatementProvider(Protocol):
    """Clearing-house holdings and payments, used to reconcile what Commodex derives."""

    def statements(self, account_id: str, instrument_id: str, *, known_at: datetime
                   ) -> Sequence[ClearingStatement]: ...


@runtime_checkable
class MarginRequirementProvider(Protocol):
    """Supplied initial and maintenance requirements; Commodex never calculates them."""

    def margin_requirements(self, account_id: str, *, known_at: datetime) -> MarginRequirementBook | None: ...


@runtime_checkable
class PositionLimitProvider(Protocol):
    """Supplied limit levels and exemptions; nothing here decides aggregation or grants exemptions."""

    def limit_levels(self, product_id: str, *, on: date, known_at: datetime) -> Sequence[PositionLimitLevel]: ...

    def exemptions(self, account_id: str, *, on: date, known_at: datetime) -> Sequence[LimitExemption]: ...


@runtime_checkable
class DeliveryAssignmentProvider(Protocol):
    """Tender and assignment results, as delivery cases."""

    def delivery_cases(self, instrument_id: str, *, known_at: datetime) -> Sequence[DeliveryCase]: ...


@runtime_checkable
class FuturesResolver(Protocol):
    """Contract resolution: ``FuturesResolutionEngine`` is the standard implementation."""

    def resolve(self, item: FuturesInstrument, context: FuturesContext,
                inputs: FuturesResolutionInputs | None = None) -> ResolvedFuture: ...
