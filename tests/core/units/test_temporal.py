"""Time-dependent conversion schedules and historical as-of assay lookup contracts."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal as D
import pytest

import commodex.core.units as u
from commodex.core.units.advanced import (
    DEFAULT_HISTORICAL_ASSAY_CATALOG,
    HistoricalAssayCatalog,
    HistoricalAssayEntry,
    TemporalConversionSchedule,
    TimedConversionEntry,
    convert_at,
    historical_assay,
)


def test_temporal_step_and_linear_schedules_and_convert_at():
    step_sched = TemporalConversionSchedule(
        (
            TimedConversionEntry("2024-01-01", "2024-06-30", D("7.33"), source="H1"),
            TimedConversionEntry(date(2024, 7, 1), None, D("7.45"), source="H2"),
        ),
        source_unit="metric_ton",
        target_unit="bbl",
        mode="step",
    )
    assert len(step_sched.entries) == 2
    assert step_sched.resolve(as_of="2024-03-15") == D("7.33")
    assert step_sched.resolve(as_of=datetime(2024, 8, 1, 12, 0)) == D("7.45")

    q_h1 = convert_at(u.Q_(D(10), "metric_ton"), "bbl", schedule=step_sched, as_of="2024-05-01")
    q_h2 = convert_at(u.Q_(D(10), "metric_ton"), "bbl", schedule=step_sched, as_of="2024-09-01")
    assert q_h1.magnitude == D("73.30")
    assert q_h2.magnitude == D("74.50")

    # Schedule without explicit schedule.target_unit
    direct_sched = TemporalConversionSchedule((TimedConversionEntry("2024-01-01", None, 2.5),))
    assert convert_at(u.Q_(4.0, "kg"), "lb", schedule=direct_sched, as_of="2024-02-01").magnitude == pytest.approx(10.0)

    # Linear interpolation across a gap between entries
    lin_sched = TemporalConversionSchedule(
        (
            TimedConversionEntry("2024-01-01", "2024-01-10", D("10")),
            TimedConversionEntry("2024-01-20", "2024-01-31", D("20")),
        ),
        mode="linear",
    )
    assert lin_sched.resolve(as_of="2024-01-15") == D("15")


def test_temporal_assay_schedule_and_validation_errors():
    assay_sched = TemporalConversionSchedule(
        (
            TimedConversionEntry("2020-01-01", "2022-12-31", u.CrudeAssay.brent()),
            TimedConversionEntry("2023-01-01", None, u.CrudeAssay.wti()),
        )
    )
    mt_2021 = convert_at(u.Q_(D(1000), "bbl"), "metric_ton", schedule=assay_sched, as_of="2021-06-01")
    mt_2024 = convert_at(u.Q_(D(1000), "bbl"), "metric_ton", schedule=assay_sched, as_of="2024-06-01")
    assert mt_2021.magnitude != mt_2024.magnitude

    with pytest.raises(u.MissingReferenceConditionsError):
        assay_sched.resolve(as_of=None)
    with pytest.raises(u.MissingReferenceConditionsError):
        assay_sched.resolve(as_of="2015-01-01")
    with pytest.raises(TypeError):
        assay_sched.resolve(as_of=20240101)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        TimedConversionEntry("2024-05-01", "2024-01-01", D(1))
    with pytest.raises(TypeError):
        TimedConversionEntry("2024-01-01", None, True)
    with pytest.raises(ValueError):
        TimedConversionEntry("2024-01-01", None, -1.0)
    with pytest.raises(ValueError):
        TimedConversionEntry("2024-01-01", None, D("-2"))
    with pytest.raises(ValueError):
        TemporalConversionSchedule(())
    with pytest.raises(ValueError):
        TemporalConversionSchedule((TimedConversionEntry("2024-01-01", None, D(1)),), mode="cubic")
    with pytest.raises(TypeError):
        TemporalConversionSchedule((TimedConversionEntry("2024-01-01", None, u.CrudeAssay.brent()),), mode="linear")
    with pytest.raises(ValueError, match="Overlapping"):
        TemporalConversionSchedule((
            TimedConversionEntry("2024-01-01", "2024-06-30", D(1)),
            TimedConversionEntry("2024-06-01", "2024-12-31", D(2)),
        ))
    with pytest.raises(TypeError):
        convert_at(u.Q_(1, "kg"), "g", schedule="bad", as_of="2024-01-01")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        convert_at(100, "g", schedule=TemporalConversionSchedule((TimedConversionEntry("2024-01-01", None, D(1)),)), as_of="2024-01-01")


def test_historical_assay_catalog_vintages_and_overlap_rejection():
    brent_2015 = historical_assay("CrudeAssay.brent", as_of="2015-06-15")
    brent_2020 = historical_assay("CrudeAssay.brent", as_of="2020-06-15T08:30:00")
    brent_2025 = historical_assay("CrudeAssay.brent", as_of=date(2025, 1, 10))
    assert brent_2015.api_gravity == pytest.approx(38.0)
    assert brent_2020.api_gravity == pytest.approx(38.1)
    assert brent_2025 == u.CrudeAssay.brent()
    assert len(DEFAULT_HISTORICAL_ASSAY_CATALOG.vintages("CrudeAssay.brent")) == 3

    cat = HistoricalAssayCatalog()
    cat.register(HistoricalAssayEntry("Field.A", "2020-01-01", "2021-12-31", u.CrudeAssay.brent(), version="v1"))
    with pytest.raises(ValueError, match="Overlapping"):
        cat.register(HistoricalAssayEntry("Field.A", "2021-06-01", None, u.CrudeAssay.wti()))
    with pytest.raises(TypeError):
        cat.register("not_an_entry")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        HistoricalAssayEntry("", "2020-01-01", None, u.CrudeAssay.brent())
    with pytest.raises(ValueError):
        HistoricalAssayEntry("Field.B", "2022-01-01", "2021-01-01", u.CrudeAssay.brent())
    with pytest.raises(KeyError):
        cat.resolve_assay("Missing", as_of="2020-06-01")
    with pytest.raises(KeyError):
        cat.vintages("Missing")
    with pytest.raises(u.MissingReferenceConditionsError):
        cat.resolve_assay("Field.A", as_of="2018-01-01")


def test_contract_period_unit_conversions_and_all_branches():
    from datetime import timedelta, timezone
    from fractions import Fraction
    from types import SimpleNamespace
    from commodex.core.units.advanced import (
        ContractFlowBasis,
        annual_storage_rate_to_cost,
        capacity_rate_to_amount,
        daily_flow_to_volume,
        lot_price_to_amount,
        monthly_quantity_to_total,
        peak_power_intervals_to_value,
        power_to_energy,
        thermal_power_to_energy,
    )

    t0 = datetime(2027, 1, 1, tzinfo=timezone.utc)
    iv1 = SimpleNamespace(start=SimpleNamespace(value=t0), end=SimpleNamespace(value=t0 + timedelta(hours=2)))
    iv2 = SimpleNamespace(start=t0 + timedelta(hours=2), end=t0 + timedelta(hours=5))
    sched_iv = SimpleNamespace(intervals=(iv1, iv2), delivery_days=2, charging_months=D("1"))
    sched_callable = SimpleNamespace(delivery_hours=lambda: 10, delivery_days=1, charging_months=D("1.5"))

    # _dec / _pos_dec / extractors errors and edge types
    assert power_to_energy(Fraction(1, 2), hours=4).to("MWh").magnitude == pytest.approx(2.0)
    assert power_to_energy(D(10), sched_callable).to("MWh").magnitude == D("100")
    assert power_to_energy(D(10), sched_iv).to("MWh").magnitude == D("50")
    with pytest.raises(ValueError):
        power_to_energy(True, hours=1)
    with pytest.raises(ValueError):
        power_to_energy(None, hours=1)
    with pytest.raises(u.MissingReferenceConditionsError):
        power_to_energy(10, object(), mw_profile=[1])
    with pytest.raises(ValueError):
        power_to_energy(D("NaN"), hours=1)
    with pytest.raises(ValueError):
        power_to_energy(float("inf"), hours=1)
    with pytest.raises(TypeError):
        power_to_energy(object(), hours=1)
    with pytest.raises(u.MissingReferenceConditionsError):
        power_to_energy(10)
    with pytest.raises(TypeError):
        power_to_energy(10, object())
    with pytest.raises(u.MissingReferenceConditionsError):
        power_to_energy(10, mw_profile=[1, 2])
    with pytest.raises(ValueError):
        power_to_energy(10, SimpleNamespace(intervals=()), mw_profile=[])
    with pytest.raises(ValueError):
        power_to_energy(10, sched_iv, mw_profile=[1])

    # Variable MW profile (both Quantity with Decimal and scalar float/int)
    var_dec = power_to_energy(None, sched_iv, mw_profile=[u.Q_(D(10), "MW"), 20])
    assert var_dec.to("MWh").magnitude == D("80")
    var_flt = power_to_energy(None, sched_iv, mw_profile=[u.Q_(10.0, "MW"), 20.0])
    assert var_flt.to("MWh").magnitude == pytest.approx(80.0)

    # Thermal power -> thermal and electrical (Decimal & float, error branches)
    th_dec = thermal_power_to_energy(u.Q_(D(20), "MW"), hours=D(5))
    assert th_dec.to_electrical(efficiency="0.5").to("MWh").magnitude == D("50")
    th_flt = thermal_power_to_energy(u.Q_(20.0, "MW"), hours=5.0)
    assert th_flt.to_electrical(efficiency=0.5).to("MWh").magnitude == pytest.approx(50.0)
    el_direct_dec = thermal_power_to_energy(u.Q_(D(10), "MW"), sched_iv, mwth_profile=[D(10), D(10)], target_output="electrical", efficiency="0.4")
    assert el_direct_dec.is_thermal is False and el_direct_dec.quantity.to("MWh").magnitude == D("20")
    el_direct_flt = thermal_power_to_energy(u.Q_(10.0, "MW"), hours=5.0, target_output="electrical", efficiency=0.4)
    assert el_direct_flt.is_thermal is False and el_direct_flt.quantity.to("MWh").magnitude == pytest.approx(20.0)
    with pytest.raises(ValueError):
        thermal_power_to_energy(u.Q_(10, "MW"), hours=5, target_output="steam")
    with pytest.raises(u.UnsupportedConversionError):
        thermal_power_to_energy(u.Q_(10, "MW"), hours=5, target_output="electrical")
    with pytest.raises(ValueError):
        th_dec.to_electrical(efficiency="0")
    with pytest.raises(ValueError):
        th_dec.to_electrical(efficiency="1.5")

    # Daily flow vs fixed daily allocation (with/without inverse time unit, Decimal/float, target_unit, errors)
    with pytest.raises(TypeError):
        daily_flow_to_volume(1000, delivery_days=1, flow_basis=ContractFlowBasis.FIXED_DAILY_ALLOCATION)
    with pytest.raises(u.MissingReferenceConditionsError):
        daily_flow_to_volume(u.Q_(100, "bbl/d"), flow_basis=ContractFlowBasis.FIXED_DAILY_ALLOCATION)
    with pytest.raises(TypeError):
        daily_flow_to_volume(u.Q_(100, "bbl/d"), object(), flow_basis=ContractFlowBasis.FIXED_DAILY_ALLOCATION)
    assert daily_flow_to_volume(u.Q_(D(1000), "therm"), delivery_days=D(2), flow_basis=ContractFlowBasis.FIXED_DAILY_ALLOCATION, target_unit="therm").magnitude == D("2000")
    assert daily_flow_to_volume(u.Q_(1000.0, "therm/day"), delivery_days=2, flow_basis=ContractFlowBasis.FIXED_DAILY_ALLOCATION).magnitude == pytest.approx(2000.0)
    assert float(daily_flow_to_volume(u.Q_(D(1000), "therm/day"), elapsed_hours=D(25), flow_basis=ContractFlowBasis.CONSTANT_FLOW_RATE, target_unit="therm").magnitude) == pytest.approx(1000.0 * 25.0 / 24.0)
    assert daily_flow_to_volume(u.Q_(D(1000), "therm"), elapsed_hours=D(25), flow_basis=ContractFlowBasis.CONSTANT_FLOW_RATE).magnitude == D("1000") * D(25) / D(24)
    assert daily_flow_to_volume(u.Q_(1000.0, "therm"), elapsed_hours=25.0, flow_basis=ContractFlowBasis.CONSTANT_FLOW_RATE).magnitude == pytest.approx(1000.0 * 25.0 / 24.0)

    # Monthly quantity
    with pytest.raises(ValueError):
        monthly_quantity_to_total(u.Q_(100, "t"), months=1, partial_month_rule="bad")
    with pytest.raises(TypeError):
        monthly_quantity_to_total(100, months=1)
    with pytest.raises(u.MissingReferenceConditionsError):
        monthly_quantity_to_total(u.Q_(100, "t"))
    with pytest.raises(TypeError):
        monthly_quantity_to_total(u.Q_(100, "t"), object())
    assert monthly_quantity_to_total(u.Q_(D(100), "t/month"), months=D(2), target_unit="t").magnitude == D("200")
    with pytest.raises(u.UnsupportedConversionError):
        monthly_quantity_to_total(u.Q_(100, "t"), sched_callable, partial_month_rule="reject")
    assert monthly_quantity_to_total(u.Q_(D(100), "t"), sched_callable, partial_month_rule="full_month").magnitude == D("200")
    assert monthly_quantity_to_total(u.Q_(100.0, "t"), months=1.5, partial_month_rule="prorate").magnitude == pytest.approx(150.0)

    # Capacity rate
    with pytest.raises(ValueError):
        capacity_rate_to_amount(100, 10, months=1, partial_month_rule="bad")
    with pytest.raises(u.UnsupportedConversionError):
        capacity_rate_to_amount(100, 10, schedule=sched_callable, partial_month_rule="reject")
    assert capacity_rate_to_amount(D(100), 10, months=D("1.5"), partial_month_rule="full_month") == D("2000")
    assert capacity_rate_to_amount(D(100), 10, months=D("1.5"), partial_month_rule="prorate") == D("1500")
    assert capacity_rate_to_amount(u.Q_(D(4000), "USD/MW/month"), 50, months=D(2)).magnitude == D("400000")
    assert capacity_rate_to_amount(u.Q_(4000.0, "USD/MW/month"), u.Q_(50.0, "MW"), months=2.0).magnitude == pytest.approx(400000.0)

    # Lot price
    lot_q = lot_price_to_amount(u.Q_(D(50), "USD"), D(4), contract_size_per_lot=25)
    assert lot_q.total_amount.magnitude == D("200") and lot_q.contract_notional.magnitude == pytest.approx(100.0)
    lot_flt = lot_price_to_amount(u.Q_(50.0, "USD"), 4, contract_size_per_lot=u.Q_(D(25), "t"))
    assert lot_flt.total_amount.magnitude == pytest.approx(200.0) and lot_flt.contract_notional.magnitude == D("100")
    lot_no_size = lot_price_to_amount("10.5", 2)
    assert lot_no_size.total_amount == D("21.0") and lot_no_size.contract_notional is None

    # Annual storage rate
    with pytest.raises(ValueError):
        annual_storage_rate_to_cost(100, charging_days=10, billing_basis="invalid")
    with pytest.raises(u.MissingReferenceConditionsError):
        annual_storage_rate_to_cost(100, charging_days=10, billing_basis="per_unit_capacity")
    with pytest.raises(ValueError):
        annual_storage_rate_to_cost(100, charging_days=10, day_count_basis="30/360")
    with pytest.raises(ValueError):
        annual_storage_rate_to_cost(100, charging_days=10, day_count_basis=-365)
    assert annual_storage_rate_to_cost(D(1000), year_fraction=D("0.25")) == D("250")
    assert annual_storage_rate_to_cost(D(360), charging_days=90, day_count_basis="ACTUAL/360") == D("90")
    assert annual_storage_rate_to_cost(u.Q_(D(365), "USD"), charging_days=100, day_count_basis="ACT/365", contracted_capacity=u.Q_(D(10), "t"), billing_basis="per_unit_capacity").magnitude == D("1000")
    assert annual_storage_rate_to_cost(u.Q_(365.0, "USD"), charging_days=100, day_count_basis=365, contracted_capacity=10.0, billing_basis="per_unit_capacity").magnitude == pytest.approx(1000.0)

    # Peak power intervals
    with pytest.raises(ValueError):
        peak_power_intervals_to_value([], [], 10)
    with pytest.raises(ValueError):
        peak_power_intervals_to_value([iv1, iv2], [10], 50)
    with pytest.raises(ValueError):
        peak_power_intervals_to_value([iv1, iv2], [10, 10], [50])
    pk_qty = peak_power_intervals_to_value(
        [iv1, iv2],
        [u.Q_(D(10), "MW"), u.Q_(10.0, "MW")],
        [u.Q_(D(50), "USD"), u.Q_(60.0, "USD")],
    )
    assert float(pk_qty.total_energy.to("MWh").magnitude) == pytest.approx(50.0)
    assert float(pk_qty.total_value.magnitude) == pytest.approx(2800.0)
    pk_dec = peak_power_intervals_to_value(sched_iv, D(10), D(50))
    assert pk_dec.total_value == D("2500")
