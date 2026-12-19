"""Tests for Section 17 continuous commodity flow observables (`commodex.instruments.observables.flows`)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import importlib
from zoneinfo import ZoneInfo

import pytest

from commodex.instruments.observables.flows import (
    FlowCommodityKind,
    FlowDirection,
    FlowMeasurementType,
    FlowObservationRegistry,
    GapTreatmentPolicy,
    ImbalanceConvention,
    aggregate_interval_quantities,
    compute_flow_imbalance,
    create_confirmed_flow,
    create_cumulative_meter_reading,
    create_export_flow,
    create_flow_allocation,
    create_flow_imbalance,
    create_flow_nomination,
    create_gas_day_quantity,
    create_gas_flow,
    create_import_flow,
    create_injection_flow,
    create_instantaneous_flow_rate,
    create_interval_average_flow_rate,
    create_interval_quantity,
    create_oil_flow,
    create_pipeline_flow,
    create_power_flow,
    create_terminal_flow,
    create_withdrawal_flow,
    derive_interval_flows_from_meter_readings,
    detect_interval_anomalies,
    integrate_interval_rates,
    power_rate_to_interval_energy,
    reconcile_flow_stages,
    record_meter_reset,
    validate_flow_series,
)
from commodex.instruments.observables.types import ObservationWindow

FLOW_MODULES = (
    "__init__",
    "base",
    "types",
    "flow_rate",
    "gas_flow",
    "oil_flow",
    "power_flow",
    "pipeline_flow",
    "terminal_flow",
    "import_flow",
    "export_flow",
    "injection",
    "withdrawal",
    "nominations",
    "allocations",
    "imbalance",
    "interval_energy",
    "cumulative_meter",
    "meter_resets",
    "flow_reconciliation",
    "validation",
)


def test_all_twenty_one_flow_modules_importable() -> None:
    for mod in FLOW_MODULES:
        target = (
            "commodex.instruments.observables.flows"
            if mod == "__init__"
            else f"commodex.instruments.observables.flows.{mod}"
        )
        assert importlib.import_module(target) is not None


def test_dst_23_24_25_hour_power_integration_and_dimensional_rate_vs_quantity_guard() -> None:
    tz = ZoneInfo("Europe/Berlin")

    # 2027-03-28 spring forward in Europe/Berlin -> 23 elapsed hours
    spring_start = datetime(2027, 3, 28, 0, 0, tzinfo=tz)
    spring_end = datetime(2027, 3, 29, 0, 0, tzinfo=tz)
    e_23 = power_rate_to_interval_energy("PWR.DST.SPRING", average_power_mw=Decimal("100"), start=spring_start, end=spring_end)
    assert e_23.value == Decimal("2300") and e_23.unit == "MWh"

    # Normal day -> 24 elapsed hours
    norm_start = datetime(2027, 6, 1, 0, 0, tzinfo=tz)
    norm_end = datetime(2027, 6, 2, 0, 0, tzinfo=tz)
    e_24 = power_rate_to_interval_energy("PWR.NORM", average_power_mw=Decimal("100"), start=norm_start, end=norm_end)
    assert e_24.value == Decimal("2400") and e_24.unit == "MWh"

    # 2027-10-31 fall back in Europe/Berlin -> 25 elapsed hours
    fall_start = datetime(2027, 10, 31, 0, 0, tzinfo=tz)
    fall_end = datetime(2027, 11, 1, 0, 0, tzinfo=tz)
    e_25 = power_rate_to_interval_energy("PWR.DST.FALL", average_power_mw=Decimal("100"), start=fall_start, end=fall_end)
    assert e_25.value == Decimal("2500") and e_25.unit == "MWh"

    # Core Units conversion inside power_rate_to_interval_energy (2400 MWh = 2.4 GWh)
    e_gwh = power_rate_to_interval_energy(
        "PWR.GWH", average_power_mw=Decimal("100"), start=norm_start, end=norm_end, target_energy_unit="GWh"
    )
    assert e_gwh.value == Decimal("2.4") and e_gwh.unit == "GWh"

    # Q = sum_i R_i * Delta_t_i across interval-average rates
    h1 = create_interval_average_flow_rate(
        "PWR.H1",
        value=Decimal("80"),
        unit="MW",
        interval=ObservationWindow(
            start=datetime(2027, 6, 1, 0, 0, tzinfo=timezone.utc),
            end=datetime(2027, 6, 1, 1, 0, tzinfo=timezone.utc),
        ),
        commodity_kind=FlowCommodityKind.POWER,
    )
    h2 = create_interval_average_flow_rate(
        "PWR.H2",
        value=Decimal("120"),
        unit="MW",
        interval=ObservationWindow(
            start=datetime(2027, 6, 1, 1, 0, tzinfo=timezone.utc),
            end=datetime(2027, 6, 1, 2, 0, tzinfo=timezone.utc),
        ),
        commodity_kind=FlowCommodityKind.POWER,
    )
    integrated = integrate_interval_rates((h1, h2), flow_id="PWR.TOTAL")
    assert integrated.value == Decimal("200") and integrated.unit == "MWh"
    assert integrated.measurement_type is FlowMeasurementType.INTERVAL_QUANTITY

    # Dimensionally blocks integrating instantaneous rate or summing raw rates as quantities
    inst = create_instantaneous_flow_rate(
        "PWR.INST", value=Decimal("95"), unit="MW", observed_at=datetime(2027, 6, 1, 0, 30, tzinfo=timezone.utc)
    )
    with pytest.raises(ValueError, match="dimensionally distinct"):
        integrate_interval_rates((inst,), flow_id="BAD")
    with pytest.raises(ValueError, match="cannot sum raw flow rates"):
        aggregate_interval_quantities((h1, h2), flow_id="BAD_SUM")


def test_gaps_duplicates_overlaps_incomplete_intervals_and_no_silent_zero_flow() -> None:
    t0 = datetime(2027, 6, 1, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2027, 6, 1, 1, 0, tzinfo=timezone.utc)
    t2 = datetime(2027, 6, 1, 2, 0, tzinfo=timezone.utc)
    t3 = datetime(2027, 6, 1, 3, 0, tzinfo=timezone.utc)

    q1 = create_interval_quantity("Q1", value=Decimal("100"), unit="MWh", interval=ObservationWindow(start=t0, end=t1))
    q3 = create_interval_quantity("Q3", value=Decimal("120"), unit="MWh", interval=ObservationWindow(start=t2, end=t3))

    # Gap [t1, t2) detected and NEVER silently treated as zero flow by default
    anomalies = detect_interval_anomalies((q1, q3))
    assert len(anomalies.gaps) == 1
    assert anomalies.gaps[0] == ObservationWindow(start=t1, end=t2)
    assert validate_flow_series((q1, q3)).is_valid is False

    with pytest.raises(ValueError, match="refusing to treat gaps as zero flow"):
        aggregate_interval_quantities((q1, q3), flow_id="SUM.GAP")

    # Explicitly authorised zero-flow gap policy permits aggregation and marks is_complete_interval=False
    auth_sum = aggregate_interval_quantities(
        (q1, q3), flow_id="SUM.AUTH", gap_policy=GapTreatmentPolicy.AUTHORISED_ZERO_FLOW
    )
    assert auth_sum.value == Decimal("220")
    assert auth_sum.is_complete_interval is False

    # Duplicates, overlaps, and incomplete intervals detected cleanly
    dup_q1 = create_interval_quantity("Q1.DUP", value=Decimal("100"), unit="MWh", interval=ObservationWindow(start=t0, end=t1))
    overlap = create_interval_quantity(
        "Q.OVL",
        value=Decimal("50"),
        unit="MWh",
        interval=ObservationWindow(
            start=datetime(2027, 6, 1, 0, 30, tzinfo=timezone.utc),
            end=datetime(2027, 6, 1, 1, 30, tzinfo=timezone.utc),
        ),
        is_complete_interval=False,
    )
    bad_anomalies = detect_interval_anomalies((q1, dup_q1, overlap))
    assert len(bad_anomalies.duplicate_intervals) == 1
    assert len(bad_anomalies.overlapping_pairs) == 1
    assert bad_anomalies.incomplete_indices == (2,)
    bad_val = validate_flow_series((q1, dup_q1, overlap))
    assert set(bad_val.error_codes) >= {
        "DUPLICATE_FLOW_INTERVALS",
        "OVERLAPPING_FLOW_INTERVALS",
        "INCOMPLETE_FLOW_INTERVAL",
    }


def test_cumulative_meters_rollovers_resets_domain_flows_and_reconciliation() -> None:
    t0 = datetime(2027, 6, 1, 6, 0, tzinfo=timezone.utc)
    t1 = datetime(2027, 6, 2, 6, 0, tzinfo=timezone.utc)
    t2 = datetime(2027, 6, 3, 6, 0, tzinfo=timezone.utc)

    # Counter rollover at 100000: 99500 -> 1200 => throughput = (100000 - 99500) + 1200 = 1700
    r0 = create_cumulative_meter_reading("MTR-01", reading_at=t0, reading_value=Decimal("99500"), unit="m^3", rollover_limit=Decimal("100000"))
    r1 = create_cumulative_meter_reading("MTR-01", reading_at=t1, reading_value=Decimal("1200"), unit="m^3", rollover_limit=Decimal("100000"))
    # Manual meter reset between t1 and t2: pre_reset=2000, post_reset=0, final=500 => (2000-1200) + (500-0) = 1300
    r2 = create_cumulative_meter_reading("MTR-01", reading_at=t2, reading_value=Decimal("500"), unit="m^3", rollover_limit=Decimal("100000"))
    reset_ev = record_meter_reset(
        "MTR-01",
        reset_at=datetime(2027, 6, 2, 18, 0, tzinfo=timezone.utc),
        pre_reset_reading=Decimal("2000"),
        post_reset_reading=Decimal("0"),
        unit="m^3",
        reason="Meter maintenance zeroing",
    )

    flows = derive_interval_flows_from_meter_readings(
        (r0, r1, r2),
        flow_id_prefix="GAS.MTR",
        reset_events=(reset_ev,),
        commodity_kind=FlowCommodityKind.NATURAL_GAS,
    )
    assert [f.value for f in flows] == [Decimal("1700"), Decimal("1300")]

    # Domain flow constructors & reconciliation
    gd = date(2027, 6, 1)
    nom = create_flow_nomination("NOM.1", value=Decimal("1000"), unit="MWh", gas_day=gd)
    conf = create_confirmed_flow("CONF.1", value=Decimal("980"), unit="MWh", gas_day=gd)
    met = create_gas_flow("MET.1", value=Decimal("960"), unit="MWh", gas_day=gd)
    alloc = create_flow_allocation("ALLOC.1", value=Decimal("950"), unit="MWh", gas_day=gd)

    imb = compute_flow_imbalance(alloc, nom, flow_id="IMB.1", convention=ImbalanceConvention.ALLOCATION_MINUS_NOMINATION)
    assert imb.value == Decimal("-50") and imb.measurement_type is FlowMeasurementType.IMBALANCE

    rec = reconcile_flow_stages(unit="MWh", nominated=nom, confirmed=conf, metered=met, allocated=alloc)
    assert rec.metered_vs_confirmed_delta == Decimal("-20")
    assert rec.allocated_vs_nominated_imbalance == Decimal("-50")
    assert rec.allocated_vs_metered_delta == Decimal("-10")

    # Verify remaining constructors and registry
    assert create_gas_day_quantity("GD.1", gas_day=gd, value=Decimal("5000")).measurement_type is FlowMeasurementType.DAILY_QUANTITY
    assert create_oil_flow("OIL.1", value=Decimal("10000")).commodity_kind is FlowCommodityKind.CRUDE_OIL
    assert create_power_flow("PWR.1", value=Decimal("50")).commodity_kind is FlowCommodityKind.POWER
    assert create_pipeline_flow("PIPE.1", pipeline_id="PIPE_A", value=Decimal("500"), unit="MWh").facility_id == "PIPE_A"
    assert create_terminal_flow("TERM.1", terminal_id="LNG_TERM", value=Decimal("1200"), unit="MWh").facility_id == "LNG_TERM"
    assert create_import_flow("IMP.1", value=Decimal("300"), unit="MWh").direction is FlowDirection.IMPORT
    assert create_export_flow("EXP.1", value=Decimal("200"), unit="MWh").direction is FlowDirection.EXPORT
    assert create_injection_flow("INJ.1", facility_id="STOR_1", value=Decimal("400"), unit="MWh").direction is FlowDirection.INJECTION
    assert create_withdrawal_flow("WDR.1", facility_id="STOR_1", value=Decimal("150"), unit="MWh").direction is FlowDirection.WITHDRAWAL
    assert create_flow_imbalance("IMB.OBS", value=Decimal("-10"), unit="MWh").measurement_type is FlowMeasurementType.IMBALANCE

    reg = FlowObservationRegistry()
    reg.add(nom)
    reg.add(alloc)
    assert len(reg.list_flows(gas_day=gd, measurement_type=FlowMeasurementType.ALLOCATION)) == 1
