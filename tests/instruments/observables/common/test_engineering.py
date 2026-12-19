from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from zoneinfo import ZoneInfo

import pytest

from commodex.core.conventions.types import EffectivePeriod
from commodex.core.units.types import PhysicalQuantity
from commodex.instruments.observables import (
    dependencies as deps, fingerprinting as fp, normalisation as norm,
    serialisation as codec, validation, versioning,
)
from commodex.instruments.observables.exceptions import (
    CircularObservableDependencyError, ObservableSerialisationError,
    ObservationNotYetAvailableError, InvalidObservationUnitError,
)
from commodex.instruments.observables.derived.types import (
    DerivationProvenance, DerivedInputValue, DerivedObservation,
)
from commodex.instruments.observables.requirements import ObservationRequirement
from commodex.instruments.observables.types import (
    ObservableDefinition, ObservableReference, Observation, ObservationContext,
    ObservationDependency, ObservationKey, ObservationSeries, ObservationSnapshot, ObservationValue,
)
from commodex.instruments.specifications.quotation.price_scale import US_CENTS

T = datetime(2027, 10, 31, 1, 15, tzinfo=ZoneInfo("Europe/London"), fold=1)
DAY = timedelta(days=1)
REF = ObservableReference(observable_id="OIL", observation_type="price")
KEY = ObservationKey(instant=T)
REC = Observation(observation_id="one", observable_reference=REF, observation_key=KEY,
                  value=ObservationValue(value_type="decimal", value=Decimal("-1.234500")),
                  available_at=T, status="final")
SERIES = ObservationSeries(observable_reference=REF, observations=(REC,))
DEF = ObservableDefinition(observable_id="OIL", observable_type="price", name="Oil", value_type="decimal")


def test_interchange():
    for item in (REC, SERIES, DEF, ObservationSnapshot(snapshot_id="s", as_of=T, observations=(REC,))):
        assert codec.from_dict(codec.to_dict(item)) == item
        assert codec.to_bytes(codec.from_bytes(codec.to_bytes(item))) == codec.to_bytes(item)
    row = codec.from_json(codec.to_json(REC))
    assert row.value.value.as_tuple() == REC.value.value.as_tuple()
    assert row.observation_key.source_timezones["instant"] == "Europe/London"
    assert row.source_timezones["available_at"] == "Europe/London"
    assert row.available_at.astimezone(ZoneInfo("Europe/London")).fold == 1
    with pytest.raises(ObservableSerialisationError):
        codec.from_dict({"schema_version": "999"})
    with pytest.raises(ObservableSerialisationError) as error:
        codec.from_json('{"x":1,"x":2}')
    assert error.value.__cause__ is not None
    legacy = dict(observation_id="one", observable_id="OIL", observation_date="2027-01-01",
                  value="75.20", status="final")
    current = codec.migrate_payload(dict(schema_version="0", kind="observation", data=legacy))
    assert codec.from_dict(current).value.value == Decimal("75.20")


def test_optional_interchange():
    pytest.importorskip("pandas")
    pytest.importorskip("pyarrow")
    items = (SERIES, REC)
    assert codec.from_dataframe(codec.to_dataframe(items)) == items
    stream = BytesIO()
    codec.to_parquet(items, stream)
    stream.seek(0)
    assert codec.from_parquet(stream) == items


def test_normalisation():
    result = norm.normalise_with_provenance(REC, price_scale=US_CENTS)
    assert result.source is REC and result.observation.value.value == Decimal("-0.012345")
    assert result.observation.value.currency == "USD"
    kg = replace(REC, value=ObservationValue(value_type="quantity",
                                            value=PhysicalQuantity(Decimal("1250"), "kg")))
    assert norm.normalise_observation(kg, target_unit="tonne").value.value.magnitude == Decimal("1.25")
    assert norm.normalise_window(T.date(), T.date(), boundary="closed").end == T.date() + DAY
    assert norm.normalise_timestamp(T).tzinfo == UTC
    with pytest.raises(InvalidObservationUnitError) as error:
        norm.normalise_unit("unknown_xyz_unit")
    assert error.value.__cause__ and error.value.to_dict()["code"]


def test_contract_and_cutoff():
    req = ObservationRequirement(requirement_id="r", observable_reference=REF, observation_key=KEY)
    assert validation.validate_series(SERIES, requirement=req, definition=DEF, raise_on_error=True).is_valid
    assert not validation.validate_observation(REC, definition=replace(DEF, unit="kg")).is_valid
    assert not validation.validate_observation(REC, requirement=replace(req, required_status="preliminary")).is_valid
    with pytest.raises(ObservationNotYetAvailableError):
        validation.validate_observation(REC, context=ObservationContext(as_of=T-DAY), raise_on_error=True)


def test_revisions_and_fingerprints():
    revised = versioning.revise_observation(REC, observation_id="two", revision_id="r2",
                                            recorded_at=T+DAY, available_at=T+DAY)
    chain = versioning.append_revision((REC,), revised)
    assert versioning.resolve_observation_revision(chain, as_of=T) == REC
    assert versioning.resolve_observation_revision(chain, as_of=T+DAY) == revised
    assert fp.fingerprint_revision(revised) != fp.fingerprint_revision(REC)
    assert fp.fingerprint_observation_value(revised) == fp.fingerprint_observation_value(REC)
    assert fp.fingerprint_series(SERIES) == fp.fingerprint_series(codec.from_bytes(codec.to_bytes(SERIES)))
    snapshot = ObservationSnapshot(snapshot_id="s", as_of=T+DAY, observations=chain)
    assert fp.fingerprint_snapshot(snapshot) == fp.fingerprint_snapshot(replace(snapshot, observations=chain[::-1]))


def test_graph():
    def link(name, role="input", version=None):
        return ObservationDependency(observable_reference=replace(REF, observation_id=name, version=version),
                                     role=role)
    root = replace(DEF, observable_id="INDEX", dependencies=(link("OIL"), link("FX", "conversion_factor")),
                   methodology_reference="RULE")
    oil = replace(DEF, dependencies=(link("SOURCE", version="1"),))
    source = replace(DEF, observable_id="SOURCE", version="1")
    graph = deps.build_dependency_graph([oil, root, source])
    assert {d.identifier for d in deps.get_missing_dependencies("INDEX", graph)} == {"RULE", "FX"}
    resources = {("methodology", "RULE"): "v2", ("conversion_factor", "FX"): Decimal("1.2")}
    hashes = deps.get_dependency_fingerprints("INDEX", graph, resources=resources)
    assert len(hashes) == 4
    assert hashes == deps.get_dependency_fingerprints("INDEX", [root, source, oil], resources=resources)
    cyclic = [root, replace(oil, dependencies=(link("INDEX"),))]
    assert deps.detect_dependency_cycles(cyclic)
    with pytest.raises(CircularObservableDependencyError):
        deps.resolve_dependencies("INDEX", cyclic)


def test_effective_definition():
    day = date(2027, 1, 1)
    first = replace(DEF, version="1", effective_period=EffectivePeriod(end=day))
    second = replace(DEF, version="2", effective_period=EffectivePeriod(start=day))
    assert versioning.resolve_definition_version([second, first], "OIL", effective_date=day) == second


def test_derived_identity_and_conversion():
    item = DerivedInputValue(observable_id="OIL", value=Decimal("12"), unit="kg")
    provenance = DerivationProvenance(derived_id="D", kind="custom", inputs_used={"OIL": item})
    derived = DerivedObservation(observation_id="D1", derived_id="D", value=Decimal("3"),
                                 unit="kg", provenance=provenance)
    assert fp.fingerprint(derived) == fp.fingerprint(codec.from_bytes(codec.to_bytes(derived)))
    changed = replace(derived, provenance=replace(provenance, expression_or_formula="OIL/4"))
    assert fp.fingerprint(derived) != fp.fingerprint(changed)
    record = replace(REC, value=replace(REC.value, unit="kg"))
    assert norm.normalise_observation(record).value.value.as_tuple() == REC.value.value.as_tuple()
    conflict = replace(record, observable_reference=replace(REF, unit="MW"))
    assert not validation.validate_observation(conflict).is_valid
