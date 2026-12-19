"""Unit tests for Section 22 — Logistics observables (observables/logistics/)."""

from __future__ import annotations

import importlib
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.logistics import (
    BillOfLadingStatus,
    BunkerConsumptionPhase,
    BunkerFuelGrade,
    CargoMeasurementBasis,
    CustodyTransferBasis,
    DistanceBasis,
    DistanceUnit,
    LaytimeBasis,
    LaytimeExceptionPeriod,
    LogisticsEventKind,
    LogisticsObservation,
    PortCallPhase,
    ShipmentStatus,
    TransportCostCategory,
    TransportMode,
    VesselClass,
    VoyageDurationBasis,
    WaitingReason,
    aggregate_transport_costs,
    compute_arrival_delay_hours,
    compute_bunker_consumption_variance,
    compute_discharge_duration_hours,
    compute_fuel_intensity_per_distance,
    compute_laytime_outcome,
    compute_loading_duration_hours,
    compute_net_laytime_used_hours,
    compute_port_turnaround_hours,
    compute_voyage_duration,
    compute_waiting_time_hours,
    convert_voyage_distance,
    create_bill_of_lading_observation,
    create_bunker_consumption_observation,
    create_cargo_observation,
    create_custody_transfer_observation,
    create_laytime_observation,
    create_port_call_observation,
    create_route_observation,
    create_shipment_observation,
    create_terminal_event,
    create_transport_cost_observation,
    create_vessel_observation,
    create_voyage_distance_observation,
    create_voyage_duration_observation,
    create_waiting_time_observation,
    reconcile_cargo_outturn,
    record_arrival,
    record_departure,
    record_discharge_commencement,
    record_discharge_completion,
    record_loading_commencement,
    record_loading_completion,
    validate_bill_of_lading_vs_cargo,
    validate_laytime_consistency,
    validate_shipment_chronology,
)


def _utc(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=timezone.utc)


def test_all_twenty_one_logistics_modules_importable() -> None:
    modules = (
        "types",
        "shipment",
        "cargo",
        "vessel",
        "route",
        "loading",
        "discharge",
        "port",
        "terminal",
        "arrival",
        "departure",
        "laytime",
        "waiting_time",
        "voyage_duration",
        "distance",
        "transport_cost",
        "bunker_consumption",
        "bill_of_lading",
        "custody_transfer",
        "validation",
    )
    base = "commodex.instruments.observables.logistics"
    pkg = importlib.import_module(base)
    assert hasattr(pkg, "ShipmentObservation")
    for mod in modules:
        imported = importlib.import_module(f"{base}.{mod}")
        assert imported is not None


def test_full_physical_cargo_voyage_lifecycle_and_chronology_validation() -> None:
    sid = "SHIP-CRUDE-2026-001"
    shipment = create_shipment_observation(
        sid,
        commodity="crude_oil",
        transport_mode=TransportMode.MARITIME,
        shipment_status=ShipmentStatus.DELIVERED,
        origin_location="LOAD_PORT_A",
        destination_location="DISCH_PORT_B",
        vessel_reference="VESSEL-001",
        route_reference="ROUTE-A-B",
        cargo_references=("CARGO-LOAD-1", "CARGO-OUT-1"),
        incoterm_reference="CFR",
        laycan_start=date(2026, 6, 1),
        laycan_end=date(2026, 6, 3),
    )
    assert shipment.shipment_status is ShipmentStatus.DELIVERED

    vessel = create_vessel_observation(
        "VESSEL-001",
        vessel_name="MT EXAMPLE CARRIER",
        vessel_class=VesselClass.AFRAMAX,
        imo_number="IMO0000001",
        deadweight=Decimal("105000"),
        deadweight_unit="t",
        shipment_id=sid,
    )
    route = create_route_observation(
        "ROUTE-A-B",
        origin_location="LOAD_PORT_A",
        destination_location="DISCH_PORT_B",
        route_code="EX-TD-1",
        canal_passages=("CANAL_X",),
        shipment_id=sid,
    )
    assert vessel.vessel_class is VesselClass.AFRAMAX
    assert route.canal_passages == ("CANAL_X",)

    # Base observation & port / terminal records
    base_obs = LogisticsObservation(
        observation_id="OBS-1",
        shipment_id=sid,
        event_kind=LogisticsEventKind.NOR_TENDERED,
        event_timestamp=_utc(2026, 6, 1, 6, 0),
    )
    assert base_obs.event_kind is LogisticsEventKind.NOR_TENDERED

    port_call = create_port_call_observation(
        "PC-1",
        shipment_id=sid,
        port_id="LOAD_PORT_A",
        phase=PortCallPhase.BERTHED,
        arrival_at=_utc(2026, 6, 1, 6, 0),
        departed_at=_utc(2026, 6, 3, 6, 0),
    )
    term_evt = create_terminal_event(
        "TE-1",
        shipment_id=sid,
        terminal_id="TERM-JETTY-2",
        event_timestamp=_utc(2026, 6, 1, 11, 30),
        event_label="hoses_connected",
    )
    assert port_call.phase is PortCallPhase.BERTHED
    assert term_evt.event_label == "hoses_connected"

    # Arrival, loading, B/L, custody transfer, departure
    load_arr = record_arrival(
        "ARR-LOAD",
        shipment_id=sid,
        location_id="LOAD_PORT_A",
        arrived_at=_utc(2026, 6, 1, 8, 0),
        scheduled_eta=_utc(2026, 6, 1, 6, 0),
    )
    assert compute_arrival_delay_hours(load_arr) == Decimal("2")

    load_start = record_loading_commencement(
        "LOAD-START",
        shipment_id=sid,
        port_id="LOAD_PORT_A",
        commenced_at=_utc(2026, 6, 1, 12, 0),
    )
    assert load_start.commenced_at == _utc(2026, 6, 1, 12, 0)

    loading = record_loading_completion(
        "LOAD-1",
        shipment_id=sid,
        port_id="LOAD_PORT_A",
        commenced_at=_utc(2026, 6, 1, 12, 0),
        completed_at=_utc(2026, 6, 2, 18, 0),
        loaded_quantity=Decimal("700000"),
        unit="bbl",
    )
    assert compute_loading_duration_hours(loading) == Decimal("30")

    bol = create_bill_of_lading_observation(
        "BOL-1",
        bol_number="BL-2026-0001",
        shipment_id=sid,
        bol_date=date(2026, 6, 2),
        commodity="crude_oil",
        quantity=Decimal("700000"),
        unit="bbl",
        load_port_id="LOAD_PORT_A",
        discharge_port_id="DISCH_PORT_B",
        bol_status=BillOfLadingStatus.CLEAN,
    )
    custody = create_custody_transfer_observation(
        "CUST-1",
        shipment_id=sid,
        transfer_timestamp=_utc(2026, 6, 2, 18, 0),
        location_id="LOAD_PORT_A",
        commodity="crude_oil",
        quantity=Decimal("700000"),
        unit="bbl",
        basis=CustodyTransferBasis.SHIP_FLANGE,
        bol_reference="BOL-1",
    )
    assert custody.basis is CustodyTransferBasis.SHIP_FLANGE

    dep = record_departure(
        "DEP-LOAD",
        shipment_id=sid,
        location_id="LOAD_PORT_A",
        departed_at=_utc(2026, 6, 3, 2, 0),
    )
    assert compute_port_turnaround_hours(load_arr, dep) == Decimal("42")

    # Voyage & discharge
    disch_arr = record_arrival(
        "ARR-DISCH",
        shipment_id=sid,
        location_id="DISCH_PORT_B",
        arrived_at=_utc(2026, 6, 13, 2, 0),
        is_discharge_port=True,
    )
    voyage_dur = compute_voyage_duration(dep, disch_arr, duration_id="VD-1")
    assert voyage_dur.duration_hours == Decimal("240")
    assert voyage_dur.duration_days == Decimal("10")

    disch_start = record_discharge_commencement(
        "DISCH-START",
        shipment_id=sid,
        port_id="DISCH_PORT_B",
        commenced_at=_utc(2026, 6, 13, 14, 0),
    )
    assert disch_start.commenced_at == _utc(2026, 6, 13, 14, 0)

    discharge = record_discharge_completion(
        "DISCH-1",
        shipment_id=sid,
        port_id="DISCH_PORT_B",
        commenced_at=_utc(2026, 6, 13, 14, 0),
        completed_at=_utc(2026, 6, 15, 2, 0),
        discharged_quantity=Decimal("698600"),
        unit="bbl",
    )
    assert compute_discharge_duration_hours(discharge) == Decimal("36")

    # Chronology validation passes for valid sequence
    valid_res = validate_shipment_chronology(
        loading_arrival=load_arr,
        loading=loading,
        departure=dep,
        discharge_arrival=disch_arr,
        discharge=discharge,
        bol=bol,
    )
    assert valid_res.is_valid

    # Out-of-order discharge arrival before departure is flagged
    bad_arr = record_arrival(
        "ARR-BAD",
        shipment_id=sid,
        location_id="DISCH_PORT_B",
        arrived_at=_utc(2026, 6, 2, 0, 0),
    )
    bad_res = validate_shipment_chronology(departure=dep, discharge_arrival=bad_arr)
    assert not bad_res.is_valid
    assert "DISCHARGE_ARRIVAL_BEFORE_DEPARTURE" in bad_res.error_codes

    # Cargo outturn reconciliation reports transit loss without overwriting observations
    loaded_cargo = create_cargo_observation(
        "CARGO-LOAD-1",
        shipment_id=sid,
        commodity="crude_oil",
        quantity=Decimal("700000"),
        unit="bbl",
        measurement_basis=CargoMeasurementBasis.BILL_OF_LADING,
    )
    outturn_cargo = create_cargo_observation(
        "CARGO-OUT-1",
        shipment_id=sid,
        commodity="crude_oil",
        quantity=Decimal("698600"),
        unit="bbl",
        measurement_basis=CargoMeasurementBasis.OUTTURN,
    )
    recon = reconcile_cargo_outturn(loaded_cargo, outturn_cargo, tolerance_pct=Decimal("0.5"))
    assert recon.variance == Decimal("-1400")
    assert recon.variance_pct == Decimal("-0.2")
    assert recon.within_tolerance is True
    assert loaded_cargo.quantity == Decimal("700000")
    assert outturn_cargo.quantity == Decimal("698600")
    assert validate_bill_of_lading_vs_cargo(bol, loaded_cargo).is_valid


def test_laytime_waiting_distance_costs_bunker_and_strict_guards() -> None:
    sid = "SHIP-LNG-2026-002"

    # Waiting time
    wait = create_waiting_time_observation(
        "WAIT-1",
        shipment_id=sid,
        location_id="PORT_B",
        started_at=_utc(2026, 7, 1, 0, 0),
        ended_at=_utc(2026, 7, 1, 12, 30),
        reason=WaitingReason.BERTH_CONGESTION,
    )
    assert wait.waiting_hours == Decimal("12.5")
    assert compute_waiting_time_hours(_utc(2026, 7, 1, 0, 0), _utc(2026, 7, 1, 12, 30)) == Decimal("12.5")

    # Laytime with weather exception -> demurrage calculation
    weather_exc = LaytimeExceptionPeriod(
        start_at=_utc(2026, 7, 2, 0, 0),
        end_at=_utc(2026, 7, 2, 6, 0),
        reason="heavy_swell",
    )
    net_used = compute_net_laytime_used_hours(
        _utc(2026, 7, 1, 0, 0),
        _utc(2026, 7, 5, 0, 0),
        exceptions=(weather_exc,),
    )
    assert net_used == Decimal("90")  # 96h gross - 6h weather

    lt_demurrage = create_laytime_observation(
        "LT-1",
        shipment_id=sid,
        port_id="PORT_B",
        laytime_used_hours=net_used,
        laytime_allowed_hours=Decimal("72"),
        laytime_basis=LaytimeBasis.WWD,
        commenced_at=_utc(2026, 7, 1, 0, 0),
        completed_at=_utc(2026, 7, 5, 0, 0),
        exceptions=(weather_exc,),
    )
    assert validate_laytime_consistency(lt_demurrage).is_valid
    outcome = compute_laytime_outcome(lt_demurrage)
    assert outcome.demurrage_hours == Decimal("18")
    assert outcome.despatch_hours == Decimal("0")
    assert outcome.excluded_hours == Decimal("6")

    # Despatch case (used < allowed)
    lt_despatch = create_laytime_observation(
        "LT-2",
        shipment_id=sid,
        port_id="PORT_A",
        laytime_used_hours=Decimal("48"),
        laytime_allowed_hours=Decimal("72"),
    )
    desp_outcome = compute_laytime_outcome(lt_despatch)
    assert desp_outcome.demurrage_hours == Decimal("0")
    assert desp_outcome.despatch_hours == Decimal("24")

    # Distance exact conversion (1 nm = 1.852 km) & voyage duration direct constructor
    dist = create_voyage_distance_observation(
        "DIST-1",
        shipment_id=sid,
        distance=Decimal("1000"),
        unit=DistanceUnit.NAUTICAL_MILE,
        basis=DistanceBasis.ACTUAL_STEAMED,
    )
    assert convert_voyage_distance(dist, DistanceUnit.KILOMETRE) == Decimal("1852")

    dur = create_voyage_duration_observation(
        "DUR-1",
        shipment_id=sid,
        duration_hours=Decimal("72"),
        basis=VoyageDurationBasis.PORT_TO_PORT,
    )
    assert dur.duration_days == Decimal("3")

    # Bunker consumption variance and fuel intensity
    bunker = create_bunker_consumption_observation(
        "BNK-1",
        shipment_id=sid,
        fuel_grade=BunkerFuelGrade.VLSFO,
        quantity=Decimal("250"),
        unit="t",
        phase=BunkerConsumptionPhase.LADEN_STEAMING,
        warranted_quantity=Decimal("240"),
    )
    assert compute_bunker_consumption_variance(bunker) == Decimal("10")
    assert compute_fuel_intensity_per_distance(bunker, dist) == Decimal("0.25")

    # Transport costs aggregation guards against currency or rate-basis mixing
    c1 = create_transport_cost_observation(
        "COST-1",
        shipment_id=sid,
        category=TransportCostCategory.FREIGHT,
        amount=Decimal("1200000"),
        currency="USD",
    )
    c2 = create_transport_cost_observation(
        "COST-2",
        shipment_id=sid,
        category=TransportCostCategory.DEMURRAGE,
        amount=Decimal("45000"),
        currency="USD",
    )
    c_despatch = create_transport_cost_observation(
        "COST-3",
        shipment_id=sid,
        category=TransportCostCategory.DESPATCH,
        amount=Decimal("-15000"),
        currency="USD",
    )
    assert aggregate_transport_costs((c1, c2, c_despatch)) == Decimal("1230000")

    c_eur = create_transport_cost_observation(
        "COST-EUR",
        shipment_id=sid,
        category=TransportCostCategory.PORT_CHARGES,
        amount=Decimal("12000"),
        currency="EUR",
    )
    with pytest.raises(ValueError, match="Currency mismatch"):
        aggregate_transport_costs((c1, c_eur))

    # Rejects floats and naive datetimes
    with pytest.raises(TypeError, match="float"):
        create_voyage_distance_observation("DIST-BAD", shipment_id=sid, distance=100.5)  # type: ignore[arg-type]
    with pytest.raises((TypeError, ValueError)):
        record_arrival("ARR-NAIVE", shipment_id=sid, location_id="P", arrived_at=datetime(2026, 6, 1, 8, 0))
