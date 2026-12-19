"""Generated invariants over synthetic observations and their processing boundaries."""
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from hypothesis import given, settings, strategies as st
from commodex.instruments.observables import (
    InMemoryObservationProvider, ObservableReference, Observation, ObservationContext,
    ObservationKey, ObservationRegistry, ObservationRequirement, ObservationResolver,
    ObservationSnapshot, ObservationValue,
)
from commodex.instruments.observables.aggregation import AggregationInput, aggregate_weighted_mean
from commodex.instruments.observables.derived import DerivedInputValue, derive_bid_ask_midpoint
from commodex.instruments.observables.fingerprinting import fingerprint, fingerprint_revision
from commodex.instruments.observables.flows import (
    create_cumulative_meter_reading, derive_interval_flows_from_meter_readings,
)
from commodex.instruments.observables.fx import create_spot_fx, invert_fx_observation
from commodex.instruments.observables.inventory import (
    create_opening_inventory, create_closing_inventory, reconcile_inventory,
)
from commodex.instruments.observables.normalisation import normalise_observation
from commodex.instruments.observables.paths import NumericPath, PathPoint, create_realised_path, compute_path_extrema
from commodex.instruments.observables.serialisation import to_bytes, from_bytes
from commodex.instruments.observables.versioning import revise_observation, resolve_observation_revision

T = datetime(2027, 1, 1, tzinfo=UTC)
REF = ObservableReference(observable_id="TEST", observation_type="quantity")
KEY = ObservationKey(observation_date=T.date())
REQ = ObservationRequirement(requirement_id="r", observable_reference=REF, observation_key=KEY)
amount = st.decimals(min_value=-100000, max_value=100000, places=5)
positive = st.integers(1, 10000)
generated = settings(max_examples=25, deadline=None)


def record(x):
    return Observation(observation_id="original", observable_reference=REF, observation_key=KEY,
                       available_at=T, value=ObservationValue(value_type="decimal", value=x, unit="kg"),
                       status="final")


@generated
@given(st.decimals(min_value=0, max_value=100000, places=5))
def test_unit_roundtrip_immutability_and_canonical_identity(x):
    source = record(x)
    raw = to_bytes(source)
    tonnes = normalise_observation(source, target_unit="tonne")
    assert tonnes.value.value == x / 1000
    assert normalise_observation(tonnes, target_unit="kg").value.value == x
    with pytest.raises(FrozenInstanceError):
        source.value.value = D(0)
    restored = from_bytes(raw)
    assert restored.value.value.as_tuple() == x.as_tuple()
    assert to_bytes(restored) == to_bytes(source) == raw
    assert fingerprint(restored) == fingerprint(source)
    assert fingerprint_revision(restored) == fingerprint_revision(source)


@generated
@given(positive)
def test_fx_inverse(n):
    rate = D(n) / 100
    spot = create_spot_fx("EUR/USD", rate=rate, reference_timestamp=T, provider="test")
    restored = invert_fx_observation(invert_fx_observation(spot))
    assert abs(restored.rate - rate) <= rate * D("1e-25")


@generated
@given(st.lists(st.tuples(amount, positive), min_size=2, max_size=16))
def test_weighted_range_coverage_and_path_extrema(samples):
    values, weights = zip(*samples)
    inputs = [AggregationInput(observation_id=str(i), value=v, weight=D(w), unit="kg")
              for i, (v, w) in enumerate(samples)]
    result = aggregate_weighted_mean(inputs, expected_weight=sum(weights) + 1)
    assert result.coverage.included_weight == sum(weights) < result.coverage.expected_weight
    points = [PathPoint(observation_id=str(i), timestamp=T + timedelta(hours=i), value=v, unit="kg")
              for i, v in enumerate(values)]
    extrema = compute_path_extrema(create_realised_path("P", observable_reference="TEST",
                                                      points=points, unit="kg"))
    assert min(values) == extrema.minimum_value <= result.value <= extrema.maximum_value == max(values)


@generated
@given(st.lists(st.tuples(amount, st.integers(0, 500)), min_size=1, max_size=30))
def test_vectorised_matches_decimal(samples):
    np = pytest.importorskip("numpy")
    values, weights = zip(*samples)
    weights = (1, *weights[1:])
    column = NumericPath(np.asarray(values, dtype=np.float64), weights=weights, unit="kg")
    scalar = aggregate_weighted_mean([AggregationInput(observation_id=str(i), value=v, weight=D(w),
                                                      unit="kg") for i, (v, w) in enumerate(zip(values, weights))])
    assert column.extrema() == (float(min(values)), float(max(values)))
    assert abs(column.mean() - float(scalar.value)) <= 1e-12 * max(1, max(map(abs, column.values)))


@generated
@given(amount, positive)
def test_revision_history_and_cutoff(x, seconds):
    source = record(x)
    later = T + timedelta(seconds=seconds)
    correction = revise_observation(source, observation_id="new", revision_id="2",
                                    recorded_at=later, published_at=later, available_at=later,
                                    value=replace(source.value, value=x + 1))
    assert resolve_observation_revision([source, correction], as_of=later) == correction
    assert resolve_observation_revision([correction, source], as_of=T) == source
    def capture(rows):
        result = ObservationResolver().resolve(REQ, observations=rows, context=ObservationContext(as_of=T))
        return ObservationSnapshot.from_resolutions([result], knowledge_time=T)
    assert capture([source]).fingerprint == capture([correction, source]).fingerprint


@generated
@given(amount, positive)
def test_derived_reproducibility(x, spread):
    bid = DerivedInputValue(observable_id="BID", value=x, unit="USD/bbl")
    ask = replace(bid, observable_id="ASK", value=x + spread)
    def mid():
        return derive_bid_ask_midpoint(bid, ask, derived_id="MID", observation_id="m")
    assert mid().value == x + D(spread) / 2
    assert fingerprint(mid()) == fingerprint(mid())


@generated
@given(positive, positive, positive)
def test_inventory_and_cumulative_movement(initial, incoming, outgoing):
    attrs = dict(facility_id="F", commodity="oil", unit="bbl")
    opening = create_opening_inventory("A", value=D(initial + outgoing), as_of_date=T.date(), **attrs)
    closing = create_closing_inventory("B", value=D(initial + incoming),
                                       as_of_date=T.date() + timedelta(days=1), **attrs)
    result = reconcile_inventory(opening=opening, observed_closing=closing, inflows=D(incoming),
                                 outflows=D(outgoing))
    assert result.is_reconciled and result.unexplained_variance == 0
    readings = [create_cumulative_meter_reading("M", reading_at=T + timedelta(hours=i),
                                                reading_value=D(x), unit="MWh")
                for i, x in enumerate((initial, initial + incoming, initial + incoming + outgoing))]
    intervals = derive_interval_flows_from_meter_readings(readings, flow_id_prefix="M")
    assert sum(v.value for v in intervals) == incoming + outgoing


@generated
@given(st.permutations(("a", "b", "c")), amount)
def test_provider_order_and_missing_safety(order, x):
    registry = ObservationRegistry()
    for name in order:
        registry.register_provider(InMemoryObservationProvider([record(x)], provider_id=name),
                                   priority={"a": 1, "b": 2, "c": 3}[name])
    resolver = ObservationResolver(registry)
    assert resolver.resolve(REQ, policy="provider_priority").provider_reference == "c"
    missing = replace(record(x), value=None, availability="missing")
    assert resolver.resolve(REQ, observations=[missing]).observation is None
