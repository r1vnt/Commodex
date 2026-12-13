import json
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from commodex.core.conventions import ConventionReference, ConventionSource
from commodex.instruments import specifications as sp
from commodex.instruments.specifications.base import ProductSpecification


def product(**changes):
    fields = dict(
        specification_id="test", product_id="weather-swap", version="1", name="Weather swap",
        commodity_id="weather", commodity_sector=sp.CommoditySector.WEATHER,
        instrument_type=sp.InstrumentType.SWAP, market_type=sp.MarketType.OTC,
        quotation={"unit": "USD"}, quantity={"amount": Decimal("1.25")},
        settlement={"settlement_type": sp.SettlementType.CASH},
        lifecycle={"observation_period": [date(2027, 1, 1), date(2027, 2, 1)]},
        underlying={"observation_index": "example"},
    )
    return ProductSpecification(**{**fields, **changes})


def test_contextual_requirements():
    spec = product()
    spec.validate()
    assert spec.is_tradeable()
    assert "quality" not in spec.get_required_fields()
    assert "delivery" not in spec.get_required_fields()
    for name in ("quotation", "quantity", "settlement", "lifecycle", "name", "market_type"):
        with pytest.raises(ValueError, match=name):
            replace(spec, **{name: None})
    with pytest.raises(ValueError, match="observation_index"):
        product(underlying={"other": "X"})
    with pytest.raises(ValueError, match="observation_period"):
        product(lifecycle={"other": "X"})
    with pytest.raises(ValueError, match="delivery"):
        product(settlement={"type": "physical"})
    with pytest.raises(ValueError, match="underlying"):
        product(commodity_sector=None, instrument_type="option", underlying=None)


def test_status_validity_and_cutoff():
    start = date(2027, 1, 1)
    end = date(2028, 1, 1)
    spec = product(effective_period=sp.EffectivePeriod(start, end),
                   published_at=datetime(2026, 12, 1, tzinfo=UTC))
    context = sp.SpecificationContext(effective_date=start, as_of=spec.published_at)
    assert spec.is_effective(start)
    assert not spec.is_effective(end)
    assert spec.is_applicable(context)
    assert spec.is_tradeable(context)
    assert not spec.is_applicable(replace(context, market_type="exchange"))
    assert not spec.is_applicable(replace(context, as_of=datetime(2026, 11, 1, tzinfo=UTC)))
    suspended = replace(spec, status="suspended")
    assert suspended.is_applicable(context)
    assert not suspended.is_tradeable(context)


def test_registry_immutability_and_contract_changes():
    source = {"locations": [{"id": "X", "grades": {"A", "B"}}]}
    spec = product(delivery=source)
    registry = sp.SpecificationRegistry()
    registry.register(spec)
    before = spec.fingerprint()
    source["locations"][0]["grades"].clear()
    assert spec.delivery["locations"][0]["grades"] == frozenset({"A", "B"})
    with pytest.raises(TypeError):
        spec.delivery["locations"][0]["id"] = "Y"
    with pytest.raises(FrozenInstanceError):
        spec.version = "other"
    override = sp.SpecificationOverride(spec.reference, "deal", {"quantity": {"amount": 5}}, "agreed")
    ctx = sp.SpecificationContext(contract_id="deal")
    resolved = registry.resolve(spec.reference, context=ctx, override=override)
    assert resolved.effective_specification.quantity["amount"] == 5
    assert resolved.specification is spec
    assert registry.resolve(spec.reference).specification.fingerprint() == before
    with pytest.raises(ValueError, match="quantity"):
        spec.with_override(replace(override, changes={"quantity": {}}))


def test_round_trip_dependencies_and_equivalence():
    ref = sp.SpecificationReference("component", "a")
    conv = ConventionReference("ACT/360", "1")
    spec = product(
        references=[ref], trading=ref, pricing=conv, conventions={"interest": conv},
        published_at=datetime(2026, 1, 1, tzinfo=UTC),
        metadata=sp.SpecificationMetadata("Example", [ConventionSource("test")]),
        parameters={"nested": {"__spec__": 1, "__type__": 2}, "set": {1, 2}},
    )
    assert spec.get_dependencies() == (ref,)
    assert spec.get_convention_references() == (conv,)
    payload = spec.to_dict()
    copy = ProductSpecification.from_dict(json.loads(json.dumps(payload)))
    assert copy == spec
    assert copy.settlement["settlement_type"] is sp.SettlementType.CASH
    assert copy.fingerprint() == spec.fingerprint()
    payload["underlying"].clear()
    assert spec.underlying["observation_index"] == "example"
    revision = spec.with_version("2", name="Updated name")
    assert revision.equivalent_to(spec)
    assert revision.fingerprint() != spec.fingerprint()
    assert not spec.equivalent_to(replace(spec, quantity={"amount": 2}))
    with pytest.raises(ValueError, match="itself"):
        replace(spec, references=[spec.reference])


def test_nested_references_and_cycle_rejection():
    index = sp.SpecificationReference("temperature-index")
    convention = ConventionReference("pricing:test")
    spec = product(underlying={"observation_index": index},
                   pricing={"rules": [{"convention": convention}]})
    restored = ProductSpecification.from_dict(json.loads(json.dumps(spec.to_dict())))
    assert restored.get_dependencies() == (index,)
    assert restored.get_convention_references() == (convention,)
    recursive = []
    recursive.append(recursive)
    with pytest.raises(ValueError, match="Recursive"):
        product(pricing={"rules": recursive})
