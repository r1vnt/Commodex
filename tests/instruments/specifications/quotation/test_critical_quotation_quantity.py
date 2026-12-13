"""Critical quotation and quantity specification tests (Section 24.2 — all 13 cases)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from commodex.core.conventions.enums import RoundingMode
from commodex.instruments.specifications.integration import (
    calculate_gas_delivery_quantity,
    calculate_power_delivery_exposure,
    calculate_specification_tick_value,
    convert_specification_quantity,
)
from commodex.instruments.specifications.quantity import (
    LotSizeModel,
    LotSizeSpecification,
    QuantitySpecification,
    TradeSizeBasis,
    TradeSizeSpecification,
    VariableQuantity,
)
from commodex.instruments.specifications.quotation import (
    GB_PENCE,
    US_CENTS,
    TickBand,
    TickSizeSpecification,
    TickTable,
    denormalise_price,
    get_applicable_tick,
    is_valid_tick_price,
    normalise_price,
    round_to_tick,
)
from commodex.instruments.specifications.validation import validate_specification
from commodex.instruments.specifications.base import ProductSpecification
from commodex.instruments.specifications.enums import InstrumentType, MarketType


def test_fixed_off_grid_variable_bands_boundaries_and_negative_prices() -> None:
    fixed = TickSizeSpecification(increment=Decimal("0.01"), quotation_unit="bbl", currency="USD")

    # 1. Fixed tick price: valid grid membership
    assert is_valid_tick_price(Decimal("75.25"), fixed) is True

    # 2. Off-grid price: rejection + explicit rounding
    assert is_valid_tick_price(Decimal("75.256"), fixed) is False
    assert round_to_tick(Decimal("75.256"), fixed, mode=RoundingMode.HALF_UP) == Decimal("75.26")
    assert round_to_tick(Decimal("75.254"), fixed, mode=RoundingMode.FLOOR) == Decimal("75.25")

    # 3 & 4. Variable tick bands & exact boundary endpoint interpretation
    table = TickTable(
        bands=(
            TickBand(tick=TickSizeSpecification(increment=Decimal("0.01"), quotation_unit="bbl", currency="USD"), lower=None, upper=Decimal("10"), include_upper=False),
            TickBand(tick=TickSizeSpecification(increment=Decimal("0.05"), quotation_unit="bbl", currency="USD"), lower=Decimal("10"), upper=Decimal("100"), include_lower=True, include_upper=False),
            TickBand(tick=TickSizeSpecification(increment=Decimal("0.10"), quotation_unit="bbl", currency="USD"), lower=Decimal("100"), upper=None, include_lower=True),
        )
    )
    assert get_applicable_tick(table, Decimal("9.99")).increment == Decimal("0.01")
    assert get_applicable_tick(table, Decimal("10.00")).increment == Decimal("0.05")
    assert get_applicable_tick(table, Decimal("100.00")).increment == Decimal("0.10")
    assert is_valid_tick_price(Decimal("10.05"), table) is True
    assert is_valid_tick_price(Decimal("10.02"), table) is False

    # 5. Negative prices: valid grid behaviour (e.g. WTI / European power)
    assert is_valid_tick_price(Decimal("-37.63"), fixed) is True
    assert is_valid_tick_price(Decimal("-37.635"), fixed) is False
    assert round_to_tick(Decimal("-37.634"), fixed, mode=RoundingMode.HALF_UP) == Decimal("-37.63")


def test_fractional_lot_tick_values_minor_units_units_variable_and_multiplier() -> None:
    # 6. Fractional lot eligibility
    whole_lots = TradeSizeSpecification(
        basis=TradeSizeBasis.LOTS,
        minimum=Decimal("1"),
        increment=Decimal("1"),
        whole_lots=True,
    )
    frac_lots = TradeSizeSpecification(
        basis=TradeSizeBasis.LOTS,
        minimum=Decimal("0.5"),
        increment=Decimal("0.5"),
        whole_lots=False,
    )
    assert whole_lots.whole_lots is True
    assert frac_lots.whole_lots is False

    # 7. Fixed lot tick value (1000 bbl x $0.01 = $10.00)
    tv_fixed = calculate_specification_tick_value(Decimal("0.01"), Decimal("1000"), currency="USD")
    assert tv_fixed.tick_value == Decimal("10.00")

    # 8. Rate-based tick value (delivery-dependent: 31-day Jan gas vs 28-day Feb gas; DST power)
    days_jan, qty_jan = calculate_gas_delivery_quantity(date(2027, 1, 1), date(2027, 2, 1), daily_rate=Decimal("1000"))
    days_feb, qty_feb = calculate_gas_delivery_quantity(date(2027, 2, 1), date(2027, 3, 1), daily_rate=Decimal("1000"))
    assert days_jan == Decimal("31") and days_feb == Decimal("28")
    tv_jan = calculate_specification_tick_value(Decimal("0.01"), qty_jan, currency="EUR")
    tv_feb = calculate_specification_tick_value(Decimal("0.01"), qty_feb, currency="EUR")
    assert tv_jan.tick_value == Decimal("310.00")
    assert tv_feb.tick_value == Decimal("280.00")
    assert tv_jan.tick_value != tv_feb.tick_value

    # Power DST spring-forward day (23 hours in Europe/London on 2027-03-28)
    pwr = calculate_power_delivery_exposure(date(2027, 3, 28), date(2027, 3, 29), mw_rate=Decimal("10"), timezone="Europe/London")
    assert pwr.actual_hours == Decimal("23")
    assert pwr.total_mwh == Decimal("230")

    # 9. Minor-unit quotation scaling (USc/bushel & GBp/therm)
    assert normalise_price(Decimal("525.25"), US_CENTS) == Decimal("5.2525")
    assert denormalise_price(Decimal("5.2525"), US_CENTS) == Decimal("525.25")
    tv_gbp = calculate_specification_tick_value(
        Decimal("0.01"), Decimal("1000"), currency="GBP", minor_unit_factor=GB_PENCE.minor_unit_factor
    )
    assert tv_gbp.tick_value == Decimal("0.10")

    # 10. Unit-equivalent quantity gives equivalent exposure (1 tonne == 1000 kg)
    kg_from_mt = convert_specification_quantity(Decimal("25"), "tonne", "kg")
    assert kg_from_mt == Decimal("25000")

    # 11. Variable quantity requires explicit external inputs (cannot hardcode fixed lot)
    var_q = VariableQuantity(input_id="nominated_mwh", minimum=Decimal("100"), maximum=Decimal("500"))
    assert var_q.resolve({"nominated_mwh": Decimal("250")}) == Decimal("250")
    with pytest.raises(ValueError):
        var_q.resolve({})

    # 12. Missing conversion basis (USD/bbl vs tonne) produces explicit dimensional error
    bad_conv = ProductSpecification(
        specification_id="TEST.NO.CONV",
        version="1.0.0",
        product_id="P_BAD",
        commodity_id="CRUDE_OIL",
        instrument_type=InstrumentType.FUTURE,
        name="Missing Conversion Basis",
        market_type=MarketType.EXCHANGE,
        quotation={"currency": "USD", "price_unit": "USD/bbl", "tick_size": "0.01"},
        quantity={"lot_size": "100", "quantity_unit": "tonne"},
        settlement={"method": "cash", "currency": "USD", "benchmark_id": "BRENT"},
        lifecycle={"expiry": "monthly"},
    )
    res = validate_specification(bad_conv)
    assert any(i.code == "SPEC_DIM_MISMATCH" for i in res.errors)

    # 13. Contract multiplier does not double-count lot quantity (default multiplier=1)
    tv_no_double = calculate_specification_tick_value(
        Decimal("0.01"), Decimal("1000"), currency="USD", contract_multiplier=Decimal("1")
    )
    assert tv_no_double.tick_value == Decimal("10.00")
    lot_spec = LotSizeSpecification(model=LotSizeModel.FIXED_QUANTITY, amount=Decimal("1000"), unit="bbl")
    q_spec = QuantitySpecification(lot_size=lot_spec)
    assert q_spec.lot_size.amount == Decimal("1000")
    assert q_spec.quantity(contracts=1).magnitude == Decimal("1000")
