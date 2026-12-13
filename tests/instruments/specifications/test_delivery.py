from dataclasses import FrozenInstanceError, replace
from datetime import date
from decimal import Decimal as D
import json

import pytest

from commodex.core.conventions import delivery as core
from commodex.instruments import specifications as sp
from commodex.instruments.specifications import delivery as d
from commodex.instruments.specifications.quotation import PriceUnit


START = date(2027, 1, 1)
END = date(2027, 2, 1)
JAN = sp.EffectivePeriod(START, END)
CTX = sp.SpecificationContext(commodity_id="copper", effective_date=START, contract_id="contract")
UNIT = PriceUnit("USD/tonne", "USD")


def catalogue():
    points = [
        d.DeliveryPoint("B", "Warehouse B", "warehouse", region_ids=["west"]),
        d.DeliveryPoint("A", "Warehouse A", "warehouse", eligible_commodity_ids=["copper"]),
        d.DeliveryPoint("C", "Oil terminal", "terminal", region_ids=["west"]),
    ]
    return d.LocationRegistry(points, [d.LocationGroup("approved", ["A", "B", "C"])])


def terms(**changes):
    rules = d.EligibleLocations([
        d.LocationEligibility("A", primary=True),
        d.LocationEligibility(group_id="approved", location_type="warehouse"),
    ])
    return d.DeliverySpecification(
        d.DeliveryMechanismConvention("warehouse_warrant_transfer", parameters={"rules": ["x"]}),
        rules, **changes,
    )


@pytest.mark.parametrize("kind", list(d.DeliveryPointType))
def test_virtual_and_physical_locations(kind):
    point = d.DeliveryPoint("site", "Example", kind)
    assert point.latitude is point.longitude is None
    assert point.as_core_location().parameters["point_type"] == kind.value


def test_coordinate_validation_and_immutable_catalogue():
    ids = ["natural_gas"]
    point = d.DeliveryPoint(
        "N", "Pipeline", "pipeline_interconnection", "gb", "GB", "Europe/London",
        D("51.1"), D("-1.3"), "operator", "network", "delivery", "operations", ids,
    )
    ids.clear()
    assert point.country_code == "GB"
    assert point.eligible_commodity_ids == ("natural_gas",)
    assert point.as_core_location().location_type == core.LocationType.PIPELINE_POINT
    assert point.as_core_location().parameters["operational_calendar_id"] == "operations"
    with pytest.raises(FrozenInstanceError):
        point.name = "changed"
    for patch in ({"latitude": 91}, {"longitude": -181}, {"latitude": None},
                  {"latitude": D("NaN")}, {"country_code": "GBR"}):
        with pytest.raises(ValueError):
            replace(point, **patch)
    with pytest.raises(ValueError, match="Duplicate"):
        d.LocationRegistry([point, point])
    with pytest.raises(ValueError, match="Unknown"):
        d.LocationRegistry([point], [d.LocationGroup("missing", ["unknown"])])


def test_primary_alternatives_regions_and_contract_exclusions():
    registry = catalogue()
    spec = terms()
    rules = spec.eligible_locations
    assert [p.location_id for p in rules.list_eligible(registry, CTX)] == ["A", "B"]
    assert rules.list_eligible(registry, CTX, primary=False) == (registry.get("B"),)
    assert spec.resolve_location(registry, CTX).location_id == "A"
    assert not rules.is_eligible("A", registry, replace(CTX, commodity_id="oil"))
    assert not rules.is_eligible("C", registry, CTX)
    terminal = d.EligibleLocations([d.LocationEligibility(region_id="west", location_type="terminal")])
    assert terminal.resolve(registry).location_id == "C"
    restricted = replace(rules, exclusions=[d.LocationEligibility("A", contract_id="contract")])
    assert restricted.resolve(registry, CTX).location_id == "B"
    assert restricted.resolve(registry, replace(CTX, contract_id="other")).location_id == "A"
    with pytest.raises(ValueError, match="contract_id"):
        restricted.resolve(registry, replace(CTX, contract_id=None))
    with pytest.raises(ValueError, match="Ambiguous"):
        d.EligibleLocations([d.LocationEligibility(region_id="west")]).resolve(registry)


def test_half_open_suspension_and_dated_eligibility():
    original = catalogue()
    registry = original.suspend("A", JAN)
    assert terms().resolve_location(registry, CTX).location_id == "B"
    assert terms().resolve_location(original, CTX).location_id == "A"
    assert terms().resolve_location(registry, replace(CTX, effective_date=END)).location_id == "A"
    rules = d.EligibleLocations([d.LocationEligibility("C", effective_period=JAN)])
    assert rules.is_eligible("C", registry, CTX)
    with pytest.raises(LookupError):
        rules.resolve(registry, replace(CTX, effective_date=END))
    with pytest.raises(ValueError, match="effective_date"):
        rules.resolve(registry)


def test_substitution_checks_consent_price_and_current_eligibility():
    registry = catalogue()
    option = core.SubstitutionOption(location_id="B", price_differential=D("-2"), differential_unit="USD/tonne")
    spec = terms(substitution=core.SubstitutionConvention(
        "location_only", [option], requires_price_adjustment=True,
    ))
    with pytest.raises(ValueError, match="consent"):
        d.validate_location_substitution(spec, "B", registry, CTX)
    with pytest.raises(ValueError, match="adjustment"):
        d.validate_location_substitution(spec, "B", registry, CTX, counterparty_consented=True)
    flags = dict(counterparty_consented=True, price_adjustment_supplied=True)
    assert d.validate_location_substitution(spec, "B", registry, CTX, **flags) == option
    with pytest.raises(ValueError, match="ineligible"):
        d.validate_location_substitution(spec, "B", registry.suspend("B", JAN), CTX, **flags)


def test_conflicting_substitution_terms_are_not_resolved_by_order():
    options = [
        d.SubstitutionOption(location_id="B", price_differential=price)
        for price in (-1, -2)
    ]
    with pytest.raises(ValueError, match="Ambiguous substitution"):
        terms(substitution=d.SubstitutionConvention("location_only", options))


def test_adjustments_require_explicit_inputs_and_units():
    rules = [
        d.LocationDifferential("A", "fixed_premium", UNIT, 5),
        d.LocationDifferential("A", "fixed_discount", UNIT, 2),
        d.LocationDifferential("A", "percentage", UNIT, D(".05"), "benchmark"),
        d.LocationDifferential("A", "reference_spread", UNIT, reference_id="A", comparison_id="B"),
        d.LocationDifferential("A", "transportation", UNIT, reference_id="freight"),
        d.LocationDifferential("A", "quality_location", UNIT, -1, grade_id="G"),
        d.LocationDifferential("A", "custom_formula", UNIT, reference_id="formula"),
        d.LocationDifferential("B", "fixed_discount", UNIT, 50, effective_period=JAN),
    ]
    spec = terms(differentials=rules)
    registry = catalogue()
    ctx = replace(CTX, grade_id="G")
    data = {"benchmark": 100, "A": 12, "B": 10, "freight": 5, "formula": -2}
    assert spec.location_adjustment(registry, ctx, inputs=data) == 12
    assert spec.location_adjustment(registry, replace(ctx, grade_id="X"), inputs=data) == 13
    with pytest.raises(ValueError, match="grade_id"):
        spec.location_adjustment(registry, CTX)
    del data["freight"]
    with pytest.raises(ValueError, match="freight"):
        spec.location_adjustment(registry, ctx, inputs=data)
    assert spec.location_adjustment(registry, replace(ctx, location_id="B")) == -50
    assert spec.location_adjustment(registry, replace(ctx, location_id="B", effective_date=END)) == 0
    mixed = terms(differentials=[rules[0], replace(rules[1], unit=PriceUnit("EUR/tonne", "EUR"))])
    with pytest.raises(ValueError, match="different quotation units"):
        mixed.location_adjustment(registry, ctx)


def test_core_and_product_roundtrip():
    assert d.PhysicalDeliveryMechanism is core.PhysicalDeliveryMechanism
    assert d.service_provision(service="storage").custom_name == "service_provision"
    spec = terms(
        delivery_unit="tonne",
        delivery_window=d.DeliveryWindowReference(period=d.DeliveryPeriod(d.DateRange(START, END))),
        nomination=d.DeliveryNominationConvention(notice_days=2),
        differentials=[d.LocationDifferential("A", "fixed_premium", UNIT, 1)],
    )
    selected = spec.as_core_convention(catalogue(), CTX, convention_id="example", version="1")
    assert selected.location.location_id == "A"
    assert selected.mechanism is spec.mechanism
    assert not selected.mechanism.involves_material_transport
    assert selected.nomination.notice_days == 2
    product = sp.ProductSpecification(
        specification_id="test", product_id="copper", commodity_id="copper", name="Copper",
        version="1", market_type="otc", instrument_type="forward", quotation={"unit": "USD/tonne"},
        quantity={"unit": "tonne"}, settlement={"type": "physical"}, lifecycle={"term": "month"},
        delivery=spec,
    )
    restored = sp.ProductSpecification.from_dict(json.loads(json.dumps(product.to_dict())))
    assert restored == product
    assert restored.fingerprint() == product.fingerprint()
    change = sp.SpecificationOverride(product.reference, "contract", {"delivery": terms()}, "agreement")
    assert product.with_override(change).delivery == terms()
    assert product.delivery == spec
