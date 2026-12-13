from decimal import Decimal

import pytest

from commodex.core.conventions import RoundingMode, settlement
from commodex.core.conventions.settlement import (
    DifferentialCategory,
    DifferentialMode,
    PriceDifferential,
    additive_physical_price,
    apply_differentials,
    differential,
)


@pytest.mark.parametrize("name", differential.__all__)
def test_public_exports(name):
    assert name in settlement.__all__
    assert getattr(settlement, name) is getattr(differential, name)


def test_all_nine_differential_categories_exist():
    expected = (
        "LOCATION",
        "QUALITY",
        "TIMING",
        "FREIGHT",
        "PROCESSING",
        "STORAGE",
        "CURRENCY",
        "SUSTAINABILITY",
        "CUSTOM",
    )
    assert tuple(c.name for c in DifferentialCategory) == expected


def test_additive_physical_price_formula_and_category_totals():
    res = additive_physical_price(
        Decimal("75.00"),
        unit="USD/bbl",
        location=Decimal("1.25"),
        quality=Decimal("-0.75"),
        delivery=Decimal("0.40"),
        contract=Decimal("-0.15"),
        benchmark_id="PLATTS-DATED-BRENT",
    )
    # 75.00 + 1.25 - 0.75 + 0.40 - 0.15 = 75.75
    assert res.physical_price == Decimal("75.75")
    assert res.net_price_delta == Decimal("0.75")
    assert res.output_unit == "USD/bbl"
    totals = res.category_totals()
    assert totals[DifferentialCategory.LOCATION] == Decimal("1.25")
    assert totals[DifferentialCategory.QUALITY] == Decimal("-0.75")
    assert totals[DifferentialCategory.TIMING] == Decimal("0.40")
    assert totals[DifferentialCategory.CUSTOM] == Decimal("-0.15")


def test_mixed_additive_multiplicative_percentage_currency_and_contractual():
    # Copper concentrate pricing example:
    # Base LME Cu $9000/mt -> 96.5% payability -> -$80/mt TC/RC processing -> +2% green premium ->
    # convert USD/mt to EUR/mt at 0.90 -> +€15/mt warehouse storage -> contractual rounding floor
    diffs = [
        PriceDifferential.multiplicative(
            DifferentialCategory.QUALITY,
            Decimal("0.965"),
            unit="dimensionless",
            name="metal_payability",
        ),
        PriceDifferential.additive(
            DifferentialCategory.PROCESSING,
            Decimal("-80"),
            unit="USD/mt",
            name="treatment_charge",
        ),
        PriceDifferential.percentage(
            DifferentialCategory.SUSTAINABILITY,
            Decimal("0.02"),
            unit="ratio",
            name="low_carbon_premium",
        ),
        PriceDifferential.multiplicative(
            DifferentialCategory.CURRENCY,
            Decimal("0.90"),
            unit="EUR/USD",
            output_unit="EUR/mt",
            name="eur_settlement_fx",
        ),
        PriceDifferential.additive(
            DifferentialCategory.STORAGE,
            Decimal("15"),
            unit="EUR/mt",
            name="warehouse_rent",
        ),
        PriceDifferential.contractual(
            DifferentialCategory.CUSTOM,
            lambda price, params: price - params["rebate"],
            unit="EUR/mt",
            name="bilateral_rebate",
            parameters={"rebate": Decimal("5")},
        ),
    ]
    res = apply_differentials(
        Decimal("9000"),
        benchmark_unit="USD/mt",
        differentials=diffs,
        rounding_mode=RoundingMode.HALF_UP,
        decimal_places=2,
    )
    # 9000 * 0.965 = 8685
    # 8685 - 80 = 8605
    # 8605 * 1.02 = 8777.10
    # 8777.10 * 0.90 = 7899.39 EUR/mt
    # 7899.39 + 15 = 7914.39 EUR/mt
    # 7914.39 - 5 = 7909.39 EUR/mt
    assert res.physical_price == Decimal("7909.39")
    assert res.output_unit == "EUR/mt"
    assert res.net_price_delta is None  # unit changed from USD/mt to EUR/mt
    assert len(res.applied) == 6
    with pytest.raises(ValueError, match="different price units"):
        res.category_totals()


def test_unit_mismatch_and_invalid_differential_definitions_rejected():
    # Cannot add EUR/bbl to a USD/bbl benchmark without currency conversion
    with pytest.raises(ValueError, match="does not match current price unit"):
        apply_differentials(
            Decimal("75"),
            benchmark_unit="USD/bbl",
            differentials=[
                PriceDifferential.additive(DifferentialCategory.FREIGHT, Decimal("2"), unit="EUR/bbl")
            ],
        )

    # Multiplicative factor must be strictly positive
    with pytest.raises(ValueError, match="non-zero"):
        PriceDifferential.multiplicative(DifferentialCategory.CURRENCY, Decimal("0"))

    # Contractual differential requires a callable
    with pytest.raises(ValueError, match="callable calculator"):
        PriceDifferential(category=DifferentialCategory.CUSTOM, mode=DifferentialMode.CONTRACTUAL, unit="USD/bbl")

    # Additive differential cannot supply calculator
    with pytest.raises(ValueError, match="only permitted for mode='contractual'"):
        PriceDifferential(
            category=DifferentialCategory.LOCATION,
            mode=DifferentialMode.ADDITIVE,
            unit="USD/bbl",
            value=Decimal("1"),
            calculator=lambda p, _: p,
        )
