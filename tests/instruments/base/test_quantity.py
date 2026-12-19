"""Tests for commodex.instruments.base.quantity (Sections 15.1 - 15.6)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from fractions import Fraction

import pytest

from commodex.core.calendar.types import DateRange, DeliveryPeriod
from commodex.instruments.base.context import InstrumentQuantityContext
from commodex.instruments.base.quantity import (
    CompositeQuantity,
    ContingentQuantity,
    EntitlementQuantity,
    FixedQuantity,
    FormulaQuantity,
    IndexMultiplierQuantity,
    MeteredQuantity,
    NominatedQuantity,
    ProfiledQuantity,
    QuantityModel,
    QuantityProfileSlice,
    QuantityScheduleEntry,
    QuantityState,
    RateQuantity,
    ScheduledQuantity,
    UnlimitedQuantity,
    VariableQuantity,
    convert_quantity,
    get_maximum_quantity,
    get_minimum_quantity,
    get_nominal_quantity,
    get_quantity_profile,
    get_quantity_requirements,
    get_quantity_type,
    resolve_contract_quantity,
    resolve_delivery_quantity,
    scale_quantity,
    validate_quantity,
    validate_quantity_dimensions,
)


def test_section_15_1_and_15_5_models_and_states() -> None:
    assert len(QuantityModel) == 14
    assert len(QuantityState) == 11
    assert {s.value for s in QuantityState} == {
        "nominal",
        "minimum",
        "maximum",
        "scheduled",
        "nominated",
        "confirmed",
        "metered",
        "allocated",
        "accepted",
        "settled",
        "outstanding",
    }


def test_section_15_3_and_15_4_fixed_and_rate_based_power_including_dst() -> None:
    # 15.3 Fixed futures lot: Q = N_lots * Q_per_lot
    oil = FixedQuantity(quantity_per_lot=Decimal("1000"), lot_count=Decimal("5"), unit="barrel", commodity_id="CRUDE_OIL")
    res_oil = resolve_contract_quantity(oil)
    assert res_oil.amount == Decimal("5000")
    assert get_quantity_type(oil) is QuantityModel.FIXED
    assert scale_quantity(oil, Fraction(2, 1)).total_quantity == Decimal("10000")

    # 15.4 Illustrative baseload power contract: 10 contracts * 1 MW * 31-day (744h) = 7,440 MWh
    jan_2027 = DeliveryPeriod(
        interval=DateRange(date(2027, 1, 1), date(2027, 2, 1)),
        timezone="UTC",
        commodity="POWER",
    )
    power = RateQuantity(
        rate_per_contract=Decimal("1"),
        contract_count=Decimal("10"),
        rate_unit="MW",
        duration_unit="hour",
        unit="MWh",
        commodity_id="POWER",
    )
    assert power.contractual_rate == Decimal("10")
    # Unresolved without delivery period must NOT return 0!
    assert len(get_quantity_requirements(power)) == 1
    with pytest.raises(ValueError, match="Cannot resolve RateQuantity"):
        resolve_contract_quantity(power)

    res_jan = resolve_delivery_quantity(power, delivery_period=jan_2027)
    assert res_jan.amount == Decimal("7440")
    assert res_jan.unit == "MWh"

    # DST spring-forward in Europe/London: 2027-03-28 has 23 hours + 2027-03-29 has 24 hours = 47h -> 470 MWh
    dst_period = DeliveryPeriod(
        interval=DateRange(date(2027, 3, 28), date(2027, 3, 30)),
        timezone="Europe/London",
        commodity="POWER",
    )
    res_dst = resolve_delivery_quantity(power, delivery_period=dst_period)
    assert res_dst.amount == Decimal("470")

    # Profiled quantity: peak 20 MW * 12h + off-peak 10 MW * 12h = 360 MWh
    prof = ProfiledQuantity(
        unit="MWh",
        slices=(
            QuantityProfileSlice(rate=Decimal("20"), duration=Decimal("12"), rate_unit="MW", output_unit="MWh", label="peak"),
            QuantityProfileSlice(rate=Decimal("10"), duration=Decimal("12"), rate_unit="MW", output_unit="MWh", label="offpeak"),
        ),
    )
    assert resolve_contract_quantity(prof).amount == Decimal("360")
    assert len(get_quantity_profile(prof)) == 2


def test_section_15_2_and_15_6_all_other_models_unresolved_guards_and_core_units() -> None:
    # Variable, Nominated, Metered, Formula, Contingent, Unlimited NEVER default silently to 0
    var_q = VariableQuantity(unit="tonne", minimum_quantity=Decimal("100"), maximum_quantity=Decimal("500"))
    nom_q = NominatedQuantity(unit="MWh", contracted_quantity=Decimal("1000"), minimum_quantity=Decimal("800"), maximum_quantity=Decimal("1200"))
    met_q = MeteredQuantity(unit="MMBtu", contracted_quantity=Decimal("5000"))
    frm_q = FormulaQuantity(formula_id="F.LOAD", unit="tonne", required_inputs=("days",))
    cnt_q = ContingentQuantity(base_quantity=FixedQuantity(quantity_per_lot=Decimal("100"), unit="tonne"), condition_id="triggered", unit="tonne")
    unl_q = UnlimitedQuantity(unit="MWh")

    for unresolved in (var_q, nom_q, met_q, frm_q, cnt_q, unl_q):
        with pytest.raises(ValueError):
            resolve_contract_quantity(unresolved)

    # Bound inspection & explicit resolution
    assert get_minimum_quantity(nom_q).amount == Decimal("800")  # type: ignore[union-attr]
    assert get_maximum_quantity(nom_q).amount == Decimal("1200")  # type: ignore[union-attr]
    assert get_nominal_quantity(nom_q).amount == Decimal("1000")  # type: ignore[union-attr]
    q_ctx = InstrumentQuantityContext(nominated_quantity=Decimal("950"))
    assert resolve_contract_quantity(nom_q, context=q_ctx).amount == Decimal("950")
    with pytest.raises(ValueError, match="exceeds contractual maximum"):
        resolve_contract_quantity(nom_q, inputs={"nominated_quantity": Decimal("1500")})

    assert resolve_contract_quantity(var_q, inputs={"quantity": Decimal("250")}).amount == Decimal("250")
    assert resolve_contract_quantity(met_q, inputs={"metered_quantity": Decimal("4920")}).amount == Decimal("4920")
    assert (
        resolve_contract_quantity(
            frm_q,
            inputs={"days": Decimal("10")},
            formula_registry={"F.LOAD": lambda inp, p: inp["days"] * Decimal("50")},
        ).amount
        == Decimal("500")
    )
    assert resolve_contract_quantity(cnt_q, inputs={"triggered": True}).amount == Decimal("100")
    assert resolve_contract_quantity(cnt_q, inputs={"triggered": False}).amount == Decimal("0")
    assert resolve_contract_quantity(unl_q, inputs={"quantity": Decimal("42")}).amount == Decimal("42")

    # Index multiplier & Entitlement
    idx_q = IndexMultiplierQuantity(multiplier=Decimal("100"), currency="USD", contract_count=Decimal("3"))
    assert resolve_contract_quantity(idx_q).amount == Decimal("300")
    ent_q = EntitlementQuantity(count=Decimal("1000"), unit="allowance", underlying_quantity_per_unit=Decimal("1"), underlying_unit="tonne")
    assert resolve_contract_quantity(ent_q).amount == Decimal("1000")

    # Amortising & Accreting ScheduledQuantity
    amort = ScheduledQuantity(
        unit="tonne",
        schedule_kind="amortising",
        schedule=(
            QuantityScheduleEntry(effective_date=date(2027, 1, 1), quantity=Decimal("1000")),
            QuantityScheduleEntry(effective_date=date(2027, 7, 1), quantity=Decimal("500")),
        ),
    )
    assert get_quantity_type(amort) is QuantityModel.AMORTISING
    assert resolve_contract_quantity(amort, inputs={"effective_date": date(2027, 8, 1)}).amount == Decimal("500")
    with pytest.raises(ValueError, match="non-increasing"):
        ScheduledQuantity(
            unit="tonne",
            schedule_kind="amortising",
            schedule=(
                QuantityScheduleEntry(effective_date=date(2027, 1, 1), quantity=Decimal("500")),
                QuantityScheduleEntry(effective_date=date(2027, 7, 1), quantity=Decimal("1000")),
            ),
        )

    # Composite basket quantity with Core Units conversion (1000 kg -> 1 tonne + 2 tonne = 3 tonne)
    comp = CompositeQuantity(
        unit="tonne",
        components=(
            ("C1", FixedQuantity(quantity_per_lot=Decimal("1000"), unit="kg"), Decimal("1")),
            ("C2", FixedQuantity(quantity_per_lot=Decimal("2"), unit="tonne"), Decimal("1")),
        ),
    )
    res_comp = resolve_contract_quantity(comp)
    assert res_comp.amount == Decimal("3")
    assert validate_quantity(comp).is_valid is True

    # Core Units conversion & dimensional validation
    conv = convert_quantity(res_comp, "kg")
    assert conv.amount == Decimal("3000")
    assert validate_quantity_dimensions(res_comp, "kg").is_valid is True
    assert validate_quantity_dimensions(res_comp, "MWh").is_valid is False
