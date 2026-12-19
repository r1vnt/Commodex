"""Tests for Section 54 — Performance, columnar/vectorised parity, O(1) lookups, and thread safety."""

from __future__ import annotations

import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from hypothesis import given, settings, strategies as st

from commodex.instruments.observables import (
    InMemoryObservationProvider,
    ObservableReference,
    Observation,
    ObservationContext,
    ObservationKey,
    ObservationRegistry,
    ObservationRequirement,
    ObservationValue,
)
from commodex.instruments.observables.adapters import CachingObservationAdapter
from commodex.instruments.observables.aggregation import (
    AggregationInput,
    aggregate_weighted_mean,
)
from commodex.instruments.observables.enums import ObservationStatus
from commodex.instruments.observables.exceptions import (
    InvalidObservationValueError,
    MissingObservationError,
)
from commodex.instruments.observables.paths import (
    BINARY64_PARITY_TOLERANCE,
    ColumnarObservationSeries,
    PathPoint,
    compute_path_extrema,
    create_realised_path,
)
from commodex.instruments.observables.returns import (
    PricePoint,
    compute_log_return_series,
    compute_simple_return_series,
)
from commodex.instruments.observables.snapshots import (
    ObservationSnapshotBuilder,
    SnapshotObservationEntry,
)

T = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)
_amount = st.decimals(min_value=-100000, max_value=100000, places=5)
_pos_price = st.decimals(min_value=Decimal("0.01"), max_value=Decimal("10000"), places=4)
_pos_weight = st.integers(1, 500)


@settings(max_examples=30, deadline=None)
@given(st.lists(st.tuples(_amount, _pos_weight), min_size=2, max_size=32))
def test_section_54_columnar_vectorised_matches_decimal_scalar_reference(samples) -> None:
    """Zero-dependency binary64 columnar reductions match Decimal scalar reference within documented tolerance."""
    values, weights = zip(*samples)
    col = ColumnarObservationSeries(values, weights=weights, unit="EUR/MWh")

    scalar_mean = aggregate_weighted_mean(
        [
            AggregationInput(observation_id=str(i), value=v, weight=Decimal(w), unit="EUR/MWh")
            for i, (v, w) in enumerate(samples)
        ]
    )
    points = [
        PathPoint(observation_id=str(i), timestamp=T + timedelta(hours=i), value=v, unit="EUR/MWh")
        for i, v in enumerate(values)
    ]
    scalar_ext = compute_path_extrema(create_realised_path("P", observable_reference="PWR", points=points, unit="EUR/MWh"))

    assert col.extrema() == (float(scalar_ext.minimum_value), float(scalar_ext.maximum_value))
    max_abs = max(1.0, max(abs(x) for x in col.values))
    assert abs(col.mean() - float(scalar_mean.value)) <= BINARY64_PARITY_TOLERANCE * max_abs

    # Immutability: read-only memoryview cannot be mutated in-place
    assert col.values.readonly is True
    with pytest.raises(TypeError):
        col.values[0] = 0.0  # type: ignore[index]


@settings(max_examples=20, deadline=None)
@given(st.lists(_pos_price, min_size=2, max_size=20))
def test_section_54_columnar_returns_and_transforms_match_scalar(prices) -> None:
    col = ColumnarObservationSeries(prices, unit="USD/bbl", currency="USD")
    pts = [
        PricePoint(reference_date=(T + timedelta(days=i)).date(), value=p, unit="USD/bbl", currency="USD")
        for i, p in enumerate(prices)
    ]

    col_simple = col.simple_returns().values
    dec_simple = compute_simple_return_series("OIL", pts)
    for cs, ds in zip(col_simple, dec_simple, strict=True):
        tol = BINARY64_PARITY_TOLERANCE * max(1.0, abs(float(ds.value)))
        assert abs(cs - float(ds.value)) <= tol

    col_log = col.log_returns().values
    dec_log = compute_log_return_series("OIL", pts)
    for cl, dl in zip(col_log, dec_log, strict=True):
        tol = BINARY64_PARITY_TOLERANCE * max(1.0, abs(float(dl.value)))
        assert abs(cl - float(dl.value)) <= tol

    # Scale, shift, cumulative_sum & overflow guard
    scaled = col.scale(2)
    assert abs(scaled.mean() - 2.0 * col.mean()) <= BINARY64_PARITY_TOLERANCE * max(1.0, abs(scaled.mean()))
    shifted = col.shift(10)
    assert abs(shifted.mean() - (col.mean() + 10.0)) <= BINARY64_PARITY_TOLERANCE * max(1.0, abs(shifted.mean()))
    csum = col.cumulative_sum()
    assert len(csum) == len(col)

    # Overflow-safe large binary64 cancellation & missing/non-positive guards
    assert ColumnarObservationSeries([-1e308, 1e308], weights=[1e308, 1e308], unit="kg").mean() == 0.0
    with pytest.raises(MissingObservationError):
        ColumnarObservationSeries([1.0, float("nan")], unit="kg")
    with pytest.raises(InvalidObservationValueError):
        ColumnarObservationSeries([10.0, 0.0], unit="USD/bbl").log_returns()


def test_section_54_indexed_snapshot_lookup_and_columnar_from_observations() -> None:
    builder = ObservationSnapshotBuilder(
        snapshot_id="snap-indexed",
        knowledge_time=T + timedelta(days=2),
        implementation_version="commodex-0.1.0",
    )
    for i in range(200):
        builder.add_observation(
            SnapshotObservationEntry(
                observation_id=f"obs-{i:04d}",
                observable_id="FLOW.POWER.HH",
                series_key=f"2027-01-01:SP{i:04d}",
                value=Decimal(i),
                unit="MWh",
                status=ObservationStatus.FINAL,
                knowledge_time=T,
            )
        )
    snap = builder.build()
    assert snap.get_observation("obs-0150").value == Decimal("150")
    assert snap.get_observation_by_key("FLOW.POWER.HH", "2027-01-01:SP0150").observation_id == "obs-0150"
    assert snap.get_observation("missing") is None

    # Pack directly from snapshot entries / PathPoints into columnar series without dict overhead
    col = ColumnarObservationSeries.from_observations(snap.observations)
    assert len(col) == 200
    assert col.extrema() == (0.0, 199.0)


def test_section_54_thread_safety_registry_and_caching_adapter() -> None:
    ref = ObservableReference(observable_id="PRICE.OIL", observation_type="price")
    keys = [ObservationKey(observation_date=(T + timedelta(days=i)).date()) for i in range(24)]
    obs = [
        Observation(
            observation_id=f"oil-{i}",
            observable_reference=ref,
            observation_key=k,
            value=ObservationValue(value_type="decimal", value=Decimal(70 + i), unit="USD/bbl", currency="USD"),
            available_at=T,
            status="final",
        )
        for i, k in enumerate(keys)
    ]
    base_provider = InMemoryObservationProvider(obs, provider_id="mem")
    cached = CachingObservationAdapter(base_provider, maxsize=16)
    registry = ObservationRegistry()
    registry.register_provider(cached)

    reqs = [
        ObservationRequirement(requirement_id=f"req-{i}", observable_reference=ref, observation_key=k)
        for i, k in enumerate(keys)
    ]
    ctx = ObservationContext(as_of=T)

    def _worker(idx: int) -> Decimal:
        if idx % 7 == 0:
            cached.clear()
        res = cached.get_observation(reqs[idx % len(reqs)], context=ctx)
        assert res.observation is not None
        return res.observation.value.value

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_worker, range(96)))

    for idx, val in enumerate(results):
        assert val == Decimal(70 + (idx % len(reqs)))


def test_section_54_lazy_import_no_heavy_deps() -> None:
    subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            (
                "import sys; "
                "import commodex.instruments.observables; "
                "assert not {'numpy', 'pandas', 'pyarrow', 'commodex.core.units.registry'}.intersection(sys.modules); "
                "import commodex.instruments.observables.paths.numerical; "
                "assert not {'numpy', 'pandas', 'pyarrow'}.intersection(sys.modules)"
            ),
        ],
        check=True,
    )
