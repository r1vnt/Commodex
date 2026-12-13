"""External lifecycle adapters and pluggable provider protocols (Section 25)."""

from .base import (
    AmendmentProvider,
    BaseLifecycleAdapter,
    DeliveryEventProvider,
    ExerciseEventProvider,
    FixingEventProvider,
    HistoricalLifecycleProvider,
    LifecycleAdapterError,
    LifecycleEventProvider,
    LifecycleProviderCategory,
    LifecycleScheduleProvider,
    NominationEventProvider,
    NoticeProvider,
    PaymentEventProvider,
    SettlementEventProvider,
    filter_events_window,
)
from .composite import CompositeConflictPolicy, CompositeLifecycleAdapter
from .csv import CsvLifecycleAdapter
from .custom import CustomLifecycleAdapter, LifecycleProviderRegistry
from .delivery_provider import (
    CallbackDeliveryProvider,
    InMemoryDeliveryProvider,
    InMemoryNominationProvider,
)
from .event_provider import (
    CallbackEventProvider,
    CallbackScheduleProvider,
    FilteredEventProvider,
)
from .json import JsonLifecycleAdapter
from .mapping import MappingLifecycleAdapter
from .memory import InMemoryLifecycleAdapter
from .notice_provider import CallbackNoticeProvider, InMemoryNoticeProvider
from .observation_provider import CallbackFixingProvider, InMemoryFixingProvider
from .settlement_provider import (
    CallbackSettlementProvider,
    InMemoryExerciseProvider,
    InMemoryPaymentProvider,
    InMemorySettlementProvider,
)
from .snapshot import LifecycleAdapterSnapshot, capture_adapter_snapshot

__all__ = (
    # Protocols & base
    "LifecycleAdapterError",
    "LifecycleProviderCategory",
    "LifecycleEventProvider",
    "LifecycleScheduleProvider",
    "NoticeProvider",
    "ExerciseEventProvider",
    "DeliveryEventProvider",
    "NominationEventProvider",
    "FixingEventProvider",
    "SettlementEventProvider",
    "PaymentEventProvider",
    "AmendmentProvider",
    "HistoricalLifecycleProvider",
    "BaseLifecycleAdapter",
    "filter_events_window",
    # Core format & storage adapters
    "InMemoryLifecycleAdapter",
    "MappingLifecycleAdapter",
    "JsonLifecycleAdapter",
    "CsvLifecycleAdapter",
    "CompositeConflictPolicy",
    "CompositeLifecycleAdapter",
    "LifecycleAdapterSnapshot",
    "capture_adapter_snapshot",
    # Dedicated domain providers
    "CallbackEventProvider",
    "FilteredEventProvider",
    "CallbackScheduleProvider",
    "InMemoryNoticeProvider",
    "CallbackNoticeProvider",
    "InMemoryFixingProvider",
    "CallbackFixingProvider",
    "InMemoryDeliveryProvider",
    "CallbackDeliveryProvider",
    "InMemoryNominationProvider",
    "InMemorySettlementProvider",
    "CallbackSettlementProvider",
    "InMemoryPaymentProvider",
    "InMemoryExerciseProvider",
    # Custom & registry
    "CustomLifecycleAdapter",
    "LifecycleProviderRegistry",
)
