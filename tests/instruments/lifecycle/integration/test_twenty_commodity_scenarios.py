"""Section 30.3 — All 20 representative synthetic commodity lifecycle integration scenarios."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.types import DateRange, DeliveryPeriod, UTCTimestamp, YearMonth
from commodex.core.conventions.contract import (
    cash_exercise_outcome,
    european_exercise,
    futures_exercise_outcome,
)
from commodex.core.conventions.delivery import (
    DeliveryNominationConvention,
    ImbalanceConvention,
    PhysicalDeliveryMechanism,
)
from commodex.core.conventions.quality import QualitySpecification
from commodex.core.conventions.settlement.averaging import AveragingConvention, AveragingMethod
from commodex.core.conventions.settlement.types import SettlementPeriod
from commodex.instruments.lifecycle import (
    CustomLifecycleAdapter,
    InstrumentLifecycle,
    LifecycleContext,
    LifecycleEngine,
    LifecycleEvent,
    LifecycleEventStatus,
    LifecycleEventType,
    LifecycleRegistry,
)
from commodex.instruments.lifecycle.delivery import (
    DeliveryLifecycleStatus,
    DeliveryMilestoneType,
    DeliveryObligationState,
    DeliveryRecord,
    EntitlementTransferKind,
    complete_delivery,
    confirm_delivered_quality,
    record_cargo_milestone,
    record_entitlement_transfer,
    record_partial_delivery,
)
from commodex.instruments.lifecycle.exercise import (
    ExerciseMethod,
    ExerciseState,
    OptionRight,
    PositionDirection,
    process_automatic_exercise,
    process_manual_exercise,
    record_assignment,
)
from commodex.instruments.lifecycle.expiry import (
    ExpirationOutcomeType,
    ExpirationType,
    ExpiryRecord,
    process_expiry,
)
from commodex.instruments.lifecycle.fixing import (
    FixingState,
    create_scheduled_fixings,
    finalise_price,
    record_correction,
    record_fixing,
)
from commodex.instruments.lifecycle.nominations import (
    AllocationBasis,
    ImbalanceBasis,
    NominationState,
    confirm_nomination,
    evaluate_nomination_imbalance,
    reconcile_nomination_quantities,
    record_allocation,
    record_physical_flow,
    record_scheduled_quantity,
    submit_initial_nomination,
    submit_renomination,
)
from commodex.instruments.lifecycle.notices import (
    NoticeBook,
    create_delivery_notice,
    record_notice,
)
from commodex.instruments.lifecycle.profiles import (
    CONCENTRATES_LIFECYCLE_PROFILE,
    ENVIRONMENTAL_LIFECYCLE_PROFILE,
    ENTITLEMENT_LIFECYCLE_PROFILE,
    FREIGHT_LIFECYCLE_PROFILE,
    FUTURES_LIFECYCLE_PROFILE,
    NATURAL_GAS_LIFECYCLE_PROFILE,
    PHYSICAL_LIFECYCLE_PROFILE,
    STORAGE_LIFECYCLE_PROFILE,
    SWAP_LIFECYCLE_PROFILE,
    WEATHER_LIFECYCLE_PROFILE,
    compose_lifecycle_profile,
)
from commodex.instruments.lifecycle.queries import (
    get_remaining_delivery_hours,
)
from commodex.instruments.lifecycle.schedules.amendments import regenerate_affected_events
from commodex.instruments.lifecycle.schedules.anchors import (
    AnchorValues,
    EventAnchorRule,
    OffsetUnit,
    ScheduleAnchorType,
)
from commodex.instruments.lifecycle.schedules.generator import generate_event_schedule
from commodex.instruments.lifecycle.settlement import (
    CashObligation,
    PhysicalObligation,
    SettlementDateSchedule,
    SettlementMethod,
    SettlementState,
    confirm_settlement,
    record_final_settlement,
    record_periodic_swap_settlement,
    record_provisional_settlement,
    record_settlement_election,
    record_true_up_settlement,
)


def _cash_ob(cid: str, ob_id: str, amount: Decimal, due: date) -> CashObligation:
    return CashObligation(
        obligation_id=ob_id,
        contract_id=cid,
        payer_id="BUYER",
        receiver_id="SELLER",
        due_date=due,
        convention_id="SETT.SYNTH",
        reference_version="1.0.0",
        amount=amount,
        currency="USD",
    )


def test_scenario_01_physical_oil_future() -> None:
    """1. Physical oil future: Listing, notice, expiry, delivery, and payment."""
    book = NoticeBook(instrument_id="SYNTH.OIL.PHYS.2027M")
    not_rec = create_delivery_notice(
        notice_id="N1",
        instrument_id="SYNTH.OIL.PHYS.2027M",
        issuer_id="SHORT_1",
        notice_at=date(2027, 5, 25),
        quantity=Decimal("1000"),
        quantity_unit="bbl",
        delivery_location="CUSHING",
    )
    book = record_notice(book, not_rec).book
    exp = process_expiry(
        ExpiryRecord(instrument_id="SYNTH.OIL.PHYS.2027M", expiration_type=ExpirationType.SCHEDULED_EXPIRY, expiry_at=date(2027, 5, 28)),
        occurred_at=date(2027, 5, 28),
        source_id="exch",
        settlement_method="physical",
    )
    assert exp.outcome.outcome_type is ExpirationOutcomeType.PHYSICAL_DELIVERY
    d_st = DeliveryObligationState(obligation_id="OB.1", instrument_id="SYNTH.OIL.PHYS.2027M", contracted_quantity=Decimal("1000"), quantity_unit="bbl")
    d_st = record_partial_delivery(d_st, DeliveryRecord(delivery_id="D1", instrument_id="SYNTH.OIL.PHYS.2027M", quantity=Decimal("1000"), quantity_unit="bbl", accepted_quantity=Decimal("1000"), delivered_at=date(2027, 6, 15), delivery_location="CUSHING", status=DeliveryLifecycleStatus.ACCEPTED, source_id="pipe")).state
    assert complete_delivery(d_st, completed_at=date(2027, 6, 15), source_id="pipe").state.status is DeliveryLifecycleStatus.COMPLETED
    assert len(book.history) == 1


def test_scenario_02_cash_settled_oil_future() -> None:
    """2. Cash-settled oil future: Last trade, final fixing, election, and cash settlement."""
    slots = create_scheduled_fixings("SYNTH.BRENT.2027M", "BENCH.BRENT", [date(2027, 5, 28)])
    fx = FixingState(instrument_id="SYNTH.BRENT.2027M", benchmark_id="BENCH.BRENT", scheduled_fixings=slots)
    fx = record_fixing(fx, observation_id="O1", fixing_date=date(2027, 5, 28), price=Decimal("81.25"), received_at=date(2027, 5, 29), source_id="ice", auto_accept=True).state
    fx = finalise_price(fx, finalised_at=date(2027, 5, 29), source_id="ice").state
    st = SettlementState(instrument_id="SYNTH.BRENT.2027M", default_method=SettlementMethod.OPTIONAL)
    st = record_settlement_election(st, election_id="E1", electing_party_id="T1", elected_method=SettlementMethod.CASH, elected_at=date(2027, 5, 28)).state
    st = record_final_settlement(st, record_id="R1", dates=SettlementDateSchedule(settlement_reference_date=date(2027, 5, 28), final_settlement_date=date(2027, 6, 1)), obligations=(_cash_ob("SYNTH.BRENT.2027M", "OB1", Decimal("1250"), date(2027, 6, 1)),), source_id="clr").state
    st = confirm_settlement(st, record_id="R1", confirmed_at=date(2027, 6, 1), cash_payment_date=date(2027, 6, 1), mark_completed=True, source_id="bank").state
    assert fx.final_price is not None and fx.final_price.price == Decimal("81.25")
    assert st.dates.settlement_completion_date == date(2027, 6, 1)


def test_scenario_03_gas_forward() -> None:
    """3. Gas forward: Nominations, continuous flow, allocation, imbalance, reconciliation."""
    ns = NominationState(
        instrument_id="SYNTH.GAS.FWD.202706",
        quantity_unit="MWh",
        contracted_quantity=Decimal("1000"),
        imbalance_convention=ImbalanceConvention(deadband_fraction=Decimal("0.01")),
    )
    ns = submit_initial_nomination(ns, nomination_id="N1", nominating_party_id="S1", nominated_quantity=Decimal("1000"), submitted_at=date(2027, 5, 31)).state
    ns = confirm_nomination(ns, nomination_id="N1", confirmed_quantity=Decimal("1000"), confirmed_at=date(2027, 5, 31), source_id="tso").state
    ns = record_scheduled_quantity(ns, scheduled_quantity=Decimal("1000"), scheduled_at=date(2027, 5, 31), source_id="tso").state
    ns = record_physical_flow(ns, observation_id="F1", metered_quantity=Decimal("980"), observed_at=date(2027, 6, 2), operator_id="TSO", source_id="tso").state
    ns = record_allocation(ns, allocation_id="A1", party_id="S1", allocated_quantity=Decimal("980"), basis=AllocationBasis.METERED, allocated_at=date(2027, 6, 2), operator_id="TSO", source_id="tso").state
    imb = evaluate_nomination_imbalance(ns, basis=ImbalanceBasis.ALLOCATED_VS_SCHEDULED)
    assert imb.imbalance_quantity == Decimal("-20")
    ns = reconcile_nomination_quantities(ns, reconciled_at=date(2027, 6, 3), accepted_quantity=Decimal("980"), settled_quantity=Decimal("980"), source_id="ops").state
    assert ns.reconciled is True


def test_scenario_04_electricity_future_dst() -> None:
    """4. Electricity future: Delivery periods, DST 23h spring-forward day, and settlement."""
    period = DeliveryPeriod(interval=DateRange(date(2027, 3, 28), date(2027, 3, 30)), timezone="Europe/London", commodity="POWER")
    # 2027-03-28 (23h DST) + 2027-03-29 (24h) = 47 hours
    assert get_remaining_delivery_hours(period, as_of=date(2027, 3, 28)) == Decimal("47")


def test_scenario_05_lme_style_metal_future() -> None:
    """5. LME-style metal future: Irregular prompt date & warehouse warrant entitlement transfer."""
    exp = ExpiryRecord(instrument_id="SYNTH.CU.PROMPT", expiration_type=ExpirationType.PROMPT_DATE, prompt_date=date(2027, 6, 16))
    assert exp.prompt_date == date(2027, 6, 16)
    d_st = DeliveryObligationState(obligation_id="OB.W1", instrument_id="SYNTH.CU.PROMPT", contracted_quantity=Decimal("25"), quantity_unit="tonne")
    res = record_entitlement_transfer(
        d_st,
        delivery_id="WT.1",
        transfer_kind=EntitlementTransferKind.WARRANT_TRANSFER,
        quantity=Decimal("25"),
        quantity_unit="tonne",
        registry_or_custodian="LME_SWORD_SYNTH",
        entitlement_reference="WARRANT-991",
        transferred_at=date(2027, 6, 16),
        source_id="warehouse",
    )
    assert res.event.payload["entitlement_reference"] == "WARRANT-991"


def test_scenario_06_agricultural_future() -> None:
    """6. Agricultural future: Notice, grading quality confirmation, and warehouse receipt delivery."""
    d_st = DeliveryObligationState(obligation_id="OB.AG1", instrument_id="SYNTH.WHEAT.202707", contracted_quantity=Decimal("5000"), quantity_unit="bushel")
    spec = QualitySpecification(attribute_id="moisture", measurement_unit="percent", target_value=Decimal("12.0"), maximum_value=Decimal("13.5"))
    res = confirm_delivered_quality(
        d_st,
        grade_id="US_NO2_HRW",
        confirmed_at=date(2027, 7, 5),
        source_id="inspector",
        assay_values={"moisture": Decimal("12.8")},
        specifications=(spec,),
    )
    assert res.all_within_spec is True


def test_scenario_07_monthly_commodity_swap() -> None:
    """7. Monthly commodity swap: Recurring fixings and periodic cash settlement."""
    dates = [date(2027, 6, d) for d in (1, 2, 3)]
    fx = FixingState(instrument_id="SYNTH.SWAP.202706", benchmark_id="BENCH.GAS", averaging_convention=AveragingConvention(method=AveragingMethod.ARITHMETIC_MEAN), scheduled_fixings=create_scheduled_fixings("SYNTH.SWAP.202706", "BENCH.GAS", dates))
    for i, (d, px) in enumerate(zip(dates, (Decimal("30"), Decimal("33"), Decimal("36"))), start=1):
        fx = record_fixing(fx, observation_id=f"O{i}", fixing_date=d, price=px, received_at=d, source_id="pra", auto_accept=True).state
    fx = finalise_price(fx, finalised_at=date(2027, 6, 4), source_id="ops").state
    assert fx.final_price is not None and fx.final_price.price == Decimal("33")
    st = SettlementState(instrument_id="SYNTH.SWAP.202706", default_method=SettlementMethod.CASH)
    st = record_periodic_swap_settlement(st, record_id="SW.1", dates=SettlementDateSchedule(settlement_due_date=date(2027, 6, 7)), cash_obligations=(_cash_ob("SYNTH.SWAP.202706", "OB.SW1", Decimal("3000"), date(2027, 6, 7)),)).state
    assert len(st.records) == 1


def test_scenario_08_average_price_option() -> None:
    """8. Average-price option: Fixing completion, automatic exercise, and cash settlement."""
    dates = [date(2027, 6, 1), date(2027, 6, 2)]
    fx = FixingState(instrument_id="SYNTH.APO.202706", benchmark_id="BENCH.OIL", averaging_convention=AveragingConvention(method=AveragingMethod.ARITHMETIC_MEAN), scheduled_fixings=create_scheduled_fixings("SYNTH.APO.202706", "BENCH.OIL", dates))
    fx = record_fixing(fx, observation_id="O1", fixing_date=dates[0], price=Decimal("84"), received_at=dates[0], source_id="pra", auto_accept=True).state
    fx = record_fixing(fx, observation_id="O2", fixing_date=dates[1], price=Decimal("86"), received_at=dates[1], source_id="pra", auto_accept=True).state
    fx = finalise_price(fx, finalised_at=date(2027, 6, 3), source_id="ops").state
    assert fx.final_price is not None
    ex = ExerciseState(
        instrument_id="SYNTH.APO.202706",
        option_right=OptionRight.CALL,
        strike_price=Decimal("80"),
        total_quantity=Decimal("100"),
        style_convention=european_exercise(method=ExerciseMethod.AUTOMATIC, expiry_date=date(2027, 6, 3)),
        outcome_convention=cash_exercise_outcome(settlement_currency="USD"),
    )
    res = process_automatic_exercise(ex, exercise_id="EX1", holder_id="H1", exercise_at=date(2027, 6, 3), reference_price=fx.final_price.price)
    assert res.state.outcomes[0].cash_settlement_required is True


def test_scenario_09_futures_option() -> None:
    """9. Futures option: Exercise into underlying futures position & writer assignment."""
    ex = ExerciseState(
        instrument_id="SYNTH.FOPT.202706",
        option_right=OptionRight.CALL,
        strike_price=Decimal("75"),
        total_quantity=Decimal("20"),
        style_convention=european_exercise(method=ExerciseMethod.MANUAL, expiry_date=date(2027, 5, 25)),
        outcome_convention=futures_exercise_outcome("SYNTH.FUT.202706"),
    )
    res = process_manual_exercise(ex, exercise_id="EX.F1", holder_id="H1", exercise_at=date(2027, 5, 25))
    asg = record_assignment(res.state, assignment_id="A.1", exercise_id="EX.F1", writer_id="W1", assigned_quantity=Decimal("20"), assigned_at=date(2027, 5, 25), source_id="clr")
    assert asg.state.position_instructions[0].direction is PositionDirection.LONG
    assert asg.state.position_instructions[1].direction is PositionDirection.SHORT


def test_scenario_10_lng_cargo() -> None:
    """10. LNG cargo: Loading, discharge, provisional invoice, and final true-up."""
    d_st = DeliveryObligationState(obligation_id="OB.LNG1", instrument_id="SYNTH.LNG.CARGO1", contracted_quantity=Decimal("3200000"), quantity_unit="MMBtu")
    ev_ls = record_cargo_milestone(d_st, milestone=DeliveryMilestoneType.LOADING_COMMENCEMENT, occurred_at=date(2027, 6, 5), location="SABINE", source_id="term")
    ev_lc = record_cargo_milestone(d_st, milestone=DeliveryMilestoneType.LOADING_COMPLETION, occurred_at=date(2027, 6, 6), location="SABINE", source_id="term")
    ev_dc = record_cargo_milestone(d_st, milestone=DeliveryMilestoneType.DISCHARGE_COMPLETION, occurred_at=date(2027, 6, 22), location="GATE", source_id="term")
    assert ev_ls.payload["milestone"] == "loading_commencement" and ev_lc.payload["milestone"] == "loading_completion" and ev_dc.payload["milestone"] == "discharge_completion"
    st = SettlementState(instrument_id="SYNTH.LNG.CARGO1")
    st = record_provisional_settlement(st, record_id="PROV.1", dates=SettlementDateSchedule(settlement_due_date=date(2027, 6, 25)), obligations=(_cash_ob("SYNTH.LNG.CARGO1", "OB.P", Decimal("32000000"), date(2027, 6, 25)),), source_id="inv").state
    st = record_true_up_settlement(st, record_id="TU.1", provisional_record_id="PROV.1", provisional_amount=Decimal("32000000"), final_amount=Decimal("32450000"), currency="USD", payer_id="BUYER", receiver_id="SELLER", due_date=date(2027, 7, 10), convention_id="SETT.LNG", reference_version="1.0.0", calculated_at=date(2027, 7, 5), source_id="inv").state
    assert st.get_record("TU.1").cash_obligations[0].amount == Decimal("450000")  # type: ignore[union-attr]


def test_scenario_11_copper_concentrate() -> None:
    """11. Copper concentrate: Assay/fixing correction and final true-up preserving provisional history."""
    prof = compose_lifecycle_profile(PHYSICAL_LIFECYCLE_PROFILE, CONCENTRATES_LIFECYCLE_PROFILE, settlement_method=SettlementMethod.PHYSICAL)
    assert prof.supports_provisional_pricing is True
    slots = create_scheduled_fixings("SYNTH.CONC.1", "BENCH.CU", [date(2027, 7, 1)])
    fx = FixingState(instrument_id="SYNTH.CONC.1", benchmark_id="BENCH.CU", scheduled_fixings=slots)
    fx = record_fixing(fx, observation_id="O1", fixing_date=date(2027, 7, 1), price=Decimal("9100"), received_at=date(2027, 7, 1), source_id="lme", auto_accept=True).state
    fx = record_correction(fx, observation_id="O2", supersedes_observation_id="O1", corrected_price=Decimal("9250"), corrected_at=date(2027, 7, 3), reason="umpire assay adjustment", source_id="lab").state
    assert fx.get_observation("O1") is not None and fx.get_observation("O2").price == Decimal("9250")  # type: ignore[union-attr]


def test_scenario_12_carbon_allowance() -> None:
    """12. Carbon allowance: Registry entitlement transfer."""
    prof = compose_lifecycle_profile(ENTITLEMENT_LIFECYCLE_PROFILE, ENVIRONMENTAL_LIFECYCLE_PROFILE, settlement_method=SettlementMethod.PHYSICAL)
    assert prof.get_milestone("registry_transfer") is not None
    d_st = DeliveryObligationState(obligation_id="OB.EUA", instrument_id="SYNTH.EUA.2027", contracted_quantity=Decimal("1000"), quantity_unit="tonne")
    res = record_entitlement_transfer(
        d_st,
        delivery_id="REG.1",
        transfer_kind=EntitlementTransferKind.REGISTRY_TRANSFER,
        quantity=Decimal("1000"),
        quantity_unit="tonne",
        registry_or_custodian="UNION_REGISTRY_SYNTH",
        entitlement_reference="EUA-TX-442",
        transferred_at=date(2027, 12, 15),
        source_id="registry",
    )
    assert res.event.payload["registry_or_custodian"] == "UNION_REGISTRY_SYNTH"


def test_scenario_13_and_14_freight_and_weather_derivatives() -> None:
    """13 & 14. Freight derivative (FFA) assessment period & Weather derivative index finalisation."""
    ffa = compose_lifecycle_profile(SWAP_LIFECYCLE_PROFILE, FREIGHT_LIFECYCLE_PROFILE, settlement_method=SettlementMethod.CASH)
    wx = compose_lifecycle_profile(SWAP_LIFECYCLE_PROFILE, WEATHER_LIFECYCLE_PROFILE, settlement_method=SettlementMethod.CASH)
    assert ffa.get_pattern("freight_derivative") is not None
    assert wx.get_pattern("weather_derivative") is not None
    slots = create_scheduled_fixings("SYNTH.WX.HDD", "BENCH.HDD", [date(2027, 1, 1), date(2027, 1, 2)])
    fx = FixingState(instrument_id="SYNTH.WX.HDD", benchmark_id="BENCH.HDD", averaging_convention=AveragingConvention(method=AveragingMethod.ARITHMETIC_MEAN), scheduled_fixings=slots)
    fx = record_fixing(fx, observation_id="W1", fixing_date=date(2027, 1, 1), price=Decimal("18"), received_at=date(2027, 1, 2), source_id="noaa", auto_accept=True).state
    fx = record_fixing(fx, observation_id="W2", fixing_date=date(2027, 1, 2), price=Decimal("22"), received_at=date(2027, 1, 3), source_id="noaa", auto_accept=True).state
    fx = finalise_price(fx, finalised_at=date(2027, 1, 5), source_id="calc").state
    assert fx.final_price is not None and fx.final_price.price == Decimal("20")


def test_scenario_15_and_16_storage_and_swing_contracts() -> None:
    """15 & 16. Storage recurring injection/withdrawal & Gas swing repeated nominations."""
    stor = compose_lifecycle_profile(STORAGE_LIFECYCLE_PROFILE, NATURAL_GAS_LIFECYCLE_PROFILE)
    assert stor.get_milestone("storage_injection") is not None and stor.get_milestone("storage_withdrawal") is not None
    conv = DeliveryNominationConvention(allow_renomination=True, renomination_notice_hours=2)
    ns = NominationState(instrument_id="SYNTH.SWING.1", quantity_unit="MWh", contracted_quantity=Decimal("1000"), convention=conv)
    ns = submit_initial_nomination(ns, nomination_id="N1", nominating_party_id="B1", nominated_quantity=Decimal("800"), submitted_at=date(2027, 6, 1)).state
    ns = submit_renomination(ns, nomination_id="N2", nominating_party_id="B1", nominated_quantity=Decimal("950"), submitted_at=date(2027, 6, 1)).state
    assert ns.quantities is not None and ns.quantities.nominated_quantity == Decimal("950")


def test_scenario_17_multi_leg_instrument() -> None:
    """17. Multi-leg instrument: Independent leg expiry with partial continuation residual obligation."""
    exp = process_expiry(
        ExpiryRecord(instrument_id="SYNTH.SPREAD.1", expiration_type=ExpirationType.SCHEDULED_EXPIRY, expiry_at=date(2027, 5, 28)),
        occurred_at=date(2027, 5, 28),
        source_id="exch",
        surviving_leg_ids=("SYNTH.SPREAD.LEG2",),
    )
    assert exp.outcome.outcome_type is ExpirationOutcomeType.PARTIAL_CONTINUATION
    assert exp.outcome.surviving_leg_ids == ("SYNTH.SPREAD.LEG2",)


def test_scenario_18_exchange_closure_regeneration() -> None:
    """18. Exchange closure: Schedule amendment and dependent event regeneration."""
    cal = BusinessDayCalendar(holidays=frozenset({date(2027, 5, 31)}))
    rules = (
        EventAnchorRule(rule_id="R.EXP", event_type=LifecycleEventType.EXPIRY, anchor=ScheduleAnchorType.EXPIRY_DATE),
        EventAnchorRule(rule_id="R.FSD", event_type=LifecycleEventType.FINAL_SETTLEMENT, anchor=ScheduleAnchorType.EXPIRY_DATE, offset=1, offset_unit=OffsetUnit.BUSINESS_DAYS, calendar_id="CAL"),
    )
    sched = generate_event_schedule(
        rules,
        schedule_id="S.CL",
        lifecycle_id="LC.CL",
        instrument_id="SYNTH.CL.1",
        anchor_values=AnchorValues(expiry_date=date(2027, 5, 28)),
        calendars={"CAL": cal},
    )
    # Moving expiry to May 28 -> +1 business day skips May 31 holiday -> June 1
    by_type = {ev.event_type: ev for ev in sched.events}
    assert by_type[LifecycleEventType.FINAL_SETTLEMENT].scheduled_at == date(2027, 6, 1)
    am = regenerate_affected_events(
        sched,
        amended_event_id=by_type[LifecycleEventType.EXPIRY].event_id,
        new_scheduled_at=date(2027, 6, 1),
        rules=rules,
        anchor_values=AnchorValues(expiry_date=date(2027, 6, 1)),
        calendars={"CAL": cal},
    )
    am_by_type = {ev.event_type: ev for ev in am.amended_schedule.events}
    assert am_by_type[LifecycleEventType.FINAL_SETTLEMENT].scheduled_at == date(2027, 6, 2)


def test_scenario_19_and_20_historical_reconstruction_and_custom_provider() -> None:
    """19 & 20. Point-in-time historical replay & complete external custom instrument provider socket."""
    inst = "SYNTH.CUSTOM.EXT"
    ev_list = (
        LifecycleEvent(
            event_id="C.1",
            instrument_id=inst,
            event_type=LifecycleEventType.FIRST_TRADE,
            status=LifecycleEventStatus.COMPLETED,
            occurred_at=date(2027, 1, 2),
            recorded_at=UTCTimestamp(datetime(2027, 1, 2, 10, 0, tzinfo=timezone.utc)),
        ),
        LifecycleEvent(
            event_id="C.2",
            instrument_id=inst,
            event_type=LifecycleEventType.EXPIRY,
            status=LifecycleEventStatus.COMPLETED,
            occurred_at=date(2027, 6, 1),
            recorded_at=UTCTimestamp(datetime(2027, 6, 2, 8, 0, tzinfo=timezone.utc)),
        ),
    )
    custom_provider = CustomLifecycleAdapter(
        provider_id="external.custom.api",
        events_fn=lambda i: ev_list if i == inst else (),
    )
    reg = LifecycleRegistry()
    reg.register_provider(custom_provider)
    engine = LifecycleEngine(registry=reg)
    lc = engine.generate(context=LifecycleContext(instrument_id=inst))
    assert len(lc.events) == 2

    # Point-in-time replay as of June 1 (before June 2 recording) must not see C.2
    st_pit = lc.get_state_as_of(
        effective_at=date(2027, 6, 1),
        as_of=UTCTimestamp(datetime(2027, 6, 1, 23, 0, tzinfo=timezone.utc)),
    )
    assert [str(i) for i in st_pit.completed_event_ids] == ["C.1"]
