import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from importlib.resources import files

import pytest

from commodex.instruments.base.types import ObservationRequirement as BaseRequirement
from commodex.instruments.observables import (
    InMemoryObservationProvider, Observation, ObservationContext, ObservationKey,
    ObservationProvider, ObservationRegistry, ObservationResolver, ObservationSnapshot,
    ObservationValue, ObservableReference,
)
from commodex.instruments.observables.exceptions import (
    ObservableDefinitionError, ObservationSnapshotError, ObservationValidationError,
)
from commodex.instruments.observables.fingerprinting import fingerprint_snapshot
from commodex.instruments.observables.profiles import (
    Coverage, build_registry, compose_requirements, get_profile, list_profiles,
)
from commodex.instruments.observables.reference_data import (
    load_observation, load_requirement, register_definitions, validate_document,
)

DATA = files("commodex.instruments.observables.reference_data")
NOW = datetime(2027, 1, 5, tzinfo=UTC)


def read(name):
    return json.loads(DATA.joinpath(name).read_text(encoding="utf-8"))


def test_catalogue_and_composition():
    assert len(list_profiles()) == 34
    assert len(list_profiles("energy")) == 10
    assert all(len(p.coverage) == 6 for p in list_profiles())
    power = get_profile("power")
    assert power.coverage["stock"] == Coverage.CONTRACT_DEPENDENT
    assert get_profile("carbon").coverage["flow"] == Coverage.NOT_APPLICABLE
    with pytest.raises(ValueError):
        build_registry((power, power))
    key = ObservationKey(observation_date=date(2027, 1, 1))
    with pytest.raises(ObservableDefinitionError):
        get_profile("carbon").require("flow", "FLOW", observation_key=key)
    a = power.require("flow", "GEN", observation_key=key)
    b = power.require("price", "PRICE", observation_key=key)
    assert compose_requirements((a,), (a, b)) == (a, b)
    with pytest.raises(ObservableDefinitionError):
        compose_requirements((a,), (replace(a, required=False),))


def test_base_and_provider_only_registry():
    key = ObservationKey(observation_date=NOW.date())
    row = Observation(observation_id="r1", observable_reference=ObservableReference(
        observable_id="TEMP", observation_type="weather"), observation_key=key,
        available_at=NOW, value=ObservationValue(value_type="decimal", value=Decimal("-3")), status="final")
    registry = ObservationRegistry()
    provider = InMemoryObservationProvider(observations=[row])
    assert isinstance(provider, ObservationProvider)
    registry.register_provider(provider)
    resolver = ObservationResolver(registry)
    base = BaseRequirement(requirement_id="temperature", reference_id="TEMP", observation_type="weather")
    with pytest.raises(ValueError, match="keys"):
        resolver.resolve_many([base])
    context = ObservationContext(knowledge_time=NOW, revision_policy="latest_available")
    assert context.as_of == NOW
    results = resolver.resolve_many([base], context=context, keys_by_requirement={"temperature": key})
    assert results[0].observation == row
    snapshot = ObservationSnapshot.from_resolutions(results * 2, knowledge_time=NOW)
    assert snapshot.observations == (row,)
    assert snapshot.fingerprint == fingerprint_snapshot(snapshot)
    with pytest.raises(ObservationSnapshotError):
        ObservationSnapshot.from_resolutions(results, knowledge_time=NOW-timedelta(seconds=1))
    with pytest.raises(ValueError, match="Conflicting"):
        ObservationContext(knowledge_time=NOW, as_of=NOW-timedelta(seconds=1))


def test_schema_catalogue():
    jsonschema = pytest.importorskip("jsonschema")
    schemas = list(DATA.joinpath("schemas").iterdir())
    assert len(schemas) == 22
    for f in schemas:
        jsonschema.Draft202012Validator.check_schema(json.loads(f.read_text()))
    for entry in read("manifests/synthetic.json")["files"]:
        validate_document(read(entry["path"]), entry["schema"])


def test_synthetic_path():
    pytest.importorskip("jsonschema")
    oil = load_observation(read("synthetic/oil_settlement.json"), schema="price")
    power = load_observation(read("synthetic/power_generation.json"), schema="flow")
    assert oil.value.value.as_tuple() == Decimal("75.20").as_tuple()
    assert oil.provenance.verification_status == "synthetic"
    assert power.value.basis == "interval_energy"
    assert power.value.value.magnitude == Decimal(25)
    assert power.observation_key.window.end - power.observation_key.window.start == timedelta(minutes=30)
    req = load_requirement(read("examples/settlement_requirement.json"))
    registry = ObservationRegistry()
    register_definitions(registry, [read("templates/observable.json")])
    registry.register_provider(InMemoryObservationProvider([oil], provider_id=oil.provenance.provider_id))
    resolver = ObservationResolver(registry)
    context = ObservationContext(knowledge_time=oil.available_at, include_preliminary=True)
    assert not resolver.resolve(req, context=context).is_resolved
    result = resolver.resolve(req, context=context, policy="scenario")
    assert result.observation == oil
    early = replace(context, as_of=oil.published_at)
    assert not resolver.resolve(req, context=early, policy="scenario").is_resolved
    snapshot = ObservationSnapshot.from_resolutions([result], knowledge_time=oil.available_at)
    assert ObservationResolver(snapshot=snapshot).resolve(req, context=context, policy="scenario").is_resolved


def test_schema_rejections_and_atomicity():
    pytest.importorskip("jsonschema")
    row = read("synthetic/oil_settlement.json")
    for invalid in (dict(row, value=None), dict(row, value=dict(row["value"], amount=75.2)),
                    dict(row, extensions={"bad": "value"}), dict(row, arbitrary=True),
                    dict(row, observation_key={"interval_start": "2027-01-01T00:00:00Z"}),
                    {k: v for k, v in row.items() if k != "value"}):
        with pytest.raises(ObservationValidationError):
            validate_document(invalid)
    missing = dict(row, value=None, availability="missing")
    assert load_observation(missing).value is None
    validate_document(dict(row, extensions={"client:field": "v"}))
    registry = ObservationRegistry()
    doc = read("templates/observable.json")
    with pytest.raises(ObservationValidationError):
        register_definitions(registry, [doc, dict(doc, schema_version="9")])
    assert not registry.list_observables()
