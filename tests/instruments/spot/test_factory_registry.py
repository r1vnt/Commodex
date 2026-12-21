"""Synthetic factory and registry integration, without a global product catalogue."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from commodex.instruments.base.quantity import FixedQuantity
from commodex.instruments.specifications.base import ProductSpecification
from commodex.instruments.spot import (
    CommodityReference, DeliveryMechanism, DeliveryRule, DuplicatePolicy, DuplicateSpotEntryError,
    MissingSpotInputError, QuantityTerms, SettlementMethod, SpecificationReference, SpotContext,
    SpotConvention, SpotFactory, SpotFamily, SpotInstrument, SpotProduct, SpotRegistry,
    SpotResolutionEngine, SpotResolutionError, SpotValidationError,
)
from commodex.instruments.spot.contracts import fixed_price
from commodex.instruments.spot.generation import generate_payoffs

DAY = date(2027, 1, 10)
NOW = datetime(2027, 1, 10, 10, tzinfo=UTC)


def inputs(unit="bbl"):
    return dict(instrument_id="EX.1", trade_date=DAY,
                quantity=QuantityTerms(quantity=Decimal("10.5"), unit=unit, basis="fixed"),
                pricing=fixed_price(75, currency="USD", quotation_unit=f"USD/{unit}"),
                delivery=DeliveryMechanism.TRUCK, settlement=SettlementMethod.PHYSICAL_DELIVERY)


@pytest.mark.parametrize("name,sector,unit", [
    ("crude_oil", "energy", "bbl"), ("natural_gas", "energy", "MMBtu"),
    ("lng", "energy", "MMBtu"), ("electricity", "energy", "MWh"),
    ("precious_metal", "precious_metals", "g"), ("metal_concentrate", "metals", "kg"),
    ("grain", "agriculture", "kg"), ("carbon_allowance", "environmental", "tCO2e"),
    ("renewable_certificate", "environmental", "REC"),
])
def test_family_defaults(name, sector, unit):
    terms = inputs(unit)
    if sector == "environmental":
        terms.update(delivery=DeliveryMechanism.REGISTRY, settlement=SettlementMethod.REGISTRY_TRANSFER)
    instrument = getattr(SpotFactory, name)(specification="DEMO", **terms)
    assert instrument == SpotFactory.create(commodity=name, specification="DEMO", **terms)
    assert isinstance(instrument, SpotInstrument)
    assert instrument.commodity.commodity_id == name and instrument.sector == sector
    assert instrument.contract_type == ("certificate" if sector == "environmental" else "physical")
    assert instrument.get_quantity_definition().quantity == Decimal("10.5")


def test_specification_and_base_quantity():
    spec = ProductSpecification(specification_id="V:OIL", product_id="P", version="4",
                                commodity_id="OIL", instrument_type="spot", parameters={"synthetic": True})
    terms = inputs()
    terms["quantity"] = FixedQuantity(quantity_per_lot=Decimal("25"), lot_count=2, unit="bbl")
    instrument = SpotFactory.crude_oil(specification=spec, **terms)
    assert instrument.specification == spec.reference
    assert instrument.product_id == "P" and instrument.version == "1"
    assert instrument.resolve(SpotContext(as_of=NOW), strict=True).pricing.consideration.amount == 3750
    with pytest.raises(SpotValidationError):
        SpotFactory.create(commodity="GAS", specification=spec, **terms)
    with pytest.raises(SpotValidationError):
        SpotFactory.create(specification=replace(spec, instrument_type="future"), **terms)
    with pytest.raises(SpotValidationError):
        SpotFactory.carbon_allowance(specification="DEMO", **terms)


def test_product_selection_and_independent_versions():
    registry = SpotRegistry(namespace="vendor")
    product = SpotProduct(product_id="P", commodity=CommodityReference(commodity_id="OIL"),
                          specification=SpecificationReference(specification_id="S", version="7"),
                          contract_type="physical")
    registry.register_product(product, version="old", effective_to=DAY)
    updated = replace(product, specification=replace(product.specification, version="8"))
    registry.register_product(updated, version="new", effective_from=DAY)
    registry.register_product(product, namespace="other")
    instrument = SpotFactory.from_product("P", registry=registry, version="3", **inputs())
    assert instrument.specification.version == "8" and instrument.version == "3"
    assert registry.get("product", "P", effective_date=DAY - timedelta(days=1)) == product
    assert registry.get("product", "P", namespace="other", effective_date=DAY) == product
    with pytest.raises(MissingSpotInputError):
        SpotFactory.from_product("P", product_version="old", registry=registry, **inputs())
    with pytest.raises(SpotResolutionError, match="Ambiguous"):
        registry.get("product", "P")


def test_registered_convention_provider():
    registry = SpotRegistry()
    convention = SpotConvention(convention_id="RULE", delivery_rule=DeliveryRule(timing="next_day"),
                                effective_from=DAY, published_at=NOW)
    registry.register_convention(convention)
    instrument = SpotFactory.crude_oil(specification="DEMO", **inputs())
    context = SpotContext(as_of=NOW, convention_provider=registry)
    assert instrument.resolve_dates(context).dates.delivery_commencement == DAY + timedelta(days=1)
    early = replace(context, as_of=NOW - timedelta(seconds=1))
    assert not instrument.resolve_dates(early).is_resolved
    with pytest.raises(MissingSpotInputError):
        registry.get("convention", "RULE", effective_date=DAY, as_of=early.as_of)
    with pytest.raises(SpotValidationError):
        registry.register_convention(convention, version="different")


def test_independent_sockets_and_duplicate_policies():
    registry = SpotRegistry()
    family = SpotFamily(family_id="demo", sector="industrial")
    registry.register_family(family)
    for kind, value in (("pricing", fixed_price), ("delivery", DeliveryMechanism.TRUCK),
                        ("settlement", SettlementMethod.PHYSICAL_DELIVERY), ("quantity", inputs()["quantity"]),
                        ("resolver", SpotResolutionEngine()), ("generator", generate_payoffs)):
        registry.register(kind, "demo", value)
    terms = {kind: registry.get(kind, "demo") for kind in ("delivery", "settlement", "quantity")}
    price = registry.get("pricing", "demo")(75, currency="USD", quotation_unit="USD/bbl")
    instrument = SpotFactory.create(family=registry.get("family", "demo"), specification="DEMO",
                                    trade_date=DAY, instrument_id="I", pricing=price, **terms)
    result = registry.get("resolver", "demo").resolve(instrument, SpotContext(as_of=NOW))
    assert registry.get("generator", "demo")(result)[0].amount == Decimal("787.50")
    with pytest.raises(SpotValidationError):
        registry.register("resolver", "invalid", object())
    original = registry.register("extension", "demo", 1)
    with pytest.raises(DuplicateSpotEntryError):
        registry.register("extension", "demo", 2)
    assert registry.register("extension", "demo", 2, on_duplicate="keep") is original
    registry.register("extension", "demo", 2, on_duplicate=DuplicatePolicy.REPLACE)
    assert registry.unregister("extension", "demo", version="1").value == 2
    assert original.value == 1
    with pytest.raises(MissingSpotInputError):
        registry.get("extension", "demo")


def test_atomic_duplicate_detection():
    registry = SpotRegistry()

    def attempt(value):
        try:
            registry.register("extension", "demo", value)
        except DuplicateSpotEntryError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(attempt, range(25))) == 1
    assert len(registry.list_entries()) == 1
