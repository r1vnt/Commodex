from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from commodex.core.conventions import (
    ConventionContext,
    ConventionFamily,
    ConventionId,
    ConventionMetadata,
    ConventionOverride,
    ConventionReference,
    ConventionRegistry,
    ConventionSource,
    ConventionSpec,
    ConventionVersion,
    EffectivePeriod,
    MarketConventionProfile,
)


def test_minimal_definition_and_registry():
    spec = ConventionSpec(" ACT/360 ", "day_count", "1", {"basis": 360})
    assert isinstance(spec.convention_id, ConventionId)
    assert isinstance(spec.version, ConventionVersion)
    assert spec.family is ConventionFamily.DAY_COUNT
    registry = ConventionRegistry()
    registry.register(spec)
    assert registry.resolve("ACT/360").spec is spec
    with pytest.raises(ValueError, match="Duplicate"):
        registry.register(spec)
    with pytest.raises(ValueError, match="family"):
        registry.register(replace(spec, family="pricing", version="2"))
    with pytest.raises(KeyError):
        registry.resolve(ConventionReference("ACT/360", "2"))


def test_physical_context_and_profile():
    source = ConventionSource("Exchange", source_id="rules")
    spec = ConventionSpec(
        "GAS", "settlement", "1",
        required_context={"location_id", "calendar_id", "delivery_terms", "contract_spec"},
        metadata=ConventionMetadata("Physical gas", (source,)),
    )
    registry = ConventionRegistry()
    registry.register(spec)
    roles = {"settlement": spec.reference}
    profile = MarketConventionProfile("GB", roles)
    roles.clear()
    with pytest.raises(ValueError, match="location_id"):
        registry.resolve("GAS", ConventionContext(commodity_id="gas"))
    contract = {"lots": [10]}
    context = ConventionContext(
        commodity_id="gas", product_id="gas-month", instrument_type="forward",
        exchange_id="example", market_id=profile.market_id, location_id="hub",
        jurisdiction="GB", currency="GBP", calendar_id="GB", delivery_terms="physical",
        contract_spec=contract,
    )
    contract["lots"].append(20)
    result = registry.resolve(profile.conventions["settlement"], context)
    assert result.context.contract_spec["lots"] == (10,)
    assert result.spec.metadata.sources == (source,)


def test_override_and_deep_immutability():
    params = {"lags": {"days": [2]}}
    spec = ConventionSpec("gas", "payment", "1", params)
    params["lags"]["days"].clear()
    registry = ConventionRegistry()
    registry.register(spec)
    override = ConventionOverride(spec.reference, {"lags": {"days": [3]}}, "Agreed terms")
    assert registry.resolve("gas", override=override).parameters["lags"]["days"] == (3,)
    assert registry.resolve("gas").parameters["lags"]["days"] == (2,)
    with pytest.raises(TypeError):
        spec.parameters["lags"]["days"] = ()
    with pytest.raises(FrozenInstanceError):
        spec.version = "other"
    with pytest.raises(ValueError, match="different"):
        registry.resolve("gas", override=replace(override, target=ConventionReference("gas", "2")))
    with pytest.raises(ValueError, match="Unknown"):
        registry.resolve("gas", override=replace(override, changes={"typo": 2}))


def test_effective_date_and_knowledge_time():
    boundary = date(2026, 1, 1)
    published = datetime(2025, 12, 1, tzinfo=UTC)
    old = ConventionSpec("X", "pricing", "old", effective_period=EffectivePeriod(end=boundary))
    new = replace(old, version="new", published_at=published,
                  effective_period=EffectivePeriod(start=boundary))
    registry = ConventionRegistry()
    registry.register(new)
    registry.register(old)
    with pytest.raises(ValueError, match="effective_date"):
        registry.resolve("X")
    context = ConventionContext(
        effective_date=boundary, as_of=published.astimezone(timezone(timedelta(hours=2)))
    )
    assert context.as_of.tzinfo is UTC
    assert registry.resolve("X", context).spec is new
    assert registry.resolve("X", replace(context, effective_date=date(2025, 12, 31))).spec is old
    with pytest.raises(ValueError, match="unpublished"):
        registry.resolve(new.reference, replace(context, as_of=published - timedelta(seconds=1)))
    registry.register(replace(new, version="alternative"))
    with pytest.raises(ValueError, match="Ambiguous"):
        registry.resolve("X", context)
    assert registry.resolve(new.reference, context).spec is new


def test_reject_invalid_inputs():
    with pytest.raises(ValueError):
        ConventionId("  ")
    with pytest.raises(TypeError):
        ConventionVersion(1)
    with pytest.raises(ValueError):
        ConventionContext(as_of=datetime(2026, 1, 1))
    with pytest.raises(TypeError):
        ConventionContext(effective_date=datetime(2026, 1, 1))
    with pytest.raises(ValueError):
        EffectivePeriod(date(2026, 1, 1), date(2026, 1, 1))
    with pytest.raises(ValueError, match="Unknown context"):
        ConventionSpec("X", "pricing", "1", required_context={"typo"})
    with pytest.raises(TypeError):
        ConventionSpec("X", "pricing", "1", {"callback": lambda: None})
