"""Structural integration points. Providers supply facts without initiating transactions."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from ..lifecycle.delivery import DeliveryRecord
    from ..lifecycle.nominations import NominationState
    from ..lifecycle.types import LifecycleEvent
    from ..observables.entitlements import EntitlementTransferObservation
    from ..observables.quantities.types import QuantityObservation
    from .base import SpotInstrument, SpotTrade
    from .context import SpotContext
    from .conventions import SpotConvention
    from .delivery import AcceptanceDecision, InspectionEvidence
    from .markets.auction import AuctionAwards
    from .markets.tender import TenderAwards
    from .results.resolved_spot import SpotResolutionResult
    from .terms import SpotPricingMethod
    from .requirements import SpotRequirements

from ..base.context import CalendarResolverProtocol, ConventionResolverProtocol, ObservationProviderProtocol
from ..base.protocols import InstrumentProtocol
from .identifiers import TradeId


@runtime_checkable
class SpotInstrumentProtocol(InstrumentProtocol, Protocol):
    @property
    def trade_date(self) -> date: ...

    def get_requirements(self) -> SpotRequirements: ...


@runtime_checkable
class SpotProductProtocol(Protocol):
    @property
    def product_id(self) -> str: ...

    def create_instrument(self, **terms) -> SpotInstrument: ...


@runtime_checkable
class SpotPricingProtocol(Protocol):
    @property
    def pricing_method(self) -> SpotPricingMethod: ...

    @property
    def quotation_unit(self) -> str | None: ...

    @property
    def currency(self) -> str | None: ...


@runtime_checkable
class SpotConventionProvider(Protocol):
    def get_conventions(self, instrument: SpotInstrumentProtocol, *,
                        context: SpotContext) -> tuple[SpotConvention, ...]: ...


@runtime_checkable
class SpotResolver(Protocol):
    def resolve(self, instrument: SpotInstrumentProtocol, context: SpotContext) -> "SpotResolutionResult": ...


@runtime_checkable
class SpotTradeProvider(Protocol):
    def get_trade(self, trade_id: TradeId, *, context: SpotContext) -> SpotTrade: ...


@runtime_checkable
class DeliveryRecordProvider(Protocol):
    def get_delivery_records(self, instrument: SpotInstrumentProtocol, *,
                             context: SpotContext) -> tuple[DeliveryRecord, ...]: ...


@runtime_checkable
class NominationProvider(Protocol):
    def get_nominations(self, instrument: SpotInstrumentProtocol, *,
                        context: SpotContext) -> tuple[NominationState, ...]: ...


@runtime_checkable
class MeasurementProvider(Protocol):
    def get_measurements(self, instrument: SpotInstrumentProtocol, *,
                         context: SpotContext) -> tuple[QuantityObservation, ...]: ...


@runtime_checkable
class InspectionProvider(Protocol):
    def get_inspections(self, instrument: SpotInstrumentProtocol, *,
                        context: SpotContext) -> tuple[InspectionEvidence, ...]: ...


@runtime_checkable
class AcceptanceProvider(Protocol):
    def get_acceptances(self, instrument: SpotInstrumentProtocol, *,
                        context: SpotContext) -> tuple[AcceptanceDecision, ...]: ...


@runtime_checkable
class RegistryTransferProvider(Protocol):
    def get_registry_transfers(self, instrument: SpotInstrumentProtocol, *,
                               context: SpotContext) -> tuple[EntitlementTransferObservation, ...]: ...


@runtime_checkable
class WarehouseTransferProvider(Protocol):
    def get_warehouse_transfers(self, instrument: SpotInstrumentProtocol, *,
                                context: SpotContext) -> tuple[LifecycleEvent, ...]: ...


@runtime_checkable
class AuctionResultProvider(Protocol):
    def get_auction_result(self, auction_id: str, *, context: SpotContext) -> AuctionAwards | None: ...


@runtime_checkable
class TenderResultProvider(Protocol):
    def get_tender_result(self, tender_id: str, *, context: SpotContext) -> TenderAwards | None: ...


@runtime_checkable
class SpotInputProvider(Protocol):
    def get_input(self, input_id: str, *, instrument: SpotInstrumentProtocol, context: SpotContext) -> object | None: ...


__all__ = [
    "CalendarResolverProtocol", "ConventionResolverProtocol", "ObservationProviderProtocol",
    "SpotInstrumentProtocol", "SpotTradeProvider", "SpotInputProvider", "SpotResolver",
    "SpotProductProtocol", "SpotPricingProtocol", "SpotConventionProvider",
    "DeliveryRecordProvider", "NominationProvider", "MeasurementProvider", "InspectionProvider",
    "AcceptanceProvider", "RegistryTransferProvider", "WarehouseTransferProvider",
    "AuctionResultProvider", "TenderResultProvider",
]
