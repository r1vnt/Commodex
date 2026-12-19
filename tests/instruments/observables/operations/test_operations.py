"""Unit tests for Section 23 — Operational observables (observables/operations/)."""

from __future__ import annotations

import importlib
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.operations import (
    BalancingDirection,
    CurtailmentReason,
    DispatchDirection,
    FacilityKind,
    ForceMajeureClaimStatus,
    InterruptionKind,
    MaintenanceKind,
    OperatingState,
    OperationalConstraintKind,
    OperationalObservation,
    OperationalOutageKind,
    RampDirection,
    ServiceMetricKind,
    compute_availability_factor,
    compute_curtailed_quantity,
    compute_downtime_hours,
    compute_efficiency_from_io,
    compute_equivalent_operating_hours,
    compute_interruption_duration_hours,
    compute_maintenance_duration_hours,
    compute_outage_duration_hours,
    compute_ramp_duration_minutes,
    create_actual_dispatch,
    create_availability_observation,
    create_balancing_action,
    create_curtailment_observation,
    create_dispatch_instruction,
    create_downtime_observation,
    create_efficiency_observation,
    create_interruption_observation,
    create_maintenance_observation,
    create_operating_hours_observation,
    create_operating_status_observation,
    create_operational_constraint,
    create_operational_outage,
    create_ramp_rate_observation,
    create_service_performance_observation,
    evaluate_service_level,
    is_contractually_established_force_majeure,
    reconcile_dispatch_compliance,
    validate_availability_consistency,
    validate_curtailment_consistency,
    validate_dispatch_against_constraints,
    validate_force_majeure_separation,
)
from commodex.instruments.observables.types import ObservationWindow


def _utc(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=timezone.utc)


def test_all_seventeen_operations_modules_importable() -> None:
    modules = (
        "types",
        "availability",
        "downtime",
        "maintenance",
        "outage",
        "interruption",
        "operating_hours",
        "operating_status",
        "dispatch",
        "ramp_rate",
        "efficiency",
        "operational_constraints",
        "balancing",
        "curtailment",
        "service_performance",
        "validation",
    )
    base = "commodex.instruments.observables.operations"
    pkg = importlib.import_module(base)
    assert hasattr(pkg, "OperationalOutageObservation")
    for mod in modules:
        imported = importlib.import_module(f"{base}.{mod}")
        assert imported is not None


def test_outage_never_automatically_equated_with_legal_force_majeure() -> None:
    # A forced outage observation defaults to NOT_DETERMINED and is NOT legal force majeure
    forced_outage = create_operational_outage(
        "OUT-1",
        facility_id="CCGT-PLANT-1",
        started_at=_utc(2026, 8, 1, 6, 0),
        ended_at=_utc(2026, 8, 1, 18, 0),
        outage_kind=OperationalOutageKind.FORCED,
        unavailable_capacity=Decimal("400"),
        capacity_unit="MW",
        cause_code="TURBINE_TRIP",
    )
    assert forced_outage.force_majeure_status is ForceMajeureClaimStatus.NOT_DETERMINED
    assert not is_contractually_established_force_majeure(forced_outage)
    assert compute_outage_duration_hours(forced_outage) == Decimal("12")

    # Operator claim alone emits a warning and is STILL not established force majeure
    claimed = create_operational_outage(
        "OUT-2",
        facility_id="LNG-TERM-1",
        started_at=_utc(2026, 8, 2, 0, 0),
        outage_kind=OperationalOutageKind.AMBIENT_OR_EXTERNAL,
        force_majeure_status=ForceMajeureClaimStatus.CLAIMED_BY_OPERATOR,
    )
    assert not is_contractually_established_force_majeure(claimed)
    assert compute_outage_duration_hours(claimed, as_of=_utc(2026, 8, 2, 10, 0)) == Decimal("10")
    fm_check = validate_force_majeure_separation(claimed)
    assert fm_check.is_valid
    assert "FORCE_MAJEURE_UNVERIFIED_CLAIM" in fm_check.warning_codes

    # Marking CONTRACTUALLY_DETERMINED without an explicit determination reference is rejected
    with pytest.raises(ValueError, match="contractual_determination_reference"):
        create_operational_outage(
            "OUT-BAD",
            facility_id="LNG-TERM-1",
            started_at=_utc(2026, 8, 2, 0, 0),
            force_majeure_status=ForceMajeureClaimStatus.CONTRACTUALLY_DETERMINED,
        )

    # With an explicit contractual determination reference, it is established
    established = create_operational_outage(
        "OUT-3",
        facility_id="LNG-TERM-1",
        started_at=_utc(2026, 8, 2, 0, 0),
        ended_at=_utc(2026, 8, 5, 0, 0),
        force_majeure_status=ForceMajeureClaimStatus.CONTRACTUALLY_DETERMINED,
        contractual_determination_reference="FM-NOTICE-ACK-2026-009",
    )
    assert is_contractually_established_force_majeure(established)
    assert validate_force_majeure_separation(established).is_valid


def test_all_operational_observables_dispatch_curtailment_constraints_and_sla() -> None:
    window = ObservationWindow(start=_utc(2026, 9, 1, 10, 0), end=_utc(2026, 9, 1, 11, 0))

    # Base observation, operating status, operating hours, availability
    base_op = OperationalObservation(
        observation_id="OP-BASE-1",
        facility_id="CCGT-1",
        facility_kind=FacilityKind.POWER_PLANT,
        interval=window,
    )
    assert base_op.facility_kind is FacilityKind.POWER_PLANT

    status = create_operating_status_observation(
        "STAT-1",
        facility_id="CCGT-1",
        operating_state=OperatingState.ONLINE,
        observed_at=_utc(2026, 9, 1, 10, 0),
        previous_state=OperatingState.STARTING_UP,
    )
    assert status.is_operating is True

    op_hrs = create_operating_hours_observation(
        "HRS-1",
        facility_id="CCGT-1",
        fired_or_running_hours=Decimal("500"),
        standby_hours=Decimal("100"),
        starts_count=10,
        trips_count=1,
    )
    assert compute_equivalent_operating_hours(op_hrs, hours_per_start=Decimal("20"), hours_per_trip=Decimal("50")) == Decimal("750")

    avail_factor = compute_availability_factor(Decimal("450"), Decimal("500"))
    assert avail_factor == Decimal("0.9")
    avail = create_availability_observation(
        "AVAIL-1",
        facility_id="CCGT-1",
        availability_factor=avail_factor,
        available_capacity=Decimal("450"),
        reference_capacity=Decimal("500"),
        capacity_unit="MW",
        available_hours=Decimal("648"),
        period_hours=Decimal("720"),
    )
    assert validate_availability_consistency(avail).is_valid

    # Downtime, maintenance, interruption, efficiency, ramp rate
    dt = create_downtime_observation(
        "DT-1",
        facility_id="CCGT-1",
        started_at=_utc(2026, 9, 2, 0, 0),
        ended_at=_utc(2026, 9, 2, 6, 30),
        is_planned=False,
    )
    assert dt.downtime_hours == Decimal("6.5")
    assert compute_downtime_hours(_utc(2026, 9, 2, 0, 0), _utc(2026, 9, 2, 6, 30)) == Decimal("6.5")

    maint = create_maintenance_observation(
        "MAINT-1",
        facility_id="GAS-STOR-1",
        started_at=_utc(2026, 9, 10, 0, 0),
        ended_at=_utc(2026, 9, 12, 0, 0),
        maintenance_kind=MaintenanceKind.TURNAROUND,
        unavailable_capacity=Decimal("50000"),
        capacity_unit="MWh/d",
    )
    assert compute_maintenance_duration_hours(maint) == Decimal("48")

    intr = create_interruption_observation(
        "INTR-1",
        facility_id="PIPE-A",
        started_at=_utc(2026, 9, 3, 4, 0),
        ended_at=_utc(2026, 9, 3, 10, 0),
        interruption_kind=InterruptionKind.INTERRUPTIBLE_CURTAILMENT,
        interrupted_quantity=Decimal("10000"),
        unit="MMBtu",
    )
    assert compute_interruption_duration_hours(intr) == Decimal("6")

    eff_ratio = compute_efficiency_from_io(Decimal("55"), Decimal("100"))
    eff = create_efficiency_observation(
        "EFF-1",
        facility_id="CCGT-1",
        efficiency_ratio=eff_ratio,
        heat_rate=Decimal("6.2"),
        heat_rate_unit="MMBtu/MWh",
    )
    assert eff.efficiency_ratio == Decimal("0.55")

    ramp = create_ramp_rate_observation(
        "RAMP-1",
        facility_id="CCGT-1",
        ramp_rate=Decimal("10"),
        rate_unit="MW/min",
        direction=RampDirection.RAMP_UP,
        is_technical_limit=True,
    )
    assert compute_ramp_duration_minutes(Decimal("150"), ramp.ramp_rate) == Decimal("15")

    # Dispatch instruction vs actual dispatch + operational constraint check
    instr = create_dispatch_instruction(
        "DI-1",
        facility_id="CCGT-1",
        instructed_value=Decimal("400"),
        unit="MW",
        issued_at=_utc(2026, 9, 1, 9, 30),
        effective_window=window,
        direction=DispatchDirection.GENERATION,
    )
    actual = create_actual_dispatch(
        "AD-1",
        facility_id="CCGT-1",
        actual_value=Decimal("396"),
        unit="MW",
        interval=window,
        direction=DispatchDirection.GENERATION,
        instruction_reference="DI-1",
    )
    comp = reconcile_dispatch_compliance(instr, actual, tolerance=Decimal("5"))
    assert comp.deviation == Decimal("-4")
    assert comp.within_tolerance is True

    min_load = create_operational_constraint(
        "CONS-MIN",
        facility_id="CCGT-1",
        constraint_kind=OperationalConstraintKind.MIN_STABLE_LOAD,
        unit="MW",
        lower_bound=Decimal("200"),
        upper_bound=Decimal("450"),
    )
    assert validate_dispatch_against_constraints(actual, (min_load,)).is_valid

    too_low = create_actual_dispatch(
        "AD-LOW",
        facility_id="CCGT-1",
        actual_value=Decimal("150"),
        unit="MW",
        interval=window,
    )
    breach = validate_dispatch_against_constraints(too_low, (min_load,))
    assert not breach.is_valid
    assert "OPERATIONAL_CONSTRAINT_BREACH" in breach.error_codes

    # Curtailment, balancing action, and service performance SLA
    curt = create_curtailment_observation(
        "CURT-1",
        facility_id="WIND-FARM-1",
        interval=window,
        unit="MWh",
        potential_quantity=Decimal("120"),
        actual_quantity=Decimal("80"),
        reason=CurtailmentReason.GRID_CONGESTION,
        is_compensated=True,
    )
    assert curt.curtailed_quantity == Decimal("40")
    assert compute_curtailed_quantity(Decimal("120"), Decimal("80")) == Decimal("40")
    assert validate_curtailment_consistency(curt).is_valid

    bal = create_balancing_action(
        "BAL-1",
        balancing_zone="ZONE_A",
        commodity="power",
        direction=BalancingDirection.DOWNWARD,
        quantity=Decimal("40"),
        unit="MWh",
        interval=window,
        balancing_price=Decimal("-25"),
        currency="EUR",
    )
    assert bal.balancing_price == Decimal("-25")

    sla = create_service_performance_observation(
        "SLA-1",
        facility_id="PIPE-A",
        metric_kind=ServiceMetricKind.NOMINATION_FULFILMENT,
        observed_value=Decimal("0.975"),
        target_value=Decimal("0.99"),
        unit="ratio",
        higher_is_better=True,
    )
    eval_res = evaluate_service_level(sla)
    assert eval_res.is_compliant is False
    assert eval_res.shortfall == Decimal("0.015")

    # Strict type guards
    with pytest.raises(TypeError, match="float"):
        create_availability_observation("BAD", facility_id="CCGT-1", availability_factor=0.9)  # type: ignore[arg-type]
    with pytest.raises((TypeError, ValueError)):
        create_operating_status_observation(
            "BAD-NAIVE",
            facility_id="CCGT-1",
            operating_state=OperatingState.ONLINE,
            observed_at=datetime(2026, 9, 1, 10, 0),
        )
