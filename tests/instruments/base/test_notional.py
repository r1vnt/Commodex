"""Tests for commodex.instruments.base.notional (Sections 16.1 - 16.5)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from fractions import Fraction
import json

import pytest

from commodex.core.calendar.types import DateRange, DeliveryPeriod
from commodex.instruments.base.base import CustomInstrument
from commodex.instruments.base.direction import PositionDirection
from commodex.instruments.base.enums import InstrumentType
from commodex.instruments.base.legs import EconomicDirection, LegRatioBasis, create_leg
from commodex.instruments.base.notional import (
    InstrumentNotional,
    NotionalType,
    ReferencePriceSignMode,
    ReferencePriceType,
    calculate_contract_notional,
    calculate_delta_adjusted_notional,
    calculate_gross_notional,
    calculate_leg_notional,
    calculate_net_notional,
    calculate_notional,
    calculate_period_notional,
    convert_notional,
    validate_notional,
)
from commodex.instruments.base.quantity import FixedQuantity, RateQuantity
from commodex.instruments.base.types import (
    InstrumentQuantity,
    InstrumentTerms,
    InstrumentVersion,
    SpecificationReference,
)


def test_section_16_1_to_16_4_fixed_period_contract_and_leg_notionals() -> None:
    assert len(NotionalType) == 11

    # 1. Fixed linear contract: 5 lots * 1,000 bbl = 5,000 bbl @ USD 80/bbl = USD 400,000
    oil_q = FixedQuantity(quantity_per_lot=Decimal("1000"), lot_count=Decimal("5"), unit="barrel")
    n_oil = calculate_notional(
        oil_q,
        reference_price=Decimal("80"),
        currency="USD",
        reference_price_type=ReferencePriceType.SETTLEMENT,
        price_unit="USD/barrel",
        effective_at=date(2027, 6, 1),
    )
    assert n_oil.amount == Decimal("400000")
    assert n_oil.reference_price_type == "settlement"
    assert validate_notional(n_oil).is_valid is True

    # Round-trip preserves Section 16.3 fields
    rt = InstrumentNotional.from_dict(json.loads(json.dumps(n_oil.to_dict())))
    assert rt.amount == Decimal("400000")
    assert rt.effective_at == date(2027, 6, 1)

    # 2. Per-contract vs multi-contract notional: NEVER double-apply lot_size / multiplier!
    fut = CustomInstrument(
        instrument_id="COMMODEX:INST:WTI:2027Z",
        instrument_type=InstrumentType.FUTURE,
        specification_reference=SpecificationReference("SPEC.WTI", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="crude_future",
        terms=InstrumentTerms(
            currency="USD",
            quantity_definition=InstrumentQuantity(
                quantity=Decimal("1000"),
                unit="barrel",
                lot_size=Decimal("1000"),
                multiplier=Decimal("1000"),
            ),
        ),
    )
    n_one = calculate_contract_notional(fut, reference_price=Decimal("75"), per_contract=True)
    # Must be 1,000 * 75 = 75,000 (NOT 1,000 * 1,000 * 75!)
    assert n_one.amount == Decimal("75000")
    assert n_one.notional_type == NotionalType.PER_CONTRACT.value

    n_ten = calculate_contract_notional(fut, reference_price=Decimal("75"), contract_count=Decimal("10"))
    assert n_ten.amount == Decimal("750000")

    # 3. Period notional for rate-based power: 10 MW * 744h (Jan 2027) * EUR 85/MWh = EUR 632,400
    jan = DeliveryPeriod(interval=DateRange(date(2027, 1, 1), date(2027, 2, 1)), timezone="UTC", commodity="POWER")
    power_q = RateQuantity(rate_per_contract=Decimal("1"), contract_count=Decimal("10"), rate_unit="MW", duration_unit="hour", unit="MWh")
    n_period = calculate_period_notional(
        power_q,
        delivery_period=jan,
        reference_price=Decimal("85"),
        currency="EUR",
        reference_price_type=ReferencePriceType.FIXED,
        price_unit="EUR/MWh",
    )
    assert n_period.amount == Decimal("632400")
    assert n_period.notional_type == NotionalType.PERIOD.value

    # 4. Leg notional + gross/net aggregation
    leg_long = create_leg(
        "L.LONG",
        direction=EconomicDirection.LONG,
        quantity=InstrumentQuantity(quantity=Decimal("1000"), unit="barrel"),
        ratio=Decimal("1"),
        ratio_basis=LegRatioBasis.PHYSICAL_QUANTITY,
        currency="USD",
    )
    leg_short = create_leg(
        "L.SHORT",
        direction=EconomicDirection.SHORT,
        quantity=InstrumentQuantity(quantity=Decimal("1000"), unit="barrel"),
        ratio=Decimal("1"),
        ratio_basis=LegRatioBasis.PHYSICAL_QUANTITY,
        currency="USD",
    )
    nl1 = calculate_leg_notional(leg_long, reference_price=Decimal("82"))
    nl2 = calculate_leg_notional(leg_short, reference_price=Decimal("80"))
    assert nl1.amount == Decimal("82000")
    assert nl2.amount == Decimal("-80000")
    assert calculate_gross_notional((nl1, nl2)).amount == Decimal("162000")
    assert calculate_net_notional((nl1, nl2)).amount == Decimal("2000")


def test_section_16_5_negative_prices_quote_scaling_currency_guards_and_external_delta() -> None:
    # Quotation scaling: US cents/bushel -> 450 cents * 0.01 * 5,000 bu = USD 22,500
    corn = FixedQuantity(quantity_per_lot=Decimal("5000"), unit="bushel")
    n_corn = calculate_notional(
        corn,
        reference_price=Decimal("450"),
        quote_scale=Decimal("0.01"),
        currency="USD",
        reference_price_type=ReferencePriceType.SETTLEMENT,
        price_unit="USc/bushel",
    )
    assert n_corn.amount == Decimal("22500.00")

    # Negative commodity price (WTI -37.63/bbl): explicit ABSOLUTE vs SIGNED mode
    wti = FixedQuantity(quantity_per_lot=Decimal("1000"), unit="barrel")
    n_abs = calculate_notional(
        wti,
        reference_price=Decimal("-37.63"),
        currency="USD",
        price_sign_mode=ReferencePriceSignMode.ABSOLUTE,
    )
    n_sig = calculate_notional(
        wti,
        reference_price=Decimal("-37.63"),
        currency="USD",
        price_sign_mode=ReferencePriceSignMode.SIGNED,
    )
    assert n_abs.amount == Decimal("37630.00")
    assert n_sig.amount == Decimal("-37630.00")

    # Signed directional notional
    n_short = calculate_notional(
        wti,
        reference_price=Decimal("80"),
        currency="USD",
        direction=PositionDirection.SHORT,
    )
    assert n_short.amount == Decimal("-80000")

    # Incompatible currencies rejected without explicit FX conversion
    n_usd = InstrumentNotional(amount=Decimal("100000"), currency="USD", notional_type="monetary")
    n_eur = InstrumentNotional(amount=Decimal("100000"), currency="EUR", notional_type="monetary")
    with pytest.raises(ValueError, match="incompatible currencies"):
        calculate_gross_notional((n_usd, n_eur))
    with pytest.raises(ValueError, match="incompatible currencies"):
        calculate_net_notional((n_usd, n_eur))

    # Explicit FX conversion succeeds with exact Fraction/Decimal rate
    gross_usd = calculate_gross_notional((n_usd, n_eur), target_currency="USD", fx_rates={"EUR/USD": Fraction(110, 100)})
    assert gross_usd.amount == Decimal("210000")
    assert convert_notional(n_eur, "USD", fx_rate=Decimal("1.10")).amount == Decimal("110000.00")

    # Option delta-adjusted notional requires externally supplied delta (<= 1 in abs)
    n_delta = calculate_delta_adjusted_notional(n_usd, delta=Decimal("0.45"))
    assert n_delta.amount == Decimal("45000.00")
    with pytest.raises(ValueError, match="externally supplied"):
        calculate_delta_adjusted_notional(n_usd, delta=None)  # type: ignore[arg-type]

    # Maximum contractual notional ceiling validation
    assert validate_notional(n_usd, max_contractual_notional=Decimal("100000")).is_valid is True
    over = validate_notional(n_usd, max_contractual_notional=Decimal("50000"))
    assert over.is_valid is False and over.errors[0].code == "NOT_EXCEEDS_MAXIMUM"
