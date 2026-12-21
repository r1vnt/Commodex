"""Offline resolution context. Providers receive Base's explicit information cutoff."""

from dataclasses import dataclass

from ...core.calendar.types import UTCTimestamp
from ...core.conventions.enums import MissingDataPolicy
from ..base.context import InstrumentResolutionContext, ObservationProviderProtocol
from ..cashflows.context import CashFlowContext
from ..cashflows.protocols import CalendarProvider
from ..observables.types import ObservationContext, ObservationSnapshot
from ..specifications.protocols import ProductSpecificationProvider
from .exceptions import MissingSpotInputError, SpotValidationError
from .protocols import (
    AcceptanceProvider, AuctionResultProvider, DeliveryRecordProvider, InspectionProvider,
    MeasurementProvider, NominationProvider, RegistryTransferProvider, SpotConventionProvider,
    SpotTradeProvider, TenderResultProvider, WarehouseTransferProvider,
)


@dataclass(frozen=True, kw_only=True)
class SpotContext(InstrumentResolutionContext):
    """Base as_of is the knowledge cutoff. A nested observation cutoff may be earlier.

    Operational providers expose evidence for explicit lifecycle recording. A
    measurement provider can supply resolution inputs when records are omitted.
    """

    observation_snapshot: ObservationSnapshot | None = None
    observation_provider: ObservationProviderProtocol | None = None
    observation_context: ObservationContext | None = None
    cashflow_context: CashFlowContext | None = None
    missing_data_policy: MissingDataPolicy | None = None
    specification_provider: ProductSpecificationProvider | None = None
    calendar_provider: CalendarProvider | None = None
    convention_provider: SpotConventionProvider | None = None
    trade_provider: SpotTradeProvider | None = None
    delivery_provider: DeliveryRecordProvider | None = None
    nomination_provider: NominationProvider | None = None
    measurement_provider: MeasurementProvider | None = None
    inspection_provider: InspectionProvider | None = None
    acceptance_provider: AcceptanceProvider | None = None
    registry_provider: RegistryTransferProvider | None = None
    warehouse_provider: WarehouseTransferProvider | None = None
    auction_provider: AuctionResultProvider | None = None
    tender_provider: TenderResultProvider | None = None

    def __post_init__(self):
        super().__post_init__()
        cash = self.cashflow_context
        obs = self.observation_context
        if cash is not None and not isinstance(cash, CashFlowContext):
            raise SpotValidationError("Expected a CashFlowContext")
        if obs is not None and not isinstance(obs, ObservationContext):
            raise SpotValidationError("Expected an ObservationContext")
        policy = self.missing_data_policy
        if policy is not None:
            policy = MissingDataPolicy(policy)
        if cash is not None:
            if cash.specification_version is not None:
                if self.specification_version not in (None, cash.specification_version):
                    raise SpotValidationError("Conflicting specification versions")
                object.__setattr__(self, "specification_version", cash.specification_version)
            if self.as_of is not None and self.as_of.value != cash.knowledge_time:
                raise SpotValidationError("Conflicting cashflow knowledge time")
            if obs is not None and obs != cash.observation_context:
                raise SpotValidationError("Conflicting observation contexts")
            if policy is not None and policy != cash.missing_data_policy:
                raise SpotValidationError("Conflicting missing data policies")
            if cash.calendar_provider is not None:
                if self.calendar_provider is not None and self.calendar_provider is not cash.calendar_provider:
                    raise SpotValidationError("Conflicting calendar providers")
                object.__setattr__(self, "calendar_provider", cash.calendar_provider)
            obs = cash.observation_context
            policy = cash.missing_data_policy
            object.__setattr__(self, "as_of", UTCTimestamp(cash.knowledge_time))
            object.__setattr__(self, "observation_context", obs)
        object.__setattr__(self, "missing_data_policy", policy or MissingDataPolicy.DEFER)
        if obs is not None and obs.as_of is not None:
            if self.as_of is None:
                object.__setattr__(self, "as_of", UTCTimestamp(obs.as_of))
            elif obs.as_of > self.as_of.value:
                raise SpotValidationError("Observation context exceeds the knowledge cutoff")
        if self.specification_provider is not None and self.specification_resolver is not None:
            raise SpotValidationError("Supply one specification source")
        if self.calendar_provider is not None and self.calendar_resolver is not None:
            raise SpotValidationError("Supply one calendar source")
        for name, protocol in _PROVIDERS.items():
            value = getattr(self, name)
            if value is not None and not isinstance(value, protocol):
                raise SpotValidationError(f"{name} must implement {protocol.__name__}")
        if self.observation_snapshot is not None and not isinstance(self.observation_snapshot, ObservationSnapshot):
            raise SpotValidationError("Expected an ObservationSnapshot")
        if self.observation_snapshot is not None and self.as_of is not None:
            if self.observation_snapshot.as_of > self.as_of.value:
                raise SpotValidationError("Observation snapshot exceeds the context cutoff")
        if obs and obs.snapshot_id and self.observation_snapshot is not None:
            if obs.snapshot_id != self.observation_snapshot.snapshot_id:
                raise SpotValidationError("Conflicting snapshot identifiers")

    def resolve_calendar(self, reference, day):
        if self.calendar_resolver is not None:
            return self.calendar_resolver.resolve(
                reference.calendar_id, version=reference.version, effective_date=day, as_of=self.as_of,
            )
        if self.calendar_provider is None:
            raise MissingSpotInputError("A calendar source is required")
        calendar = self.calendar_provider.get_calendar(reference.calendar_id)
        if calendar is not None and reference.version is not None:
            if getattr(calendar, "version", None) != reference.version:
                raise SpotValidationError("Calendar provider did not supply the pinned version")
        return calendar


_PROVIDERS = {
    "observation_provider": ObservationProviderProtocol,
    "specification_provider": ProductSpecificationProvider,
    "calendar_provider": CalendarProvider,
    "convention_provider": SpotConventionProvider,
    "trade_provider": SpotTradeProvider,
    "delivery_provider": DeliveryRecordProvider,
    "nomination_provider": NominationProvider,
    "measurement_provider": MeasurementProvider,
    "inspection_provider": InspectionProvider,
    "acceptance_provider": AcceptanceProvider,
    "registry_provider": RegistryTransferProvider,
    "warehouse_provider": WarehouseTransferProvider,
    "auction_provider": AuctionResultProvider,
    "tender_provider": TenderResultProvider,
}
