"""Capability-specific external data provider protocols and internal processing protocols (Section 43).

Every protocol is ``@runtime_checkable`` so custom user implementations are
accepted through structural typing and runtime validation without inheritance
or coupling to future concrete instrument classes. A provider supplying
physical inventory data, for example, implements only
:class:`InventoryObservationProvider` and never needs to implement prices,
weather, or FX interfaces.
"""

from __future__ import annotations

import inspect
from collections.abc import Mapping, Sequence
from datetime import datetime
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

from .enums import (
    MissingObservationPolicy,
    ObservableType,
    ObservationAvailability,
    ObservationStatus,
    ObservationValueType,
    RevisionPolicy,
)
from .requirements import ObservationRequirement as ContractualObservationRequirement
from .snapshots.snapshot import ObservationSnapshot as SealedObservationSnapshot
from .types import (
    ObservableDefinition,
    ObservableId,
    ObservableReference,
    Observation,
    ObservationBatch,
    ObservationContext,
    ObservationFingerprint,
    ObservationId,
    ObservationKey,
    ObservationRequirement as ScheduledObservationRequirement,
    ObservationResult,
    ObservationRevision,
    ObservationSeries,
    ObservationSnapshot,
    ObservationValue,
)

RequirementLike = ContractualObservationRequirement | ScheduledObservationRequirement
SnapshotLike = SealedObservationSnapshot | ObservationSnapshot

__all__ = (
    "RequirementLike",
    "SnapshotLike",
    # Capability registry & runtime validation
    "ProviderCapability",
    "PROVIDER_PROTOCOL_BY_CAPABILITY",
    "detect_provider_capabilities",
    "validate_provider_protocol",
    # Section 43.1–43.4 — 19 Provider protocols
    "ObservableDefinitionProvider",
    "ObservationProvider",
    "ObservationSeriesProvider",
    "HistoricalObservationProvider",
    "PointInTimeObservationProvider",
    "ObservationRevisionProvider",
    "BulkObservationProvider",
    "PriceObservationProvider",
    "BenchmarkObservationProvider",
    "FXObservationProvider",
    "RateObservationProvider",
    "VolatilityObservationProvider",
    "QuantityObservationProvider",
    "FlowObservationProvider",
    "QualityObservationProvider",
    "WeatherObservationProvider",
    "InventoryObservationProvider",
    "EventObservationProvider",
    "ObservationSnapshotProvider",
    # Section 43.5 — 14 Internal processing protocols
    "ObservableProtocol",
    "ObservationProtocol",
    "ObservationRequirementProtocol",
    "ObservationResolverProtocol",
    "ObservationValidatorProtocol",
    "ObservationNormaliserProtocol",
    "ObservationAggregatorProtocol",
    "ObservationTransformationProtocol",
    "ObservationAlignmentProtocol",
    "DerivedObservableProtocol",
    "DerivedObservableEvaluatorProtocol",
    "ObservationCodecProtocol",
    "ObservationFingerprintProtocol",
    "ObservationSnapshotProtocol",
)


# ---------------------------------------------------------------------------
# Section 43.1–43.4 — External Data Socket Provider Protocols (19)
# ---------------------------------------------------------------------------


@runtime_checkable
class ObservableDefinitionProvider(Protocol):
    """Supplies reusable observable definitions and metadata."""

    @property
    def provider_id(self) -> str: ...

    def get_definition(
        self,
        reference: ObservableReference,
        *,
        context: ObservationContext | None = None,
    ) -> ObservableDefinition | None: ...

    def list_definitions(
        self,
        *,
        context: ObservationContext | None = None,
    ) -> Sequence[ObservableDefinition]: ...


@runtime_checkable
class ObservationProvider(Protocol):
    """Common single-observation provider interface (Section 43.2)."""

    @property
    def provider_id(self) -> str: ...

    def get_observation(
        self,
        requirement: RequirementLike,
        *,
        context: ObservationContext,
    ) -> ObservationResult: ...


@runtime_checkable
class ObservationSeriesProvider(Protocol):
    """Time-series observation provider interface (Section 43.3)."""

    def get_series(
        self,
        reference: ObservableReference,
        *,
        start: datetime,
        end: datetime,
        context: ObservationContext,
    ) -> ObservationSeries: ...


@runtime_checkable
class HistoricalObservationProvider(Protocol):
    """Supplies historical observation archives over an explicit time span."""

    def get_historical_observations(
        self,
        reference: ObservableReference,
        *,
        start: datetime,
        end: datetime,
        context: ObservationContext,
    ) -> Sequence[Observation]: ...


@runtime_checkable
class PointInTimeObservationProvider(Protocol):
    """Knowledge-time-aware point-in-time observation provider (Section 43.4)."""

    def get_observation_as_of(
        self,
        requirement: RequirementLike,
        *,
        knowledge_time: datetime,
    ) -> ObservationResult: ...


@runtime_checkable
class ObservationRevisionProvider(Protocol):
    """Supplies historical revision chains for a specific observable key."""

    def get_revisions(
        self,
        reference: ObservableReference,
        *,
        key: ObservationKey,
        context: ObservationContext,
    ) -> Sequence[ObservationRevision | Observation]: ...


@runtime_checkable
class BulkObservationProvider(Protocol):
    """Batch acquisition provider resolving multiple requirements in one call."""

    def get_observations_bulk(
        self,
        requirements: Sequence[RequirementLike],
        *,
        context: ObservationContext,
    ) -> ObservationBatch: ...


@runtime_checkable
class PriceObservationProvider(Protocol):
    """Domain-specific provider supplying commodity price observations."""

    @property
    def provider_id(self) -> str: ...

    def get_price_observation(
        self,
        requirement: RequirementLike,
        *,
        context: ObservationContext,
    ) -> ObservationResult: ...


@runtime_checkable
class BenchmarkObservationProvider(Protocol):
    """Domain-specific provider supplying benchmark and PRA assessment observations."""

    @property
    def provider_id(self) -> str: ...

    def get_benchmark_observation(
        self,
        requirement: RequirementLike,
        *,
        context: ObservationContext,
    ) -> ObservationResult: ...


@runtime_checkable
class FXObservationProvider(Protocol):
    """Domain-specific provider supplying foreign exchange observations."""

    @property
    def provider_id(self) -> str: ...

    def get_fx_observation(
        self,
        requirement: RequirementLike,
        *,
        context: ObservationContext,
    ) -> ObservationResult: ...


@runtime_checkable
class RateObservationProvider(Protocol):
    """Domain-specific provider supplying interest-rate and financing observations."""

    @property
    def provider_id(self) -> str: ...

    def get_rate_observation(
        self,
        requirement: RequirementLike,
        *,
        context: ObservationContext,
    ) -> ObservationResult: ...


@runtime_checkable
class VolatilityObservationProvider(Protocol):
    """Domain-specific provider supplying volatility and correlation observations."""

    @property
    def provider_id(self) -> str: ...

    def get_volatility_observation(
        self,
        requirement: RequirementLike,
        *,
        context: ObservationContext,
    ) -> ObservationResult: ...


@runtime_checkable
class QuantityObservationProvider(Protocol):
    """Domain-specific provider supplying physical commodity quantity measurements."""

    @property
    def provider_id(self) -> str: ...

    def get_quantity_observation(
        self,
        requirement: RequirementLike,
        *,
        context: ObservationContext,
    ) -> ObservationResult: ...


@runtime_checkable
class FlowObservationProvider(Protocol):
    """Domain-specific provider supplying gas, power, and pipeline flow observations."""

    @property
    def provider_id(self) -> str: ...

    def get_flow_observation(
        self,
        requirement: RequirementLike,
        *,
        context: ObservationContext,
    ) -> ObservationResult: ...


@runtime_checkable
class QualityObservationProvider(Protocol):
    """Domain-specific provider supplying laboratory assays and quality measurements."""

    @property
    def provider_id(self) -> str: ...

    def get_quality_observation(
        self,
        requirement: RequirementLike,
        *,
        context: ObservationContext,
    ) -> ObservationResult: ...


@runtime_checkable
class WeatherObservationProvider(Protocol):
    """Domain-specific provider supplying meteorological station and weather index observations."""

    @property
    def provider_id(self) -> str: ...

    def get_weather_observation(
        self,
        requirement: RequirementLike,
        *,
        context: ObservationContext,
    ) -> ObservationResult: ...


@runtime_checkable
class InventoryObservationProvider(Protocol):
    """Domain-specific provider supplying physical inventory, storage, and stock data."""

    @property
    def provider_id(self) -> str: ...

    def get_inventory_observation(
        self,
        requirement: RequirementLike,
        *,
        context: ObservationContext,
    ) -> ObservationResult: ...


@runtime_checkable
class EventObservationProvider(Protocol):
    """Domain-specific provider supplying external event confirmations."""

    @property
    def provider_id(self) -> str: ...

    def get_event_observation(
        self,
        requirement: RequirementLike,
        *,
        context: ObservationContext,
    ) -> ObservationResult: ...


@runtime_checkable
class ObservationSnapshotProvider(Protocol):
    """Provider supplying reproducible sealed observation snapshots."""

    @property
    def provider_id(self) -> str: ...

    def get_snapshot(
        self,
        snapshot_id: str,
        *,
        context: ObservationContext | None = None,
    ) -> SnapshotLike | None: ...


# ---------------------------------------------------------------------------
# Section 43.5 — Internal Processing Protocols (14)
# ---------------------------------------------------------------------------


@runtime_checkable
class ObservableProtocol(Protocol):
    """Structural contract for any reusable observable definition."""

    @property
    def observable_id(self) -> ObservableId | str: ...

    @property
    def observable_type(self) -> ObservableType: ...

    @property
    def value_type(self) -> ObservationValueType: ...


@runtime_checkable
class ObservationProtocol(Protocol):
    """Structural contract for any individual observation record."""

    @property
    def observation_id(self) -> ObservationId | str: ...

    @property
    def observable_reference(self) -> Any: ...

    @property
    def observation_key(self) -> ObservationKey: ...

    @property
    def value(self) -> ObservationValue | Any: ...

    @property
    def status(self) -> ObservationStatus | None: ...

    @property
    def availability(self) -> ObservationAvailability: ...


@runtime_checkable
class ObservationRequirementProtocol(Protocol):
    """Structural contract for any contractual observation requirement."""

    @property
    def requirement_id(self) -> str: ...

    @property
    def observable_reference(self) -> ObservableReference: ...

    @property
    def revision_policy(self) -> RevisionPolicy: ...

    @property
    def missing_data_policy(self) -> MissingObservationPolicy: ...


@runtime_checkable
class ObservationResolverProtocol(Protocol):
    """Resolves a contractual requirement within an explicit :class:`ObservationContext`."""

    def resolve(
        self,
        requirement: RequirementLike,
        *,
        context: ObservationContext,
    ) -> ObservationResult: ...


@runtime_checkable
class ObservationValidatorProtocol(Protocol):
    """Validates an observation record or batch."""

    def validate(
        self,
        observation: Any,
        *,
        context: ObservationContext | None = None,
    ) -> Any: ...


@runtime_checkable
class ObservationNormaliserProtocol(Protocol):
    """Normalises units, currencies, timestamps, or scaling of an observation."""

    def normalise(
        self,
        observation: Any,
        *,
        context: ObservationContext | None = None,
    ) -> Any: ...


@runtime_checkable
class ObservationAggregatorProtocol(Protocol):
    """Aggregates multiple observations into a composite scalar or derived observation."""

    def aggregate(
        self,
        observations: Sequence[Any],
        *,
        context: ObservationContext | None = None,
    ) -> Any: ...


@runtime_checkable
class ObservationTransformationProtocol(Protocol):
    """Applies a deterministic transformation step to an observation or series."""

    def transform(
        self,
        observation: Any,
        *,
        context: ObservationContext | None = None,
    ) -> Any: ...


@runtime_checkable
class ObservationAlignmentProtocol(Protocol):
    """Aligns observations to target timestamps, dates, or intervals."""

    def align(
        self,
        targets: Sequence[Any],
        observations: Sequence[Any],
        *,
        as_of: datetime | None = None,
    ) -> Any: ...


@runtime_checkable
class DerivedObservableProtocol(Protocol):
    """Structural contract for a declaratively defined derived observable."""

    @property
    def observable_id(self) -> ObservableId | str: ...

    @property
    def dependency_references(self) -> Sequence[Any]: ...


@runtime_checkable
class DerivedObservableEvaluatorProtocol(Protocol):
    """Evaluates a derived observable expression from explicitly supplied inputs."""

    def evaluate(
        self,
        definition: Any,
        inputs: Mapping[str, Any],
        *,
        context: ObservationContext | None = None,
    ) -> Any: ...


@runtime_checkable
class ObservationCodecProtocol(Protocol):
    """Serialises and deserialises observable artefacts."""

    def encode(self, obj: Any) -> Any: ...

    def decode(self, payload: Any) -> Any: ...


@runtime_checkable
class ObservationFingerprintProtocol(Protocol):
    """Computes a reproducible content fingerprint for an observable artefact."""

    def fingerprint(self, obj: Any) -> str | ObservationFingerprint: ...


@runtime_checkable
class ObservationSnapshotProtocol(Protocol):
    """Structural contract for an immutable, fingerprinted observation snapshot."""

    @property
    def snapshot_id(self) -> str: ...

    @property
    def knowledge_time(self) -> datetime: ...

    @property
    def observations(self) -> Sequence[Any]: ...

    @property
    def root_fingerprint(self) -> str: ...


# ---------------------------------------------------------------------------
# Capability Discovery & Runtime Structural Validation
# ---------------------------------------------------------------------------


class ProviderCapability(StrEnum):
    """Capability identifiers matching the 19 Section 43.1 provider protocols."""

    DEFINITION = "definition"
    OBSERVATION = "observation"
    SERIES = "series"
    HISTORICAL = "historical"
    POINT_IN_TIME = "point_in_time"
    REVISION = "revision"
    BULK = "bulk"
    PRICE = "price"
    BENCHMARK = "benchmark"
    FX = "fx"
    RATE = "rate"
    VOLATILITY = "volatility"
    QUANTITY = "quantity"
    FLOW = "flow"
    QUALITY = "quality"
    WEATHER = "weather"
    INVENTORY = "inventory"
    EVENT = "event"
    SNAPSHOT = "snapshot"


PROVIDER_PROTOCOL_BY_CAPABILITY: Mapping[ProviderCapability, type[Any]] = {
    ProviderCapability.DEFINITION: ObservableDefinitionProvider,
    ProviderCapability.OBSERVATION: ObservationProvider,
    ProviderCapability.SERIES: ObservationSeriesProvider,
    ProviderCapability.HISTORICAL: HistoricalObservationProvider,
    ProviderCapability.POINT_IN_TIME: PointInTimeObservationProvider,
    ProviderCapability.REVISION: ObservationRevisionProvider,
    ProviderCapability.BULK: BulkObservationProvider,
    ProviderCapability.PRICE: PriceObservationProvider,
    ProviderCapability.BENCHMARK: BenchmarkObservationProvider,
    ProviderCapability.FX: FXObservationProvider,
    ProviderCapability.RATE: RateObservationProvider,
    ProviderCapability.VOLATILITY: VolatilityObservationProvider,
    ProviderCapability.QUANTITY: QuantityObservationProvider,
    ProviderCapability.FLOW: FlowObservationProvider,
    ProviderCapability.QUALITY: QualityObservationProvider,
    ProviderCapability.WEATHER: WeatherObservationProvider,
    ProviderCapability.INVENTORY: InventoryObservationProvider,
    ProviderCapability.EVENT: EventObservationProvider,
    ProviderCapability.SNAPSHOT: ObservationSnapshotProvider,
}

_REQUIRED_KWONLY_PARAMS: Mapping[type[Any], Mapping[str, tuple[str, ...]]] = {
    ObservationProvider: {"get_observation": ("context",)},
    ObservationSeriesProvider: {"get_series": ("start", "end", "context")},
    PointInTimeObservationProvider: {"get_observation_as_of": ("knowledge_time",)},
    HistoricalObservationProvider: {"get_historical_observations": ("start", "end", "context")},
    ObservationRevisionProvider: {"get_revisions": ("key", "context")},
    BulkObservationProvider: {"get_observations_bulk": ("context",)},
}


def detect_provider_capabilities(provider: object) -> frozenset[ProviderCapability]:
    """Detect all provider capabilities satisfied structurally by ``provider`` at runtime."""
    caps: set[ProviderCapability] = set()
    for cap, proto in PROVIDER_PROTOCOL_BY_CAPABILITY.items():
        if isinstance(provider, proto):
            caps.add(cap)
    return frozenset(caps)


def validate_provider_protocol(provider: object, protocol_cls: type[Any]) -> None:
    """Validate at runtime that ``provider`` structurally satisfies ``protocol_cls`` and required method signatures.

    Raises ``TypeError`` with explicit diagnostics if ``provider`` lacks
    required attributes, methods, or mandatory keyword parameters.
    """
    if not isinstance(provider, protocol_cls):
        raise TypeError(
            f"Provider {type(provider).__name__!r} does not structurally implement {protocol_cls.__name__}"
        )

    if hasattr(provider, "provider_id"):
        pid = getattr(provider, "provider_id")
        if not isinstance(pid, str) or not pid.strip():
            raise TypeError(
                f"Provider {type(provider).__name__!r}.provider_id must be a non-empty string"
            )

    req_methods = _REQUIRED_KWONLY_PARAMS.get(protocol_cls, {})
    for method_name, expected_params in req_methods.items():
        fn = getattr(provider, method_name, None)
        if not callable(fn):
            raise TypeError(
                f"Provider {type(provider).__name__!r}.{method_name} must be callable"
            )
        sig = inspect.signature(fn)
        has_var_kw = any(
            p.kind is inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        )
        if not has_var_kw:
            missing = [p for p in expected_params if p not in sig.parameters]
            if missing:
                raise TypeError(
                    f"Provider {type(provider).__name__!r}.{method_name} missing required "
                    f"parameters: {', '.join(missing)}"
                )
