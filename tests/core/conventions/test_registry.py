from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime, timedelta
from threading import Barrier

import pytest

from commodex.core.conventions import (
    ConventionContext,
    ConventionFamily,
    ConventionOverride,
    ConventionReference,
    ConventionRegistry,
    ConventionSpec,
    EffectivePeriod,
    OverridePolicy,
)


DAY = ConventionSpec("desk:ACT/360", "day_count", "1", {"basis": 360})
GAS = ConventionSpec("exchange:gas", "settlement", "1")


class Provider:
    provider_id = "provider"

    def list_conventions(self, *, family=None):
        return tuple(s for s in (DAY, GAS) if family is None or s.family == family)

    def get_convention(self, convention_id, *, context=None):
        return {s.convention_id: s for s in self.list_conventions()}[convention_id]


def test_alias_conflicts_are_atomic_and_aliases_follow_versions():
    registry = ConventionRegistry()
    registry.register(DAY, aliases=["A"])
    registry.register_alias("B", "A")
    assert registry.resolve_alias("B") == DAY.convention_id
    assert registry.get("B") is DAY
    assert not registry.contains("ACT/360")
    with pytest.raises(ValueError):
        registry.register(GAS, aliases=["new", "B"])
    assert not registry.contains("new")
    assert not registry.contains(GAS.reference)
    with pytest.raises(ValueError):
        registry.register_alias(DAY.convention_id, "A")
    with pytest.raises(ValueError):
        registry.register(replace(DAY, convention_id="B"))
    with pytest.raises(KeyError):
        registry.register_alias("unknown", "missing")
    revision = replace(DAY, version="2")
    registry.register(revision)
    assert registry.list_versions("A") == ("1", "2")
    with pytest.raises(ValueError, match="Ambiguous"):
        registry.get("B")
    registry.unregister(DAY.reference)
    assert registry.get("A") is revision
    assert not registry.contains("B", "1")
    registry.unregister("B")
    assert not registry.contains("A")
    with pytest.raises(KeyError):
        registry.resolve_alias("B")


def test_deterministic_lists_and_namespace_isolation():
    registry = ConventionRegistry()
    other = replace(DAY, convention_id="other:ACT/360")
    revision = replace(DAY, version="2")
    for spec in (other, revision, GAS, DAY):
        registry.register(spec)
    assert registry.list_families() == (ConventionFamily.DAY_COUNT, ConventionFamily.SETTLEMENT)
    assert registry.list_conventions() == (DAY, revision, GAS, other)
    assert registry.list_conventions(namespace="desk") == (DAY, revision)
    assert registry.list_conventions(family="settlement") == (GAS,)
    assert registry.get("other:ACT/360") is other
    assert registry.get(DAY.convention_id, "2") is revision


def test_effective_lookup_is_independent_of_required_market_context():
    boundary = date(2026, 1, 1)
    published = datetime(2025, 12, 1, tzinfo=UTC)
    old = replace(GAS, effective_period=EffectivePeriod(end=boundary))
    new = replace(GAS, version="2", effective_period=EffectivePeriod(start=boundary),
                  published_at=published, required_context={"market_id"})
    registry = ConventionRegistry()
    registry.register(new, aliases=["gas"])
    registry.register(old)
    assert registry.get_effective_version("gas", boundary - timedelta(days=1)) is old
    assert registry.get_effective_version("gas", boundary, as_of=published) is new
    with pytest.raises(ValueError, match="No applicable"):
        registry.get_effective_version("gas", boundary, as_of=published - timedelta(seconds=1))
    with pytest.raises(ValueError, match="market_id"):
        registry.resolve("gas", ConventionContext(effective_date=boundary))
    registry.register(replace(new, version="3"))
    with pytest.raises(ValueError, match="Ambiguous"):
        registry.get_effective_version("gas", boundary)


def test_snapshot_and_provider_ownership():
    registry = ConventionRegistry()
    registry.register_provider(Provider())
    registry.register_alias("gas", GAS.convention_id)
    snapshot = registry.snapshot()
    with pytest.raises(ValueError, match="Duplicate provider"):
        registry.register_provider(Provider())
    with pytest.raises(TypeError):
        snapshot.definitions[DAY.convention_id]["1"] = None
    with pytest.raises(TypeError):
        snapshot.aliases["gas"] = "other"
    with pytest.raises(FrozenInstanceError):
        snapshot.override_policy = OverridePolicy.DENY
    registry.unregister(DAY.reference)
    registry.register(DAY)
    registry.unregister_provider("provider")
    assert registry.list_providers() == ()
    assert registry.list_conventions() == (DAY,)
    assert not registry.contains("gas")
    assert snapshot.resolve("gas").spec is GAS
    assert snapshot.list_providers() == ("provider",)
    with pytest.raises(KeyError):
        registry.unregister_provider("provider")


@pytest.mark.parametrize("policy", list(OverridePolicy))
def test_override_policy(policy):
    registry = ConventionRegistry(override_policy=policy)
    registry.register(DAY, aliases=["A"])
    change = ConventionOverride(ConventionReference("A"), {"basis": 365}, "Terms")
    for reader in (registry, registry.snapshot()):
        if policy != OverridePolicy.ALLOW:
            with pytest.raises(PermissionError):
                reader.resolve("A", override=change)
        if policy == OverridePolicy.DENY:
            with pytest.raises(PermissionError):
                reader.resolve("A", override=change, confirm_override=True)
        else:
            result = reader.resolve("A", override=change, confirm_override=True)
            assert result.parameters["basis"] == 365
        assert reader.resolve("A").parameters["basis"] == 360


def test_concurrent_registration_and_resolution():
    registry = ConventionRegistry()
    start = Barrier(8, timeout=10)

    def worker(i):
        start.wait()
        spec = replace(DAY, version=str(i))
        registry.register(spec)
        assert registry.resolve(spec.reference).spec is spec
        try:
            registry.register(GAS)
        except ValueError as exc:
            assert "Duplicate" in str(exc)
            return False
        return True

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(worker, range(8))) == 1
    assert registry.list_versions(DAY.convention_id) == tuple(map(str, range(8)))
