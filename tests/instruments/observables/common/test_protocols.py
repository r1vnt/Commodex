"""Unit tests for Section 43 — Provider protocols and internal processing protocols (observables/protocols.py)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.enums import (
    ObservableType,
    ObservationAvailability,
    ObservationStatus,
    ObservationValueType,
)
from commodex.instruments.observables.protocols import (
    BenchmarkObservationProvider,
    BulkObservationProvider,
    DerivedObservableEvaluatorProtocol,
    DerivedObservableProtocol,
    EventObservationProvider,
    FXObservationProvider,
    FlowObservationProvider,
    HistoricalObservationProvider,
    InventoryObservationProvider,
    ObservableDefinitionProvider,
    ObservableProtocol,
    ObservationAggregatorProtocol,
    ObservationAlignmentProtocol,
    ObservationCodecProtocol,
    ObservationFingerprintProtocol,
    ObservationNormaliserProtocol,
    ObservationProtocol,
    ObservationProvider,
    ObservationRequirementProtocol,
    ObservationResolverProtocol,
    ObservationRevisionProvider,
    ObservationSeriesProvider,
    ObservationSnapshotProtocol,
    ObservationSnapshotProvider,
    ObservationTransformationProtocol,
    ObservationValidatorProtocol,
    PROVIDER_PROTOCOL_BY_CAPABILITY,
    PointInTimeObservationProvider,
    PriceObservationProvider,
    ProviderCapability,
    QualityObservationProvider,
    QuantityObservationProvider,
    RateObservationProvider,
    VolatilityObservationProvider,
    WeatherObservationProvider,
    detect_provider_capabilities,
    validate_provider_protocol,
)
from commodex.instruments.observables.requirements import create_requirement
from commodex.instruments.observables.snapshots import ObservationSnapshotBuilder
from commodex.instruments.observables.types import (
    ObservableDefinition,
    ObservableReference,
    Observation,
    ObservationContext,
    ObservationKey,
    ObservationSeries,
    ObservationValue,
)


def _utc(y: int, m: int, d: int, h: int = 12) -> datetime:
    return datetime(y, m, d, h, 0, tzinfo=timezone.utc)


def test_all_nineteen_provider_protocols_and_fourteen_internal_protocols_runtime_checkable() -> None:
    provider_protocols = (
        ObservableDefinitionProvider,
        ObservationProvider,
        ObservationSeriesProvider,
        HistoricalObservationProvider,
        PointInTimeObservationProvider,
        ObservationRevisionProvider,
        BulkObservationProvider,
        PriceObservationProvider,
        BenchmarkObservationProvider,
        FXObservationProvider,
        RateObservationProvider,
        VolatilityObservationProvider,
        QuantityObservationProvider,
        FlowObservationProvider,
        QualityObservationProvider,
        WeatherObservationProvider,
        InventoryObservationProvider,
        EventObservationProvider,
        ObservationSnapshotProvider,
    )
    internal_protocols = (
        ObservableProtocol,
        ObservationProtocol,
        ObservationRequirementProtocol,
        ObservationResolverProtocol,
        ObservationValidatorProtocol,
        ObservationNormaliserProtocol,
        ObservationAggregatorProtocol,
        ObservationTransformationProtocol,
        ObservationAlignmentProtocol,
        DerivedObservableProtocol,
        DerivedObservableEvaluatorProtocol,
        ObservationCodecProtocol,
        ObservationFingerprintProtocol,
        ObservationSnapshotProtocol,
    )
    assert len(provider_protocols) == 19
    assert len(internal_protocols) == 14
    assert len(PROVIDER_PROTOCOL_BY_CAPABILITY) == 19

    class _Empty:
        pass

    empty = _Empty()
    for proto in (*provider_protocols, *internal_protocols):
        assert not isinstance(empty, proto)


def test_capability_isolation_and_custom_structural_providers() -> None:
    # A custom physical inventory provider needs ONLY InventoryObservationProvider —
    # never futures prices, weather, or FX!
    class CustomInventoryProvider:
        @property
        def provider_id(self) -> str:
            return "storage.terminal.a"

        def get_inventory_observation(self, requirement, *, context: ObservationContext):
            return None

    inv = CustomInventoryProvider()
    assert isinstance(inv, InventoryObservationProvider)
    assert not isinstance(inv, PriceObservationProvider)
    assert not isinstance(inv, WeatherObservationProvider)
    assert not isinstance(inv, FXObservationProvider)
    assert detect_provider_capabilities(inv) == frozenset({ProviderCapability.INVENTORY})
    validate_provider_protocol(inv, InventoryObservationProvider)

    # Custom multi-capability provider implementing 43.2, 43.3, and 43.4 without inheriting from Commodex
    class CustomMarketFeedProvider:
        @property
        def provider_id(self) -> str:
            return "custom.market.feed"

        def get_observation(self, requirement, *, context: ObservationContext):
            return None

        def get_series(self, reference: ObservableReference, *, start: datetime, end: datetime, context: ObservationContext):
            return ObservationSeries(observable_reference=reference, observations=())

        def get_observation_as_of(self, requirement, *, knowledge_time: datetime):
            return None

    feed = CustomMarketFeedProvider()
    assert detect_provider_capabilities(feed) == frozenset(
        {
            ProviderCapability.OBSERVATION,
            ProviderCapability.SERIES,
            ProviderCapability.POINT_IN_TIME,
        }
    )
    validate_provider_protocol(feed, ObservationProvider)
    validate_provider_protocol(feed, ObservationSeriesProvider)
    validate_provider_protocol(feed, PointInTimeObservationProvider)

    # Bad signature provider caught at runtime by validate_provider_protocol
    class BrokenPointInTimeProvider:
        def get_observation_as_of(self, requirement):  # missing required knowledge_time parameter!
            return None

    broken = BrokenPointInTimeProvider()
    with pytest.raises(TypeError, match="missing required parameters: knowledge_time"):
        validate_provider_protocol(broken, PointInTimeObservationProvider)

    # Empty provider_id rejected
    class EmptyIdProvider:
        @property
        def provider_id(self) -> str:
            return "   "

        def get_observation(self, requirement, *, context: ObservationContext):
            return None

    with pytest.raises(TypeError, match="provider_id must be a non-empty string"):
        validate_provider_protocol(EmptyIdProvider(), ObservationProvider)


def test_commodex_domain_objects_satisfy_internal_protocols() -> None:
    defn = ObservableDefinition(
        observable_id="PRICE.CRUDE.DAILY",
        observable_type=ObservableType.PRICE,
        value_type=ObservationValueType.DECIMAL,
        name="Daily Crude Price",
        unit="USD/bbl",
        currency="USD",
    )
    assert isinstance(defn, ObservableProtocol)

    obs = Observation(
        observation_id="obs-1",
        observable_reference=ObservableReference(observable_id="PRICE.CRUDE.DAILY"),
        observation_key=ObservationKey(observation_date=date(2026, 7, 1)),
        value=ObservationValue(
            value_type=ObservationValueType.DECIMAL,
            value=Decimal("80.00"),
            unit="USD/bbl",
            currency="USD",
        ),
        status=ObservationStatus.FINAL,
        availability=ObservationAvailability.AVAILABLE,
        published_at=_utc(2026, 7, 1, 18),
        available_at=_utc(2026, 7, 1, 18),
    )
    assert isinstance(obs, ObservationProtocol)

    req = create_requirement(
        requirement_id="req-1",
        observable_reference="PRICE.CRUDE.DAILY",
        observation_key=ObservationKey(observation_date=date(2026, 7, 1)),
    )
    assert isinstance(req, ObservationRequirementProtocol)

    snap = ObservationSnapshotBuilder(
        snapshot_id="snap-1",
        knowledge_time=_utc(2026, 7, 1, 20),
        implementation_version="commodex-0.1.0",
    ).build()
    assert isinstance(snap, ObservationSnapshotProtocol)
