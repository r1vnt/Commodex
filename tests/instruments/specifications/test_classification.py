from dataclasses import FrozenInstanceError, replace
from decimal import Decimal

import pytest

from commodex.core.units.identifiers import DEFAULT_IDENTIFIER_CATALOG
from commodex.instruments import specifications as sp


TAXONOMY = sp.DEFAULT_COMMODITY_TAXONOMY


def test_coverage_and_existing_units_ids():
    assert set(TAXONOMY.list_sectors()) == set(sp.CommoditySector) - {sp.CommoditySector.METALS}
    assert set(DEFAULT_IDENTIFIER_CATALOG.commodity_ids()) <= set(TAXONOMY.list_commodities())
    for group in TAXONOMY.list_groups():
        assert TAXONOMY.list_commodities(group.sector, group.group_id)
    metals = TAXONOMY.list_commodities("metals")
    assert {"copper", "gold", "steel"} <= set(metals)
    assert "lng" in TAXONOMY.list_commodities("energy", "lng")
    assert "lng_freight" in TAXONOMY.list_commodities("freight", "lng_shipping")
    assert "lng" not in TAXONOMY.list_commodities("freight")


def test_multiple_memberships_do_not_duplicate_commodity_identity():
    item = sp.classify_commodity("ethanol")
    assert {group.sector for group in item.memberships} == {"energy", "chemicals", "agriculture"}
    assert TAXONOMY.list_commodities().count("ethanol") == 1
    assert item.definition.belongs_to("energy", "biofuels")
    assert not item.definition.belongs_to("chemicals", "biofuels")
    assert "ethanol" not in TAXONOMY.list_commodities("chemicals", "biofuels")


def test_subtypes_are_orthogonal_to_grade_origin_location_and_chemistry():
    assert set(TAXONOMY.list_subtypes("crude_oil")) == {
        f"{weight}_{sulphur}" for weight in ("light", "medium", "heavy")
        for sulphur in ("sweet", "sour")
    }
    measurements = {"sulphur": {"values": [Decimal("0.21")], "unit": "percent"}}
    oil = TAXONOMY.classify(
        "crude_oil", subtype="light_sweet", grade_id="example-grade", origin="example-origin",
        location_id="example-port", chemical_characteristics=measurements,
        specification=sp.SpecificationReference("quality", "2"),
    )
    assert oil.paths == (("energy", "crude_oil", "crude_oil", "light_sweet"),)
    assert isinstance(oil.grade_id, sp.GradeId)
    assert isinstance(oil.location_id, sp.LocationId)
    assert replace(oil, location_id="another-port", grade_id=None).paths == oil.paths
    measurements["sulphur"]["values"].clear()
    assert oil.chemical_characteristics["sulphur"]["values"] == (Decimal("0.21"),)
    with pytest.raises(TypeError):
        oil.chemical_characteristics["sulphur"]["unit"] = "ppm"
    with pytest.raises(FrozenInstanceError):
        oil.origin = "changed"


def test_custom_catalogue_is_isolated():
    groups = [sp.CommodityGroup("energy", "synthetic_fuels")]
    new = sp.CommodityDefinition("example_fuel", groups)
    groups.clear()
    custom = TAXONOMY.with_commodity(new)
    updated = custom.extend(
        "example_fuel", memberships=[sp.CommodityGroup("chemicals", "synthetics")],
        subtypes=["experimental"],
    )
    assert len(updated.classify("example_fuel", subtype="experimental").paths) == 2
    assert custom.get("example_fuel").subtypes == ()
    with pytest.raises(KeyError):
        TAXONOMY.get("example_fuel")
    with pytest.raises(ValueError, match="Duplicate"):
        updated.with_commodity(new)
    with pytest.raises(ValueError, match="Unknown subtype"):
        TAXONOMY.classify("gold", subtype="light_sweet")
    with pytest.raises(ValueError):
        TAXONOMY.extend("ethanol", memberships=[sp.CommodityGroup("energy", "biofuels")])


def test_product_integration_checks_sector_without_discarding_other_paths():
    product = sp.ProductSpecification(
        specification_id="example", product_id="ethanol-forward", commodity_id="ethanol",
        version="1", name="Ethanol forward", instrument_type="forward", market_type="otc",
        commodity_sector="chemicals", quotation={"unit": "USD"}, quantity={"unit": "litre"},
        settlement={"type": "cash"}, lifecycle={"term": "monthly"},
    )
    classified = TAXONOMY.classify_product(product)
    assert classified.specification == product.reference
    assert len(classified.paths) == 3
    with pytest.raises(ValueError, match="does not belong"):
        TAXONOMY.classify_product(replace(product, commodity_sector="water"))
