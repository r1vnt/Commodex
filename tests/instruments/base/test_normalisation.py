"""Lossless normalisation of synthetic external instrument definitions."""

from datetime import UTC, date, datetime
from decimal import Decimal, localcontext
from fractions import Fraction

import pytest

from commodex.core.units.registry import parse_unit
from commodex.core.units.types import PhysicalQuantity
from commodex.instruments.base.normalisation import (
    get_normalisation_diagnostics, normalise_instrument, normalise_legs,
    normalise_metadata, normalise_price, normalise_quantity, normalise_references,
    normalise_terms,
)
from commodex.instruments.base.types import InstrumentNormalisationResult, InstrumentQuantity
from commodex.instruments.specifications.quotation.price_scale import BASIS_POINTS, US_CENTS


def external():
    return {
        "instrument_id": "commodex:agriculture:corn:future:202712",
        "instrument_type": " FUTURE ",
        "specification_reference": {"specification_id": "SPEC.CORN", "version": "3"},
        "version": "1",
        "terms": {
            "effective_date": "2027-01-01", "maturity_date": "2027-12-31", "currency": "usd",
            "quantity_definition": {"quantity": "1000", "unit": "bu", "commodity_id": "maize"},
            "pricing": {"price_type": "FIXED", "fixed_price": "450.123",
                        "currency": "usd", "quotation_unit": "cents/bushel",
                        "benchmark_reference": {"benchmark_id": "Vendor.Dec27", "version": "2"}},
            "delivery": {"delivery_start": "2027-12-01", "delivery_end": "2027-12-31",
                         "parameters": {"timezone": " America/Chicago "}},
        },
        "metadata": {"provider_id": " Source-A ", "source_type": "EXTERNAL_PROVIDER",
                     "created_at": "2026-11-04T18:00:00+01:00", "tags": ["z", "a", "a"]},
    }


def test_external_definition_preserves_source_contract_and_off_grid_price():
    data = external()
    result = normalise_instrument(data, commodity_aliases={"maize": "CORN"})
    assert isinstance(result, InstrumentNormalisationResult)
    assert result.changed
    canonical = result.instrument
    assert canonical.instrument_id == "COMMODEX:AGRICULTURE:CORN:FUTURE:202712"
    assert canonical.instrument_type == "future"
    terms = canonical.terms
    assert terms.pricing.fixed_price == Decimal("4.50123")
    assert terms.pricing.quotation_unit == str(parse_unit("USD/bushel"))
    assert terms.pricing.benchmark_reference.benchmark_id == "Vendor.Dec27"
    assert terms.pricing.benchmark_reference.version == "2"
    assert terms.delivery.delivery_start == date(2027, 12, 1)
    assert terms.delivery.delivery_end == date(2027, 12, 31)
    assert terms.delivery.parameters["timezone"] == "America/Chicago"
    assert terms.quantity_definition.commodity_id == "CORN"
    assert terms.quantity_definition.physical_quantity.commodity_id == "CORN"
    assert canonical.metadata.provider_id == "Source-A"
    assert canonical.metadata.created_at.value == datetime(2026, 11, 4, 17, tzinfo=UTC)
    assert canonical.metadata.tags == ("a", "z")
    assert "terms.pricing.fixed_price" in get_normalisation_diagnostics(result)
    data["terms"]["pricing"]["fixed_price"] = "0"
    assert result.source["terms"]["pricing"]["fixed_price"] == "450.123"
    with pytest.raises(TypeError):
        result.source["terms"]["pricing"]["fixed_price"] = "0"
    for source in (canonical, canonical.to_dict()):
        again = normalise_instrument(source)
        assert not again.changed and not again.applied_steps
        assert again.normalised_fingerprint == result.normalised_fingerprint


def test_scaling_and_ratios_remain_exact_under_low_decimal_precision():
    with localcontext() as context:
        context.prec = 3
        assert normalise_price("450.0000123456789", US_CENTS) == Decimal("4.500000123456789")
        assert normalise_price(250, BASIS_POINTS) == Decimal("0.025")
        pricing = normalise_price({"currency": "GBp", "quotation_unit": "therm",
                                   "fixed_price": "-0.12345", "differential": "2",
                                   "floor_price": "-5", "cap_price": "10"})
        assert pricing.fixed_price == Decimal("-0.0012345") and pricing.currency == "GBP"
        assert pricing.differential == Decimal("0.02")
        assert (pricing.floor_price, pricing.cap_price) == (Decimal("-0.05"), Decimal("0.1"))
        assert normalise_price(pricing) == pricing
        legs = normalise_legs([{"leg_id": "Z", "ratio": "1/3", "direction": "S",
                                "child_legs": [{"leg_id": "C", "direction": "purchase"}]},
                               {"leg_id": "A", "ratio": "0.8", "direction": "LONG"}])
        assert [leg.leg_id for leg in legs] == ["Z", "A"]
        assert legs[0].direction == "sell" and legs[0].ratio == Fraction(1, 3)
        assert legs[0].child_legs[0].direction == "buy"
        assert legs[1].ratio == Decimal("0.8")


def test_normalise_physical_quantity_preserves_location_and_explicit_zero():
    physical = PhysicalQuantity(Decimal("5"), "kg", commodity_id="metal", location="W1")
    definition = InstrumentQuantity(quantity=physical, lot_size="5", multiplier="3/2")
    normal = normalise_quantity(definition, commodity_aliases={"metal": "CU"})
    assert normal.unit == "kilogram" and normal.quantity == 5
    assert normal.physical_quantity.location == "W1" and normal.physical_quantity.commodity_id == "CU"
    assert normal.multiplier == Fraction(3, 2) and normal.lot_size == 5
    assert normalise_quantity(0, "kg").quantity == 0
    assert normalise_quantity({"quantity_type": "VARIABLE", "unit": "kg"}).quantity is None
    with pytest.raises(ValueError):
        normalise_quantity(definition, "tonne")


def test_reference_identity_and_versions():
    dependency, underlying = normalise_references([
        {"dependency_id": "D", "dependency_type": "INSTRUMENT",
         "target_id": "commodex:energy:oil:future:202703", "version": "v1"},
        {"reference_id": "R", "commodity_id": "wti", "underlying_type": "COMMODITY",
         "unit": "bbl", "version": "12"},
    ], commodity_aliases={"wti": "WTI"})
    assert dependency.target_id == "COMMODEX:ENERGY:OIL:FUTURE:202703"
    assert dependency.version == "v1" and underlying.version == "12"
    assert underlying.commodity_id == "WTI" and underlying.unit == str(parse_unit("bbl"))


def test_native_source_precision_and_minor_currency_are_preserved():
    data = external()
    data["terms"]["pricing"] = {"fixed_price": Decimal("100.000"), "currency": "GBp",
                                "quotation_unit": "therm"}
    data["terms"]["legs"] = [{"leg_id": "first", "ratio": Fraction(2, 3)}]
    result = normalise_instrument(data)
    assert result.source["terms"]["pricing"]["fixed_price"].as_tuple().exponent == -3
    assert result.source["terms"]["legs"][0]["ratio"] == Fraction(2, 3)
    assert result.instrument.terms.pricing.currency == "GBP"
    assert result.instrument.terms.pricing.fixed_price == Decimal("1")
    assert not normalise_instrument(result.instrument.to_dict()).changed


@pytest.mark.parametrize("invalid", [
    lambda: normalise_quantity(None, "bbl"),
    lambda: normalise_quantity({"unit": "kg"}),
    lambda: normalise_price(1.23, US_CENTS),
    lambda: normalise_price({"fixed_price": "10", "currency": "EUR", "quotation_unit": "cents/bu"}),
    lambda: normalise_price({"fixed_price": "10", "currency": "USD", "quotation_unit": "EUR/MWh"}),
    lambda: normalise_legs([{"leg_id": "A", "ratio": -1}]),
    lambda: normalise_legs([{"leg_id": "A", "ratio": 0.1}]),
    lambda: normalise_legs([{"leg_id": "A", "ratio": {
        "__type__": "fraction", "numerator": 1.5, "denominator": 2,
    }}]),
    lambda: normalise_price({"currency": "GBp", "fixed_price": {"__type__": "decimal", "value": 2.7}}),
    lambda: normalise_terms({"effective_date": datetime(2027, 1, 1, tzinfo=UTC)}),
    lambda: normalise_terms({"delivery": {"delivery_month": "2027-12"}}),
    lambda: normalise_terms({"settlement_definition": {
        "settlement_method": "cash", "benchmark_id": "MUST_NOT_DISCARD",
    }}),
    lambda: normalise_references([{"dependency_id": "D", "dependency_type": "instrument",
                                   "target_id": "I", "required": "false"}]),
    lambda: normalise_metadata({"created_at": "2027-01-01T12:00:00"}),
    lambda: normalise_instrument(external(), commodity_aliases={"maize": "corn", "corn": "maize"}),
    lambda: normalise_instrument({**external(), "instrument_id": "UTI:transaction"}),
    lambda: normalise_instrument({**external(), "fingerprint": "wrong"}),
])
def test_no_lossy_coercions_or_silent_contract_changes(invalid):
    with pytest.raises((TypeError, ValueError)):
        invalid()
