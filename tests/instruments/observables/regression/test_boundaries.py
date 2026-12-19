"""Regressions for silent data loss, unsafe history and numerical divergence."""
import subprocess
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from commodex.instruments.observables import (
    InMemoryObservationProvider, ObservableReference, Observation, ObservationContext,
    ObservationKey, ObservationRegistry, ObservationRequirement, ObservationResolver, ObservationValue,
)
from commodex.instruments.observables.adapters import AdapterError, ProviderAdapter
from commodex.instruments.observables.exceptions import (
    InvalidObservationValueError, MissingObservationError, ObservableReferenceError,
)
from commodex.instruments.observables.history.temporal import validate_temporal_eligibility
from commodex.instruments.observables.paths import NumericPath
from commodex.instruments.specifications.quality.limits import ComplianceStatus, QualityConstraint

T = datetime(2027, 1, 1, tzinfo=UTC)
REF = ObservableReference(observable_id="ASSAY", observation_type="quality")
KEY = ObservationKey(observation_date=T.date())
REQ = ObservationRequirement(requirement_id="assay", observable_reference=REF, observation_key=KEY)
ROW = Observation(observation_id="r", observable_reference=REF, observation_key=KEY,
                  value=ObservationValue(value_type="decimal", value=Decimal("25")), status="final")


def test_structured_unknown_and_duplicates():
    with pytest.raises(ObservableReferenceError) as failure:
        ObservationRegistry().get_observable("UNKNOWN")
    assert isinstance(failure.value.__cause__, KeyError)
    for other in (ROW, replace(ROW, value=replace(ROW.value, value=Decimal("26")))):
        with pytest.raises(AdapterError, match="Duplicate"):
            InMemoryObservationProvider([ROW, other])


def test_missing_assay_and_uncertain_publication():
    result = ObservationResolver().resolve(REQ, observations=[])
    assert not result.is_resolved and result.value is None
    rule = QualityConstraint("minimum_copper", ("copper",))
    assert rule.evaluate({}, {"minimum_copper": lambda x: x["copper"] > 20}) == (
        ComplianceStatus.INSUFFICIENT_INFORMATION)
    assert validate_temporal_eligibility(ROW, as_of=T, require_published=True).is_uncertain


def test_bulk_provider_checks_routes_and_cutoffs():
    calls = []
    source = InMemoryObservationProvider([replace(ROW, available_at=T+timedelta(hours=1))])

    class Provider:
        provider_id = "memory"

        def get_observation(self, requirement, *, context):
            pytest.fail("Unexpected single lookup")

        def get_observations_bulk(self, requirements, *, context):
            calls.append(requirements)
            batch = source.get_observations_bulk(requirements, context=context)
            # Simulate a vendor returning a future observation despite the supplied cutoff.
            future = replace(ROW, available_at=T+timedelta(hours=1))
            return replace(batch, results=tuple(replace(r, observation=future) for r in batch.results))

    adapter = ProviderAdapter(Provider())
    context = ObservationContext(as_of=T)
    second = replace(REQ, requirement_id="another")
    with pytest.raises(AdapterError):
        adapter.get_observations_bulk([REQ, replace(second, metadata={"allowed_provider_ids": ["other"]})],
                                      context=context)
    batch = adapter.get_observations_bulk([REQ, second], context=context)
    assert len(calls) == 1 and len(batch.results) == 2
    assert all(r.observation is None for r in batch.results)


def test_columnar_input():
    np = pytest.importorskip("numpy")
    values = np.array([-10.0, 20.0, 50.0])
    path = NumericPath(values, weights=[1, 0, 3], unit="EUR/MWh")
    values[0] = 999
    assert path.mean() == pytest.approx(35) and path.extrema() == (-10, 50)
    with pytest.raises(ValueError):
        path.values.setflags(write=True)
    for weights in ([1], [0, 0], [-1, 2]):
        with pytest.raises(InvalidObservationValueError):
            NumericPath([1, 2], weights=weights, unit="kg")
    with pytest.raises(MissingObservationError):
        NumericPath([np.nan], unit="kg")
    assert NumericPath([-1e308, 1e308], weights=[1e308, 1e308], unit="kg").mean() == 0


def test_arrow_columns():
    pa = pytest.importorskip("pyarrow")
    pytest.importorskip("numpy")
    table = pa.table({"value": pa.chunked_array([[3, 4], [5]]), "hours": [1, 2, 1]})
    path = NumericPath.from_arrow(table, weight_column="hours", unit="MW")
    assert path.mean() == pytest.approx(4)
    with pytest.raises(MissingObservationError):
        NumericPath.from_arrow(pa.table({"value": [1, None]}), unit="MW")


def test_lazy_public_package():
    subprocess.run([sys.executable, "-B", "-c", """
import sys
import commodex.instruments.observables
assert not {"commodex.core.units.registry", "numpy", "pandas", "pyarrow"}.intersection(sys.modules)
"""], check=True)
