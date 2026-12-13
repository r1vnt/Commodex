from decimal import Decimal

import pytest

from commodex.core.conventions import RoundingMode, quantity
from commodex.core.conventions.quantity import (
    ContractMultiplierRule,
    LotSizeRule,
    MeasurementBasisConvention,
    MeasurementUncertainty,
    MinimumQuantityRule,
    PartialQuantityRule,
    QuantityBasis,
    QuantityConvention,
    QuantityMeasurement,
    QuantityRoundingRule,
    QuantityToleranceOptionHolder,
    QuantityToleranceRule,
    QuantityValidationError,
    TransitLossRule,
    TransitLossTreatment,
    compute_tolerance_bounds,
    evaluate_quantity_tolerance,
    evaluate_transit_loss,
    round_quantity,
    validate_partial_allocation,
    validate_quantity_convention,
    validate_trade_quantity,
)


def test_symmetric_asymmetric_and_absolute_tolerances():
    # Exact prompt example: 50,000 tonnes +/- 5% -> min 47,500, nominal 50,000, max 52,500
    sym = QuantityToleranceRule.symmetric_percentage(
        Decimal("0.05"),
        option_holder=QuantityToleranceOptionHolder.SELLER,
        quantity_unit="tonne",
    )
    bounds = compute_tolerance_bounds(Decimal("50000"), sym)
    assert bounds.min_quantity == Decimal("47500.00")
    assert bounds.nominal_quantity == Decimal("50000")
    assert bounds.max_quantity == Decimal("52500.00")
    assert bounds.option_holder is QuantityToleranceOptionHolder.SELLER

    ev_ok = evaluate_quantity_tolerance(50_000, 48_000, sym)
    assert ev_ok.within_tolerance is True
    assert ev_ok.shortfall_below_min == Decimal(0)

    ev_short = evaluate_quantity_tolerance(50_000, 47_000, sym)
    assert ev_short.within_tolerance is False
    assert ev_short.shortfall_below_min == Decimal("500.00")

    # Asymmetric percentage tolerance (-2% / +10%, buyer's option)
    asym = QuantityToleranceRule.asymmetric_percentage(
        under_fraction=Decimal("0.02"),
        over_fraction=Decimal("0.10"),
        option_holder=QuantityToleranceOptionHolder.BUYER,
    )
    asym_bounds = compute_tolerance_bounds(10_000, asym)
    assert asym_bounds.min_quantity == Decimal("9800.00")
    assert asym_bounds.max_quantity == Decimal("11000.00")
    assert asym_bounds.option_holder is QuantityToleranceOptionHolder.BUYER

    # Absolute tolerance (-500 / +1000 tonnes)
    abs_rule = QuantityToleranceRule.absolute(under_quantity=500, over_quantity=1000, quantity_unit="tonne")
    abs_bounds = compute_tolerance_bounds(50_000, abs_rule)
    assert abs_bounds.min_quantity == Decimal("49500")
    assert abs_bounds.max_quantity == Decimal("51000")


def test_lot_size_multiplier_minimum_quantity_and_partial_allocations():
    lot = LotSizeRule(Decimal("1000"), "bbl", commodity_id="WTI")
    assert lot.lots_to_quantity(5) == Decimal("5000")
    assert lot.quantity_to_lots(Decimal("3000")) == Decimal("3")
    assert lot.is_whole_lot(Decimal("2500")) is False
    with pytest.raises(ValueError, match="Fractional lot count"):
        lot.lots_to_quantity(Decimal("1.5"))

    mult = ContractMultiplierRule(Decimal("1000"), quantity_unit="bbl", price_unit="USD/bbl")
    assert mult.exposure_quantity(3) == Decimal("3000")
    assert mult.notional_value(3, Decimal("75.50")) == Decimal("226500.00")

    min_rule = MinimumQuantityRule(
        minimum_trade_quantity=Decimal("1000"),
        quantity_unit="bbl",
        quantity_increment=Decimal("500"),
        maximum_trade_quantity=Decimal("10000"),
    )
    validate_trade_quantity(Decimal("1500"), min_rule)
    with pytest.raises(ValueError, match="below minimum_trade_quantity"):
        validate_trade_quantity(Decimal("500"), min_rule)
    with pytest.raises(ValueError, match="quantity_increment"):
        validate_trade_quantity(Decimal("1250"), min_rule)

    part = PartialQuantityRule(
        allow_partial=True,
        allow_fractional_units=False,
        min_partial_quantity=Decimal("1000"),
        partial_increment=Decimal("500"),
        quantity_unit="bbl",
    )
    validate_partial_allocation(part, [Decimal("1500"), Decimal("2000")])
    with pytest.raises(ValueError, match="below min_partial_quantity"):
        validate_partial_allocation(part, [Decimal("500"), Decimal("1500")])


def test_all_nine_measurement_bases_uncertainty_losses_and_rounding():
    expected_bases = (
        "NOMINAL",
        "ACTUAL",
        "ACCEPTED",
        "GROSS",
        "NET",
        "DRY",
        "WET",
        "STANDARD",
        "ENERGY_EQUIVALENT",
    )
    assert tuple(b.name for b in QuantityBasis) == expected_bases

    unc = MeasurementUncertainty(
        relative_uncertainty=Decimal("0.0025"),
        confidence_level=Decimal("0.95"),
        standard_reference="API MPMS Ch. 12",
        source="Independent Surveyor",
    )
    meas = QuantityMeasurement(
        value=Decimal("50000"),
        quantity_unit="tonne",
        basis=QuantityBasis.DRY,
        uncertainty=unc,
        certificate_reference="SURVEY-2026-01",
    )
    assert meas.basis is QuantityBasis.DRY
    assert meas.uncertainty is unc

    # Transit loss: 0.5% ocean loss deductible franchise on 100,000 bbl = 500 bbl franchise
    # Discharged 99,200 -> 800 bbl loss -> buyer bears 500, seller bears 300 excess, accepted = 99,700
    loss_rule = TransitLossRule(
        treatment=TransitLossTreatment.DEDUCTIBLE_FRANCHISE,
        allowance_fraction=Decimal("0.005"),
        quantity_unit="bbl",
    )
    loss_eval = evaluate_transit_loss(loss_rule, loaded_quantity=100_000, discharged_quantity=99_200)
    assert loss_eval.total_loss == Decimal("800")
    assert loss_eval.allowance_limit == Decimal("500.000")
    assert loss_eval.buyer_borne_loss == Decimal("500.000")
    assert loss_eval.seller_borne_loss == Decimal("300.000")
    assert loss_eval.accepted_settlement_quantity == Decimal("99700.000")

    # Rounding
    rr = QuantityRoundingRule(RoundingMode.HALF_UP, decimal_places=3, quantity_unit="tonne")
    assert round_quantity(Decimal("50000.1236"), rr) == Decimal("50000.124")


def test_quantity_convention_and_validation():
    conv = QuantityConvention(
        convention_id="CARGO-COAL-QTY",
        version="1",
        quantity_unit="tonne",
        measurement_basis=MeasurementBasisConvention(
            basis=QuantityBasis.DRY,
            quantity_unit="tonne",
            moisture_adjustment_required=True,
        ),
        lot_size_rule=LotSizeRule(Decimal("1000"), "tonne"),
        minimum_quantity_rule=MinimumQuantityRule(Decimal("10000"), "tonne", quantity_increment=Decimal("1000")),
        tolerance_rule=QuantityToleranceRule.symmetric_percentage(Decimal("0.05"), quantity_unit="tonne"),
        rounding_rule=QuantityRoundingRule(RoundingMode.HALF_UP, decimal_places=2, quantity_unit="tonne"),
    )
    validate_quantity_convention(conv)
    assert conv.tolerance_bounds(50_000).min_quantity == Decimal("47500.00")
    assert conv.round(Decimal("50000.126")) == Decimal("50000.13")

    # Mismatched unit caught by validation
    bad_unit = QuantityConvention(
        convention_id="BAD",
        version="1",
        quantity_unit="tonne",
        measurement_basis=MeasurementBasisConvention(QuantityBasis.NET, "bbl"),
    )
    with pytest.raises(QuantityValidationError, match="does not match"):
        validate_quantity_convention(bad_unit)


def test_quantity_package_all_exports_resolvable():
    for name in quantity.__all__:
        assert hasattr(quantity, name)
