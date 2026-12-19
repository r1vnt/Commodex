from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, replace
from datetime import date
from decimal import Decimal

import pytest

from commodex.core.conventions.types import EffectivePeriod
from commodex.instruments.observables import registry as api
from commodex.instruments.observables.derived.evaluator import evaluate_derived_observable
from commodex.instruments.observables.derived.types import DerivedInputValue, DerivedObservableDefinition
from commodex.instruments.observables.protocols import ProviderCapability
from commodex.instruments.observables.references import resolve_observable_reference
from commodex.instruments.observables.transformations.sign import SignTransformation
from commodex.instruments.observables.types import (
    ObservableDefinition, ObservableReference, ObservationContext, ObservationDependency,
)


def price(key, version=None, *, start=None, end=None, deps=()):
    return ObservableDefinition(
        observable_id=key, observable_type="price", name=key, value_type="decimal", version=version,
        effective_period=EffectivePeriod(start, end) if start or end else None,
        dependencies=tuple(ObservationDependency(
            role="input", observable_reference=ObservableReference(observable_id=target, version=pin),
        ) for target, pin in deps),
    )


def test_namespaces_and_external_aliases():
    a, b = price("ICE.OIL"), price("OTC.OIL")
    reg = api.ObservableRegistry([b, a])
    assert api.list_observables(reg) == (a, b)
    reg.register_alias("benchmark", a.observable_id)
    assert reg.get_observable("BENCHMARK") is a
    for vendor, item in [("v1", a), ("v2", b)]:
        reg.register_alias("same symbol", item.observable_id, provider_namespace=vendor)
        assert reg.get_observable("same symbol", provider_namespace=vendor.upper()) is item
        assert reg.get_observable("same symbol", context=ObservationContext(provider_id=vendor)) is item
        assert reg.get_observable(ObservableReference(observable_id="same symbol", provider_id=vendor)) is item
    with pytest.raises(KeyError):
        reg.get_observable("benchmark", provider_namespace="unknown")
    with pytest.raises(ValueError):
        reg.register_alias("benchmark", b.observable_id)
    with pytest.raises(ValueError):
        reg.register_observable(price("benchmark"))
    with pytest.raises(ValueError):
        reg.register_observable(price("ICE..OIL"))
    with pytest.raises(KeyError):
        reg.register_alias("alias", "absent")
    snap = reg.create_registry_snapshot()
    reg.unregister_observable("benchmark")
    assert not reg.contains_observable("benchmark")
    assert not reg.contains_observable("same symbol", provider_namespace="v1")
    assert reg.contains_observable("same symbol", provider_namespace="v2")
    reg.restore_registry_snapshot(snap)
    assert reg.create_registry_snapshot() == snap


def test_pins_and_half_open_periods():
    change = date(2027, 3, 1)
    old, new = price("A", "9", end=change), price("A", "10", start=change)
    reg = api.ObservableRegistry([new, old])
    assert reg.get_observable("A") is new
    assert reg.resolve_definition_version("A", effective_date=change) is new
    assert reg.get_observable("A", effective_date=date(2027, 2, 28)) is old
    assert not reg.contains_observable("A", version="9", effective_date=change)
    assert not resolve_observable_reference("A", definitions=[old],
                                            context=ObservationContext(effective_date=change)).definition
    ctx = ObservationContext(pinned_versions={"A": "9"})
    assert reg.get_observable("a", context=ctx) is old
    with pytest.raises(ValueError, match="Conflicting"):
        reg.get_observable(new.reference(), context=ctx)
    with pytest.raises(ValueError, match="Overlapping"):
        reg.register_observable(price("A", "11", start=change))


def test_dependency_coverage_across_methodology_changes():
    change = date(2027, 3, 1)
    old = price("A", "1", end=change)
    new = price("A", "2", start=change)
    consumer = price("B", start=date(2027, 1, 1), end=date(2027, 5, 1), deps=(("A", None),))
    reg = api.ObservableRegistry([consumer, old, new])
    with pytest.raises(ValueError, match="Missing dependency"):
        reg.unregister_observable("A", version="2")
    assert reg.get_observable("A", effective_date=change) == new
    with pytest.raises(ValueError, match="Missing dependency"):
        api.ObservableRegistry([consumer, old, price("A", "2", start=date(2027, 3, 2))])


def test_batch_order_dependencies_and_rollback():
    a, b = price("A", "1"), price("B", deps=(("A", "1"),))
    reg = api.ObservableRegistry()
    reg.register_observables([b, a])
    before = reg.create_registry_snapshot()
    for batch in ([price("C"), a], [price("C"), price("D", deps=(("A", "2"),))],
                  [price("C", deps=(("D", None),)), price("D", deps=(("C", None),))]):
        with pytest.raises(ValueError):
            reg.register_observables(batch)
        assert reg.create_registry_snapshot() == before
    with pytest.raises(ValueError):
        reg.unregister_observable("A")
    with pytest.raises(ValueError):
        reg.restore_registry_snapshot(replace(before, definitions=(b,)))
    assert reg.create_registry_snapshot() == before
    reg.register_observable(price("A", "2"))
    with pytest.raises(ValueError, match="explicit version"):
        reg.get_observable("A")
    reg.unregister_observable("A", version="2")
    assert reg.get_observable("A") is a


class Feed:
    def __init__(self, pid):
        self.provider_id = pid

    def get_observation(self, requirement, *, context):
        raise AssertionError("Registration and selection must stay offline")


def test_providers_and_explicit_fallback():
    reg = api.ObservableRegistry()
    a, b, c = Feed("a"), Feed("b"), Feed("c")
    for provider in (b, a, c):
        reg.register_provider(provider, priority=int(provider is c))
    assert reg.select_provider("observation") is c
    assert reg.get_provider_capabilities("a") == {ProviderCapability.OBSERVATION}
    assert reg.select_provider("observation", provider_id="b") is b
    snap = reg.create_registry_snapshot()
    reg.unregister_provider("c")
    assert reg.select_provider("observation") is a
    with pytest.raises(KeyError):
        reg.select_provider("observation", provider_id="c")
    assert reg.select_provider("observation", provider_id="c", fallback_ids=["b", "a"]) is b
    with pytest.raises(TypeError):
        reg.select_provider("observation", provider_id="c", fallback_ids={"a", "b"})
    with pytest.raises(KeyError):
        reg.select_provider("weather")
    with pytest.raises(TypeError):
        reg.register_provider(object(), provider_id="invalid")
    with pytest.raises(ValueError):
        reg.register_provider(a)
    reg.restore_registry_snapshot(snap)
    assert reg.select_provider("observation") is c


def test_derivation_transformation_and_restore():
    reg = api.ObservableRegistry([price("x")])
    weights = [2]
    derived = DerivedObservableDefinition(derived_id="y", input_dependencies=("x",),
                                         kind="custom", output_unit="USD", parameters={"weights": weights})
    reg.register_derived_observable(derived, implementation=lambda values, params: values["x"].value * 2)
    transform = SignTransformation()
    reg.register_transformation(transform)
    snapshot = reg.create_registry_snapshot()
    weights.append(3)
    assert snapshot.derivations[0][0].parameters["weights"] == (2,)
    with pytest.raises(TypeError):
        reg.restore_registry_snapshot(replace(snapshot, derivations=((derived, "invalid"),)))
    assert reg.create_registry_snapshot() == snapshot
    with pytest.raises(FrozenInstanceError):
        snapshot.definitions = ()
    reg.unregister_observable("y")
    assert not reg.derived_registry().list_ids()
    reg.restore_registry_snapshot(snapshot)
    assert reg.get_transformation(transform.name) is transform
    assert reg.get_observable("y").observable_type == "derived"
    result = evaluate_derived_observable("y", registry=reg.derived_registry(), supplied_inputs={
        "x": DerivedInputValue(observable_id="x", unit="USD", value=Decimal(5)),
    })
    assert result.value == 10
    with pytest.raises(ValueError):
        reg.unregister_observable("x")
    with pytest.raises(ValueError):
        reg.register_derived_observable(replace(derived, derived_id="z", kind="expression",
                                                expression="unregistered + x"))
    assert not reg.contains_observable("z")


def test_concurrent_duplicate_batches_publish_exactly_once():
    reg = api.ObservableRegistry()

    def register(i):
        try:
            reg.register_observables([price(f"extra.{i}"), price("shared")])
        except ValueError:
            return 0
        return 1

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(register, range(32))) == 1
    assert len(reg.list_observables()) == 2
