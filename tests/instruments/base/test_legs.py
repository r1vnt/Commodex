"""Tests for commodex.instruments.base.legs (Sections 13.1 - 13.5)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from fractions import Fraction
import json

import pytest

from commodex.core.conventions.types import ConventionReference
from commodex.instruments.base.legs import (
    EconomicDirection,
    InstrumentLeg,
    LegRatioBasis,
    LegRole,
    LegType,
    add_leg,
    compose_legs,
    create_leg,
    get_leg,
    get_leg_dependencies,
    get_leg_exposure,
    get_legs,
    normalise_leg,
    remove_leg,
    replace_leg,
    reverse_leg,
    scale_leg,
    validate_leg,
    validate_leg_compatibility,
)
from commodex.instruments.base.types import (
    InstrumentQuantity,
    InstrumentTerms,
    LifecycleReference,
    PayoffReference,
    SettlementDefinition,
    UnderlyingReference,
)


def test_section_13_1_and_13_4_enums_and_spark_spread_compatibility() -> None:
    assert len(LegType) == 14
    assert {t.value for t in LegType} == {
        "fixed_price",
        "floating_price",
        "physical",
        "premium",
        "futures",
        "option",
        "financing",
        "fx",
        "capacity",
        "service",
        "contingent",
        "fee",
        "entitlement",
        "composite",
    }
    assert len(LegRatioBasis) == 7
    assert {b.value for b in LegRatioBasis} == {
        "contract_count",
        "physical_quantity",
        "monetary_notional",
        "dimensionless_weight",
        "processing_conversion",
        "energy_equivalent",
        "contractual_hedge_ratio",
    }

    # Spark spread: power (MWh) vs natural gas (MMBtu) with independent maturities/currencies/settlements (Section 13.5)
    power_no_basis = create_leg(
        "LEG.PWR",
        role=LegRole.FLOATING,
        leg_type=LegType.FUTURES,
        direction=EconomicDirection.LONG,
        underlying_reference=UnderlyingReference(reference_id="UND.PWR", commodity_id="POWER", unit="MWh", currency="EUR"),
        quantity=InstrumentQuantity(quantity=Decimal("1000"), unit="MWh"),
        ratio=Decimal("1"),
        currency="EUR",
        quotation_basis="EUR/MWh",
        maturity_date=date(2027, 6, 30),
        delivery_start=date(2027, 6, 1),
        delivery_end=date(2027, 6, 30),
        settlement_definition=SettlementDefinition(settlement_method="physical", delivery_mechanism="grid_delivery"),
        settlement_reference=ConventionReference("SETT.PWR.GRID", "1.0.0"),
        lifecycle_reference=LifecycleReference(lifecycle_id="LC.PWR.202706", version="1.0.0"),
        payoff_reference=PayoffReference(payoff_id="PAY.PWR", payoff_type="linear_future"),
    )
    gas_no_basis = create_leg(
        "LEG.GAS",
        role=LegRole.FLOATING,
        leg_type=LegType.FUTURES,
        direction=EconomicDirection.SHORT,
        underlying_reference=UnderlyingReference(reference_id="UND.GAS", commodity_id="NATURAL_GAS", unit="MMBtu", currency="USD"),
        quantity=InstrumentQuantity(quantity=Decimal("7500"), unit="MMBtu"),
        ratio=Decimal("7.5"),
        currency="USD",
        quotation_basis="USD/MMBtu",
        maturity_date=date(2027, 5, 28),  # Independent maturity from power leg!
        delivery_start=date(2027, 6, 1),
        delivery_end=date(2027, 6, 30),
        settlement_definition=SettlementDefinition(settlement_method="cash", settlement_currency="USD"),
        settlement_reference=ConventionReference("SETT.GAS.CASH", "1.0.0"),
        lifecycle_reference=LifecycleReference(lifecycle_id="LC.GAS.202706", version="1.0.0"),
        payoff_reference=PayoffReference(payoff_id="PAY.GAS", payoff_type="linear_future"),
    )

    # Heterogeneous spark spread WITHOUT explicit ratio_basis MUST fail compatibility validation
    bad_spark = validate_leg_compatibility((power_no_basis, gas_no_basis))
    assert bad_spark.is_valid is False
    assert bad_spark.errors[0].code == "LEGS_HETEROGENEOUS_RATIO_BASIS_REQUIRED"

    # With explicit ENERGY_EQUIVALENT ratio_basis, passes cleanly despite independent currencies/maturities/settlements
    power_leg = create_leg(
        "LEG.PWR",
        role=LegRole.FLOATING,
        leg_type=LegType.FUTURES,
        direction=EconomicDirection.LONG,
        underlying_reference=power_no_basis.underlying_reference,
        quantity=power_no_basis.quantity,
        ratio=Decimal("1"),
        ratio_basis=LegRatioBasis.ENERGY_EQUIVALENT,
        currency="EUR",
        quotation_basis="EUR/MWh",
        maturity_date=date(2027, 6, 30),
        settlement_definition=power_no_basis.settlement_definition,
        settlement_reference=power_no_basis.settlement_reference,
        lifecycle_reference=power_no_basis.lifecycle_reference,
        payoff_reference=power_no_basis.payoff_reference,
    )
    gas_leg = create_leg(
        "LEG.GAS",
        role=LegRole.FLOATING,
        leg_type=LegType.FUTURES,
        direction=EconomicDirection.SHORT,
        underlying_reference=gas_no_basis.underlying_reference,
        quantity=gas_no_basis.quantity,
        ratio=Decimal("7.5"),
        ratio_basis=LegRatioBasis.ENERGY_EQUIVALENT,
        currency="USD",
        quotation_basis="USD/MMBtu",
        maturity_date=date(2027, 5, 28),
        settlement_definition=gas_no_basis.settlement_definition,
        settlement_reference=gas_no_basis.settlement_reference,
        lifecycle_reference=gas_no_basis.lifecycle_reference,
        payoff_reference=gas_no_basis.payoff_reference,
    )
    assert validate_leg_compatibility((power_leg, gas_leg)).is_valid is True

    # Round-trip preserves all Section 13.5 independent fields
    rt = InstrumentLeg.from_dict(json.loads(json.dumps(power_leg.to_dict())))
    assert rt == power_leg


def test_section_13_3_all_immutable_leg_operations_dependencies_exposure_and_composition() -> None:
    l1 = create_leg(
        "LEG.1",
        role=LegRole.FIXED,
        leg_type=LegType.FIXED_PRICE,
        direction=EconomicDirection.PAY,
        underlying_reference=UnderlyingReference(reference_id="UND.BRENT", commodity_id="CRUDE_OIL", unit="bbl", currency="USD"),
        quantity=InstrumentQuantity(quantity=Decimal("1000"), unit="bbl"),
        ratio=Decimal("1"),
        ratio_basis=LegRatioBasis.PHYSICAL_QUANTITY,
        currency="USD",
        settlement_reference=ConventionReference("SETT.SWAP", "1.0.0"),
        lifecycle_reference=LifecycleReference(lifecycle_id="LC.1", version="1.0.0"),
    )
    l2 = create_leg(
        "LEG.2",
        role=LegRole.FLOATING,
        leg_type=LegType.FLOATING_PRICE,
        direction=EconomicDirection.RECEIVE,
        underlying_reference=UnderlyingReference(reference_id="UND.BRENT", commodity_id="CRUDE_OIL", unit="bbl", currency="USD"),
        quantity=InstrumentQuantity(quantity=Decimal("1000"), unit="bbl"),
        ratio=Decimal("1"),
        ratio_basis=LegRatioBasis.PHYSICAL_QUANTITY,
        currency="USD",
    )

    # add_leg, get_legs, get_leg, replace_leg, remove_leg all preserve immutability
    terms0 = InstrumentTerms(currency="USD")
    terms1 = add_leg(terms0, l1)
    terms2 = add_leg(terms1, l2)
    assert len(get_legs(terms0)) == 0  # Original untouched!
    assert len(get_legs(terms2)) == 2
    assert get_leg(terms2, "LEG.2") == l2

    with pytest.raises(ValueError, match="Duplicate leg_id"):
        add_leg(terms2, l1)

    l2_rev = reverse_leg(l2)
    assert l2.direction == "receive"
    assert l2_rev.direction == "pay"
    terms_replaced = replace_leg(terms2, l2_rev)
    assert get_leg(terms_replaced, "LEG.2").direction == "pay"  # type: ignore[union-attr]
    assert get_leg(terms2, "LEG.2").direction == "receive"  # Original untouched!

    terms_removed = remove_leg(terms2, "LEG.1")
    assert [str(lg.leg_id) for lg in get_legs(terms_removed)] == ["LEG.2"]

    # scale_leg & normalise_leg
    l1_scaled = scale_leg(l1, Fraction(3, 2), scale_quantity=True, scale_ratio=True)
    assert l1.quantity.quantity == Decimal("1000")  # Original untouched!
    assert l1_scaled.quantity.quantity == Decimal("1500")  # type: ignore[union-attr]
    assert l1_scaled.ratio == Fraction(3, 2)
    assert normalise_leg(l1_scaled).ratio == Fraction(3, 2)

    # Dependencies & exposure
    deps = get_leg_dependencies(l1)
    assert {d.dependency_type for d in deps} == {"underlying", "convention", "lifecycle"}
    exp_pay = get_leg_exposure(l1)
    assert len(exp_pay) == 1
    assert exp_pay[0].direction == "short"
    assert exp_pay[0].quantity_amount == Decimal("-1000")

    # compose_legs creates composite leg, supports nested get_leg, reverse_leg, and exposure decomposition
    comp = compose_legs("LEG.SWAP_BUNDLE", (l1, l2))
    assert comp.leg_type == LegType.COMPOSITE.value
    assert validate_leg(comp).is_valid is True
    assert get_leg((comp,), "LEG.2") == l2
    comp_exps = get_leg_exposure(comp)
    assert len(comp_exps) == 2
    assert sum(e.quantity_amount for e in comp_exps if e.quantity_amount is not None) == Decimal("0")
