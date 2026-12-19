"""Unit tests for Section 23 — Freight Payoffs (payoffs/freight/)."""

from __future__ import annotations

import importlib
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.logistics.laytime import (
    LaytimeExceptionPeriod,
    create_laytime_observation,
)
from commodex.instruments.observables.logistics.types import (
    BunkerFuelGrade,
    LaytimeBasis,
    WaitingReason,
)
from commodex.instruments.payoffs.context import PayoffContext
from commodex.instruments.payoffs.enums import EvaluationMode, EvaluationStatus, PayoffRight
from commodex.instruments.payoffs.freight import (
    BunkerAdjustmentMode,
    BunkerAdjustmentPayoff,
    CargoShortfallPayoff,
    DeadfreightPayoff,
    DemurrageEscalationTier,
    DemurragePayoff,
    DespatchBasis,
    DespatchPayoff,
    FreightDelayPayoff,
    FreightForwardAgreementPayoff,
    FreightOptionPayoff,
    FreightQuantityBasis,
    FreightRouteSpreadPayoff,
    FreightSwapPayoff,
    FreightSwapPeriodSpec,
    LaytimePortSpec,
    LaytimeTimeUnit,
    OffHirePeriod,
    TimeCharterPayoff,
    TransitAllowanceMode,
    VoyageCharterPayoff,
    VoyageFreightBasis,
    WorldscaleFreightPayoff,
    WorldscaleRateSpec,
    evaluate_laytime_port,
    evaluate_laytime_ports,
    validate_freight_payoff,
)

UTC = timezone.utc


def _ctx(values: dict[str, object]) -> PayoffContext:
    return PayoffContext(
        evaluation_mode=EvaluationMode.SCENARIO,
        effective_at=datetime(2026, 8, 1, 12, 0, tzinfo=UTC),
        knowledge_time=datetime(2026, 8, 1, 12, 0, tzinfo=UTC),
        hypothetical_observations=values,
    )


@pytest.mark.parametrize(
    "module_name",
    [
        "commodex.instruments.payoffs.freight",
        "commodex.instruments.payoffs.freight.base",
        "commodex.instruments.payoffs.freight.ffa",
        "commodex.instruments.payoffs.freight.freight_swap",
        "commodex.instruments.payoffs.freight.freight_option",
        "commodex.instruments.payoffs.freight.route_spread",
        "commodex.instruments.payoffs.freight.time_charter",
        "commodex.instruments.payoffs.freight.voyage_charter",
        "commodex.instruments.payoffs.freight.bunker_adjustment",
        "commodex.instruments.payoffs.freight.worldscale",
        "commodex.instruments.payoffs.freight.laytime",
        "commodex.instruments.payoffs.freight.demurrage",
        "commodex.instruments.payoffs.freight.despatch",
        "commodex.instruments.payoffs.freight.deadfreight",
        "commodex.instruments.payoffs.freight.delay",
        "commodex.instruments.payoffs.freight.cargo_shortfall",
        "commodex.instruments.payoffs.freight.validation",
    ],
)
def test_all_17_freight_modules_importable(module_name: str) -> None:
    assert importlib.import_module(module_name) is not None


def test_ffa_freight_swap_freight_option_and_route_spread() -> None:
    # Daily charter-rate FFA: Pi = N_days * (R_bar - K) = 30 * ((22000+24000+26000)/3 - 20000) = 30 * 4000 = 120,000 USD
    ffa = FreightForwardAgreementPayoff(
        payoff_id="fr.ffa.c5tc",
        currency="USD",
        quantity_basis=FreightQuantityBasis.DAYS,
        quantity_unit="day",
        route_code="C5TC",
        route_rate_keys=("C5TC_D1", "C5TC_D2", "C5TC_D3"),
        agreed_rate=Decimal("20000"),
        contract_quantity=Decimal("30"),
    )
    res_full = ffa.evaluate(
        _ctx({"C5TC_D1": Decimal("22000"), "C5TC_D2": Decimal("24000"), "C5TC_D3": Decimal("26000")})
    )
    assert res_full.status is EvaluationStatus.COMPLETE
    assert res_full.value == Decimal("120000")
    assert validate_freight_payoff(ffa).is_valid

    # Partial fixing returns PARTIAL with missing keys
    res_part = ffa.evaluate(_ctx({"C5TC_D1": Decimal("22000")}))
    assert res_part.status is EvaluationStatus.PARTIAL
    assert res_part.unresolved_requirements == ("C5TC_D2", "C5TC_D3")

    # Multi-period Freight Swap: M1 = 30*(25000-20000) = +150,000; M2 = 31*(19000-20000) = -31,000 => +119,000
    swap = FreightSwapPayoff(
        payoff_id="fr.swap.q3",
        currency="USD",
        periods=(
            FreightSwapPeriodSpec(
                period_id="M1", fixed_rate=Decimal("20000"), quantity=Decimal("30"), reference_rate_key="R_M1"
            ),
            FreightSwapPeriodSpec(
                period_id="M2", fixed_rate=Decimal("20000"), quantity=Decimal("31"), reference_rate_key="R_M2"
            ),
        ),
    )
    swap_res = swap.evaluate(_ctx({"R_M1": Decimal("25000"), "R_M2": Decimal("19000")}))
    assert swap_res.status is EvaluationStatus.COMPLETE
    assert swap_res.value == Decimal("119000")
    assert len(swap_res.component_results) == 2

    # Freight Option (call with cap): 30 * min(max(26000 - 21000, 0), 4000) = 120,000
    opt = FreightOptionPayoff(
        payoff_id="fr.opt.call",
        currency="USD",
        option_type=PayoffRight.CALL,
        strike_rate=Decimal("21000"),
        reference_rate_key="R_AVG",
        contract_quantity=Decimal("30"),
        payoff_cap_per_unit=Decimal("4000"),
    )
    assert opt.evaluate(_ctx({"R_AVG": Decimal("26000")})).value == Decimal("120000")
    assert opt.evaluate(_ctx({"R_AVG": Decimal("18000")})).value == Decimal("0")

    # Route spread (linear & option) + incompatibility guard
    spread = FreightRouteSpreadPayoff(
        payoff_id="fr.spread.c3_c5",
        currency="USD",
        quantity_basis=FreightQuantityBasis.TONNES,
        quantity_unit="t",
        long_route_rate_key="C3",
        short_route_rate_key="C5",
        strike_spread=Decimal("10"),
        contract_quantity=Decimal("100000"),
    )
    # 100,000 * (25 - 12 - 10) = 300,000 USD
    assert spread.evaluate(_ctx({"C3": Decimal("25"), "C5": Decimal("12")})).value == Decimal("300000")

    with pytest.raises(ValueError, match="Incompatible freight route bases"):
        FreightRouteSpreadPayoff(
            payoff_id="fr.spread.bad",
            currency="USD",
            long_route_rate_key="C5TC",
            short_route_rate_key="C3",
            long_route_basis=FreightQuantityBasis.DAYS,
            short_route_basis=FreightQuantityBasis.TONNES,
        )


def test_time_charter_voyage_charter_worldscale_and_bunker_adjustment() -> None:
    # Time charter: 10.5 days gross minus 1.5 days off-hire = 9 days * 25,000 * (1 - 0.0375) + 50,000 ballast bonus
    # 9 * 25000 = 225,000; * 0.9625 = 216,562.50 + 50,000 = 266,562.50
    tc = TimeCharterPayoff(
        payoff_id="fr.tc.cape",
        currency="USD",
        daily_hire_rate=Decimal("25000"),
        delivery_at=datetime(2026, 8, 1, 0, 0, tzinfo=UTC),
        redelivery_at=datetime(2026, 8, 11, 12, 0, tzinfo=UTC),
        off_hire_periods=(
            OffHirePeriod(
                start_at=datetime(2026, 8, 5, 0, 0, tzinfo=UTC),
                end_at=datetime(2026, 8, 6, 12, 0, tzinfo=UTC),
                reason="main engine repair",
            ),
        ),
        address_commission_rate=Decimal("0.0375"),
        ballast_bonus=Decimal("50000"),
    )
    tc_res = tc.evaluate(_ctx({}))
    assert tc_res.status is EvaluationStatus.COMPLETE
    assert tc_res.quantity == Decimal("9")
    assert tc_res.value == Decimal("266562.5000")

    # Worldscale tanker freight with 50% overage above 270,000 t minimum + flat_rate_differential
    # Flat = 20 USD/t, WS = 60 -> unit WS rate = 12 USD/t; cargo = 280,000 t:
    # Base 270,000 * 12 = 3,240,000; Overage 10,000 * 12 * 0.5 = 60,000; Diff 280,000 * 0.50 = 140,000 => 3,440,000
    ws_spec = WorldscaleRateSpec(
        flat_rate=Decimal("20"),
        worldscale_points_key="TD3C_WS",
        flat_rate_differential=Decimal("0.50"),
        minimum_cargo_quantity=Decimal("270000"),
        overage_rate_fraction=Decimal("0.50"),
    )
    ws_payoff = WorldscaleFreightPayoff(
        payoff_id="fr.ws.vlcc",
        currency="USD",
        worldscale_spec=ws_spec,
        cargo_quantity=Decimal("280000"),
    )
    assert ws_payoff.evaluate(_ctx({"TD3C_WS": Decimal("60")})).value == Decimal("3440000.00")

    # Voyage charter (per-tonne with min cargo floor + canal tolls; and lumpsum)
    vc = VoyageCharterPayoff(
        payoff_id="fr.vc.bulk",
        currency="USD",
        voyage_basis=VoyageFreightBasis.PER_TONNE,
        cargo_quantity_key="Q_CARGO",
        minimum_cargo_quantity=Decimal("50000"),
        freight_rate=Decimal("30"),
        address_commission_rate=Decimal("0.025"),
        canal_tolls=Decimal("100000"),
    )
    # Cargo 45,000 -> floored to 50,000 * 30 = 1,500,000 * 0.975 = 1,462,500 + 100,000 = 1,562,500
    assert vc.evaluate(_ctx({"Q_CARGO": Decimal("45000")})).value == Decimal("1562500.000")

    vc_ls = VoyageCharterPayoff(
        payoff_id="fr.vc.lumpsum",
        currency="USD",
        quantity_basis=FreightQuantityBasis.CARGO_LUMPSUM,
        quantity_unit="lumpsum",
        voyage_basis=VoyageFreightBasis.LUMPSUM,
        lumpsum_amount=Decimal("950000"),
        extra_port_charges=Decimal("25000"),
    )
    assert vc_ls.evaluate(_ctx({})).value == Decimal("975000")

    # Bunker adjustment (BAF) with deadband and surcharge_only option
    baf = BunkerAdjustmentPayoff(
        payoff_id="fr.baf",
        currency="USD",
        adjustment_mode=BunkerAdjustmentMode.CONSUMPTION_BASED,
        fuel_grade=BunkerFuelGrade.VLSFO,
        bunker_price_key="VLSFO_PX",
        base_bunker_price=Decimal("600"),
        quantity=Decimal("500"),
        deadband=Decimal("10"),
        surcharge_only=True,
    )
    assert baf.evaluate(_ctx({"VLSFO_PX": Decimal("608")})).value == Decimal("0")  # Within deadband
    assert baf.evaluate(_ctx({"VLSFO_PX": Decimal("650")})).value == Decimal("25000")  # 500 * 50
    assert baf.evaluate(_ctx({"VLSFO_PX": Decimal("520")})).value == Decimal("0")  # Surcharge only


def test_laytime_once_on_demurrage_reversibility_demurrage_and_despatch() -> None:
    # Reject raw voyage elapsed time that is not chargeable laytime
    with pytest.raises(ValueError, match="raw elapsed voyage time"):
        LaytimePortSpec(
            port_id="ROTTERDAM",
            allowed_laytime=Decimal("72"),
            counted_laytime=Decimal("120"),
            is_chargeable_laytime=False,
        )

    # Operational counting with NOR + 6h turn-time, pre-demurrage weather exception (excluded),
    # and post-demurrage weekend exception (IGNORED under "once on demurrage, always on demurrage")
    # NOR tendered Day 1 00:00 + 6h turn time => laytime commences Day 1 06:00.
    # Completed Day 6 06:00 => gross window = 120 hours; allowed = 72 hours.
    # Exception 1 (pre-demurrage): Day 2 06:00 - Day 2 18:00 (12h weather) -> excluded!
    #   Cumulative counted reaches 72h at Day 1 06:00 + 72h + 12h = Day 4 18:00.
    # Exception 2 (post-demurrage): Day 5 06:00 - Day 5 18:00 (12h Sunday) -> IGNORED once on demurrage!
    # Net counted = 120 - 12 = 108h => demurrage = 108 - 72 = 36h = 1.5 days.
    port_ood = LaytimePortSpec(
        port_id="LOAD_PORT",
        allowed_laytime=Decimal("72"),
        time_unit=LaytimeTimeUnit.HOURS,
        laytime_basis=LaytimeBasis.WWD,
        nor_tendered_at=datetime(2026, 8, 1, 0, 0, tzinfo=UTC),
        notice_time_hours=Decimal("6"),
        completed_at=datetime(2026, 8, 6, 6, 0, tzinfo=UTC),
        exceptions=(
            LaytimeExceptionPeriod(
                start_at=datetime(2026, 8, 2, 6, 0, tzinfo=UTC),
                end_at=datetime(2026, 8, 2, 18, 0, tzinfo=UTC),
                reason="rain",
            ),
            LaytimeExceptionPeriod(
                start_at=datetime(2026, 8, 5, 6, 0, tzinfo=UTC),
                end_at=datetime(2026, 8, 5, 18, 0, tzinfo=UTC),
                reason="sunday_post_demurrage",
            ),
        ),
        once_on_demurrage_always_on_demurrage=True,
    )
    ev_ood = evaluate_laytime_port(port_ood)
    assert ev_ood.excluded_hours == Decimal("12")
    assert ev_ood.ignored_post_demurrage_exception_hours == Decimal("12")
    assert ev_ood.counted_hours == Decimal("108")
    assert ev_ood.demurrage_hours == Decimal("36")
    assert ev_ood.demurrage_duration(LaytimeTimeUnit.DAYS) == Decimal("1.5")

    # Demurrage payoff: 1.5 days * 40,000 USD/day = 60,000 USD
    # With escalation tier: after 1.0 day, rate jumps to 1.5x => 1.0*40,000 + 0.5*60,000 = 70,000 USD
    dem_flat = DemurragePayoff(
        payoff_id="fr.dem.flat",
        currency="USD",
        demurrage_rate=Decimal("40000"),
        rate_time_unit=LaytimeTimeUnit.DAYS,
        laytime_ports=(port_ood,),
    )
    assert dem_flat.evaluate(_ctx({})).value == Decimal("60000.0")

    dem_tiered = DemurragePayoff(
        payoff_id="fr.dem.tiered",
        currency="USD",
        demurrage_rate=Decimal("40000"),
        rate_time_unit=LaytimeTimeUnit.DAYS,
        laytime_ports=(port_ood,),
        escalation_tiers=(DemurrageEscalationTier(from_duration=Decimal("1"), rate_multiplier=Decimal("1.5")),),
    )
    assert dem_tiered.evaluate(_ctx({})).value == Decimal("70000.00")

    # Reversible vs non-reversible two-port laytime:
    # Load port: allowed 72h, used 48h (saved 24h)
    # Discharge port: allowed 72h, used 108h (excess 36h)
    p_load = LaytimePortSpec(port_id="LOAD", allowed_laytime=Decimal("72"), counted_laytime=Decimal("48"))
    p_disch = LaytimePortSpec(port_id="DISCH", allowed_laytime=Decimal("72"), counted_laytime=Decimal("108"))
    ev_rev = evaluate_laytime_ports((p_load, p_disch), reversible=True)
    assert ev_rev.demurrage_hours == Decimal("12")  # (48+108) - 144 = 12h
    assert ev_rev.despatch_working_hours == Decimal("0")

    ev_nonrev = evaluate_laytime_ports((p_load, p_disch), reversible=False)
    assert ev_nonrev.demurrage_hours == Decimal("36")
    assert ev_nonrev.despatch_working_hours == Decimal("24")

    # Direct integration with LaytimeObservation from observables/logistics/laytime.py
    obs = create_laytime_observation(
        "LT-1",
        shipment_id="SHIP-1",
        port_id="FUJAIRAH",
        laytime_used_hours=Decimal("96"),
        laytime_allowed_hours=Decimal("72"),
    )
    dem_obs = DemurragePayoff(
        payoff_id="fr.dem.obs",
        currency="USD",
        demurrage_rate=Decimal("30000"),
        rate_time_unit=LaytimeTimeUnit.DAYS,
        laytime_observation_key="LT_OBS",
    )
    # 24h = 1 day * 30,000 = 30,000 USD
    assert dem_obs.evaluate(_ctx({"LT_OBS": obs})).value == Decimal("30000")

    # Despatch: WTS vs ATS (with half-demurrage rate = 15,000 USD/day) and free_despatch
    p_fast = LaytimePortSpec(
        port_id="FAST_PORT",
        allowed_laytime=Decimal("72"),
        counted_laytime=Decimal("48"),  # 24h WTS saved
        all_time_saved_excluded_hours=Decimal("12"),  # +12h weekend saved => 36h ATS
    )
    desp_wts = DespatchPayoff(
        payoff_id="fr.desp.wts",
        currency="USD",
        despatch_basis=DespatchBasis.WORKING_TIME_SAVED,
        demurrage_rate=Decimal("30000"),  # Default 0.5x => 15,000 USD/day
        laytime_ports=(p_fast,),
    )
    assert desp_wts.evaluate(_ctx({})).value == Decimal("15000.0")  # 1.0 day * 15,000

    desp_ats = DespatchPayoff(
        payoff_id="fr.desp.ats",
        currency="USD",
        despatch_basis=DespatchBasis.ALL_TIME_SAVED,
        demurrage_rate=Decimal("30000"),
        laytime_ports=(p_fast,),
    )
    assert desp_ats.evaluate(_ctx({})).value == Decimal("22500.00")  # 1.5 days * 15,000

    desp_free = DespatchPayoff(payoff_id="fr.desp.free", currency="USD", free_despatch=True)
    assert desp_free.evaluate(_ctx({})).value == Decimal("0")


def test_deadfreight_delay_and_cargo_shortfall() -> None:
    # Deadfreight: min 50,000 t, loaded 44,000 t => 6,000 t * (30 - 4 saved expenses) = 156,000 USD
    df = DeadfreightPayoff(
        payoff_id="fr.deadfreight",
        currency="USD",
        minimum_cargo_quantity=Decimal("50000"),
        loaded_cargo_quantity_key="Q_LOADED",
        freight_rate=Decimal("30"),
        saved_expenses_per_unit=Decimal("4"),
    )
    assert df.evaluate(_ctx({"Q_LOADED": Decimal("44000")})).value == Decimal("156000")
    assert df.evaluate(_ctx({"Q_LOADED": Decimal("52000")})).value == Decimal("0")

    # Delay/detention: 36h waiting for orders, 12h franchise => 24h (1 day) * 25,000 + 20 t bunker * 600 = 37,000 USD
    delay = FreightDelayPayoff(
        payoff_id="fr.delay",
        currency="USD",
        delay_reason=WaitingReason.CHARTERER_ORDERS,
        delay_duration_key="DELAY_HRS",
        delay_duration_unit=LaytimeTimeUnit.HOURS,
        delay_rate=Decimal("25000"),
        rate_time_unit=LaytimeTimeUnit.DAYS,
        franchise_duration=Decimal("12"),
        extra_bunker_quantity_key="Q_BUNK",
        bunker_price_key="P_BUNK",
    )
    assert (
        delay.evaluate(_ctx({"DELAY_HRS": Decimal("36"), "Q_BUNK": Decimal("20"), "P_BUNK": Decimal("600")})).value
        == Decimal("37000")
    )

    # Cargo shortfall: BoL = 100,000 t, outturn = 99,200 t (shortage 800 t), 0.5% allowance = 500 t, price 700 USD/t
    # DEDUCTIBLE: claimable = 800 - 500 = 300 t * 700 = 210,000 USD
    cs_ded = CargoShortfallPayoff(
        payoff_id="fr.shortfall.ded",
        currency="USD",
        bill_of_lading_quantity_key="Q_BOL",
        outturn_quantity_key="Q_OUT",
        fixed_cargo_price=Decimal("700"),
        transit_loss_allowance_fraction=Decimal("0.005"),
        allowance_mode=TransitAllowanceMode.DEDUCTIBLE,
    )
    assert cs_ded.evaluate(_ctx({"Q_BOL": Decimal("100000"), "Q_OUT": Decimal("99200")})).value == Decimal("210000.000")

    # FRANCHISE: shortage 800 > 500 => full 800 t * 700 = 560,000 USD; if shortage 400 <= 500 => 0 USD
    cs_fran = CargoShortfallPayoff(
        payoff_id="fr.shortfall.fran",
        currency="USD",
        bill_of_lading_quantity_key="Q_BOL",
        outturn_quantity_key="Q_OUT",
        fixed_cargo_price=Decimal("700"),
        transit_loss_allowance_fraction=Decimal("0.005"),
        allowance_mode=TransitAllowanceMode.FRANCHISE,
    )
    assert cs_fran.evaluate(_ctx({"Q_BOL": Decimal("100000"), "Q_OUT": Decimal("99200")})).value == Decimal("560000")
    assert cs_fran.evaluate(_ctx({"Q_BOL": Decimal("100000"), "Q_OUT": Decimal("99600")})).value == Decimal("0")
    assert validate_freight_payoff(cs_fran).is_valid
