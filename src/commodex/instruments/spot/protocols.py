"""Structural integration points. Providers supply facts without initiating transactions."""

from datetime import date
from typing import Protocol, runtime_checkable

from ..base.context import CalendarResolverProtocol, ConventionResolverProtocol, ObservationProviderProtocol
from ..base.protocols import InstrumentProtocol
from .base import SpotTrade
from .context import SpotContext
from .identifiers import TradeId
from .requirements import SpotRequirements


@runtime_checkable
class SpotInstrumentProtocol(InstrumentProtocol, Protocol):
    @property
    def trade_date(self) -> date: ...

    def get_requirements(self) -> SpotRequirements: ...


@runtime_checkable
class SpotTradeProvider(Protocol):
    def get_trade(self, trade_id: TradeId, *, context: SpotContext) -> SpotTrade: ...


@runtime_checkable
class SpotInputProvider(Protocol):
    def get_input(self, input_id: str, *, instrument: SpotInstrumentProtocol, context: SpotContext) -> object | None: ...


__all__ = [
    "CalendarResolverProtocol", "ConventionResolverProtocol", "ObservationProviderProtocol",
    "SpotInstrumentProtocol", "SpotTradeProvider", "SpotInputProvider",
]
