from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from commodex.core.conventions import ConventionReference, ConventionSource, EffectivePeriod
from commodex.instruments import specifications as sp


def product(**options):
    defaults = dict(
        specification_id="energy:oil", version="A", product_id="WTI-FUT",
        commodity_id="crude-oil", instrument_type="future", venue_id="example",
        parameters={"delivery": {"locations": ["A"]}},
    )
    return sp.ProductSpecification(**{**defaults, **options})


@pytest.mark.parametrize("kind", [
    sp.SpecificationId, sp.CommodityId, sp.ProductId, sp.InstrumentId, sp.ContractId,
    sp.GradeId, sp.LocationId, sp.VenueId, sp.SpecificationVersion,
])
def test_identifiers(kind):
    assert kind(" A:b ") == "A:b"
    with pytest.raises(ValueError):
        kind(" ")
    with pytest.raises(TypeError):
        kind(12)


def test_identity_domains_and_collections():
    family = sp.ProductFamily("oil", ["WTI-FUT"])
    instruments = ["WTI-2027-12", "WTI-2028-01"]
    series = sp.ContractSeries(family.product_ids[0], instruments)
    instruments.clear()
    assert series.instrument_ids == ("WTI-2027-12", "WTI-2028-01")
    ctx = sp.SpecificationContext(product_id=series.product_id,
                                  instrument_id=series.instrument_ids[0], contract_id="deal")
    assert isinstance(ctx.instrument_id, sp.InstrumentId)
    assert isinstance(ctx.contract_id, sp.ContractId)
    with pytest.raises(TypeError):
        replace(ctx, instrument_id=ctx.contract_id)
    with pytest.raises(TypeError):
        sp.ContractSeries(series.product_id, [series.product_id])
    with pytest.raises(ValueError):
        sp.ProductFamily("oil", ["X", " X "])


def test_nested_definition_is_detached():
    data = {"delivery": {"locations": ["A"]}}
    conventions = {"interest": ConventionReference("ACT/360")}
    metadata = sp.SpecificationMetadata("Example", [ConventionSource("desk")])
    spec = product(parameters=data, conventions=conventions, metadata=metadata)
    data["delivery"]["locations"].append("B")
    conventions.clear()
    assert spec.parameters["delivery"]["locations"] == ("A",)
    assert spec.conventions["interest"].convention_id == "ACT/360"
    assert spec.metadata.sources[0].provider == "desk"
    with pytest.raises(TypeError):
        spec.parameters["delivery"]["locations"] = ()
    with pytest.raises(FrozenInstanceError):
        spec.product_id = "other"


@pytest.mark.parametrize("key", ["position_size", "execution_price", "current_market_value"])
def test_rejects_trade_and_position_data(key):
    with pytest.raises(ValueError):
        product(parameters={"terms": [{key: 10}]})


def test_snapshot_and_independent_validity_and_knowledge_dates():
    assert sp.EffectivePeriod is EffectivePeriod
    registry = sp.SpecificationRegistry()
    boundary = date(2027, 1, 1)
    first = product(effective_period=EffectivePeriod(end=boundary))
    second = product(version="B", effective_period=EffectivePeriod(start=boundary),
                     published_at=datetime(2026, 12, 1, tzinfo=UTC))
    registry.register(first)
    original = registry.snapshot()
    registry.register(second)
    assert original.specifications == (first,)
    with pytest.raises(ValueError, match="Duplicate"):
        registry.register(second)
    ctx = sp.SpecificationContext(effective_date=boundary,
                                  as_of=datetime(2026, 12, 1, 1, tzinfo=timezone(timedelta(hours=1))))
    assert ctx.as_of == second.published_at
    assert registry.resolve("energy:oil", context=ctx).specification == second
    earlier = replace(ctx, effective_date=boundary - timedelta(days=1))
    assert original.resolve(first.reference, context=earlier).specification == first
    for invalid in (replace(ctx, as_of=ctx.as_of - timedelta(seconds=1)),
                    replace(ctx, product_id="other"), replace(ctx, venue_id="other"),
                    replace(ctx, effective_date=None)):
        with pytest.raises(LookupError):
            registry.resolve(second.reference, context=invalid)


def test_ambiguous_versions_and_contract_override():
    spec = product()
    snap = sp.SpecificationSnapshot([spec, product(version="B")])
    with pytest.raises(ValueError, match="Ambiguous"):
        snap.resolve(spec.specification_id)
    ctx = sp.SpecificationContext(contract_id="agreement")
    change = sp.SpecificationOverride(spec.reference, ctx.contract_id,
                                      {"delivery": {"locations": ["B"]}}, "agreed location")
    result = snap.resolve(spec.reference, context=ctx, override=change)
    assert result.parameters["delivery"]["locations"] == ("B",)
    assert spec.parameters["delivery"]["locations"] == ("A",)
    for invalid in (replace(change, contract_id="other"),
                    replace(change, target=sp.SpecificationReference("energy:oil", "B")),
                    replace(change, changes={"unknown": True})):
        with pytest.raises(ValueError):
            snap.resolve(spec.reference, context=ctx, override=invalid)
