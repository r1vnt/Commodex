"""Section 10: embedded commodity-specific contractual flexibility."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from commodex.core.calendar.types import TimeInterval
from commodex.core.conventions.contract import (
    DeliveryOptionalityRule,
    MakeUpRightsRule,
    QualityOptionalityRule,
    SwingRightsRule,
    TakeOrPayRule,
)
from commodex.instruments.base.types import PartyReference
from commodex.instruments.cashflows.charges.fees import build_fee_cashflow
from commodex.instruments.cashflows.enums import CashFlowType
from commodex.instruments.forwards.delivery import (
    CargoTerms,
    DeliveryNomination,
    DeliveryWindow,
    DestinationRestriction,
    DestinationRight,
    ForwardDelivery,
    ForwardDeliveryObligation,
    ForwardDeliveryStatus,
    NominationRequirement,
    WindowKind,
    delivery_month,
)
from commodex.instruments.forwards.exceptions import ForwardValidationError
from commodex.instruments.forwards.flexibility import (
    CancellationNotice,
    CancellationRight,
    CarryForwardRule,
    ChoiceElection,
    ChoiceRight,
    CreditBank,
    EmbeddedOptionKind,
    EmbeddedOptionReference,
    GradeFlexibility,
    LocationFlexibility,
    MakeUpTerms,
    NominationRight,
    OptionalityRegister,
    PeriodTake,
    ProductSubstitutionRight,
    RightStatus,
    SubstituteProduct,
    TakeOrPayTerms,
    TimingChange,
    TimingElection,
    TimingFlexibility,
    VolumeElection,
    VolumeFlexibility,
    VolumeLevel,
    VolumeLimit,
    apply_cancellation,
    carry_forward,
    destination_flexibility_from_cargo,
    minimum_gap_violations,
    nomination_right_state,
    reconcile_take_or_pay,
    resolve_cancellation,
    resolve_destination,
    resolve_grade,
    resolve_location,
    resolve_product_substitution,
    resolve_timing,
    resolve_volume_elections,
    validate_volumes,
)
from commodex.instruments.forwards.quantities import QuantityAmount
from commodex.instruments.forwards.quantities.adjustments import QuantityAmendmentKind


def at(*args) -> datetime:
    return datetime(*args, tzinfo=UTC)


def mwh(value) -> QuantityAmount:
    return QuantityAmount(value, "MWh")


def t(value) -> QuantityAmount:
    return QuantityAmount(value, "t")


def hours(start: datetime, count: int) -> list[TimeInterval]:
    return [TimeInterval(start + timedelta(hours=i), start + timedelta(hours=i + 1)) for i in range(count)]


# -- 10.2 volume ---------------------------------------------------------------------------------


def volume_flex(**extra) -> VolumeFlexibility:
    limits = (
        VolumeLimit("hourly", maximum=mwh(10)),
        VolumeLimit("daily", minimum=mwh(100), maximum=mwh(200)),
        VolumeLimit("annual", maximum=mwh(250)),
    )
    return VolumeFlexibility("SWING-1", "BUYER", "MWh", extra.pop("limits", limits), capacity=mwh(10), **extra)


def test_an_election_can_satisfy_daily_limits_yet_break_the_annual_one():
    flex = volume_flex()
    day1, day2 = hours(at(2027, 1, 4), 24), hours(at(2027, 1, 5), 24)
    base = {interval: mwh(6) for interval in day1}  # 144 MWh: within the daily band
    elections = [VolumeElection(f"E{i}", "BUYER", at(2027, 1, 1), interval, mwh(5)) for i, interval in enumerate(day2)]
    result = resolve_volume_elections(flex, elections, as_of=at(2027, 1, 2), base=base, intervals=day1 + day2)
    accepted = [e for e, reason in result.history if not reason]
    rejected = result.rejected
    assert len(accepted) == 21 and len(rejected) == 3
    assert "annual 2027" in rejected[0][1] and "above the maximum" in rejected[0][1]
    hourly = validate_volumes(flex, {day1[0]: mwh(11)}, as_of=at(2027, 1, 4, 1))
    assert [v.level for v in hourly.violations] == [VolumeLevel.HOURLY]


def test_minimums_are_checked_when_closed_and_feasibility_while_open():
    flex = volume_flex(limits=(VolumeLimit("hourly", maximum=mwh(10)), VolumeLimit("daily", minimum=mwh(100))))
    day = hours(at(2027, 1, 4), 24)
    partial = {interval: mwh(2) for interval in day[:16]}  # 32 so far, 8 hours left x 10 = 80 more possible
    assert validate_volumes(flex, partial, as_of=at(2027, 1, 4, 16), intervals=day).valid
    low = {interval: mwh(1) for interval in day[:20]}  # 20 + 4 x 10 = 60 < 100
    open_check = validate_volumes(flex, low, as_of=at(2027, 1, 4, 20), intervals=day)
    assert [v.kind for v in open_check.violations] == ["infeasible_minimum"]
    closed = validate_volumes(flex, partial, as_of=at(2027, 1, 5))
    assert [v.kind for v in closed.violations] == ["below_minimum"]


def test_all_levels_overrides_seasons_and_lifetime():
    flex = VolumeFlexibility(
        "SWING-2", "BUYER", "MWh",
        (VolumeLimit("weekly", maximum=mwh(1_000)), VolumeLimit("monthly", maximum=mwh(3_000),
                                                                overrides={"2027-02": (None, mwh(50))}),
         VolumeLimit("quarterly", maximum=mwh(8_000)), VolumeLimit("seasonal", maximum=mwh(50)),
         VolumeLimit("lifetime", minimum=mwh(1))),
        seasons=(("Winter", date(2027, 1, 1), date(2027, 4, 1)),), contract_start=at(2027, 1, 1),
        contract_end=at(2028, 1, 1), day_start=timedelta(hours=6))
    check = validate_volumes(flex, {TimeInterval(at(2027, 2, 2, 7), at(2027, 2, 2, 8)): mwh(55)})
    assert {(v.level, v.period) for v in check.violations} == {(VolumeLevel.MONTHLY, "2027-02"),
                                                                 (VolumeLevel.SEASONAL, "Winter")}
    assert flex.period(VolumeLevel.DAILY, at(2027, 2, 2, 5))[0] == "2027-02-01"  # before the 06:00 gas-day start
    assert flex.period(VolumeLevel.WEEKLY, at(2027, 2, 2, 7))[0] == "2027-W05"
    assert flex.period(VolumeLevel.QUARTERLY, at(2027, 11, 2))[0] == "2027-Q4"


def test_volume_flexibility_from_the_core_swing_rule():
    rule = SwingRightsRule(quantity_unit="MWh", min_period_quantity=Decimal(80), max_period_quantity=Decimal(120),
                           option_holder="buyer", period_unit="daily", aggregate_period_unit="annual",
                           min_aggregate_quantity=Decimal(30_000), max_aggregate_quantity=Decimal(40_000))
    flex = VolumeFlexibility.from_swing_rule(rule, right_id="SWING-3", holder="BUYER")
    assert [(lim.level, lim.minimum, lim.maximum) for lim in flex.limits] == [
        (VolumeLevel.DAILY, mwh(80), mwh(120)), (VolumeLevel.ANNUAL, mwh(30_000), mwh(40_000))]


# -- 10.3 timing ---------------------------------------------------------------------------------


def test_timing_flexibility_rules():
    base = DeliveryWindow("BASE", at(2027, 3, 10), at(2027, 3, 12))
    flex = TimingFlexibility("TIME-1", "BUYER", base, DeliveryWindow("OUTER", at(2027, 3, 1), at(2027, 3, 31)),
                             notice=timedelta(days=5), max_advance=timedelta(days=5), max_delay=timedelta(days=7),
                             max_changes=2, minimum_gap=timedelta(days=2))

    def move(eid, day, change, start, made=None):
        return TimingElection(eid, "TIME-1", "BUYER", made or at(2027, 2, 20), change, DeliveryWindow(eid, at(2027, 3, start),
                                                                                    at(2027, 3, start + 2)))

    elections = [
        move("E1", 0, "early", 12),               # not earlier
        move("E2", 0, "early", 7),                # accepted: 3 days earlier
        move("E3", 0, "delay", 20),               # 10 days past base: too far
        move("E4", 0, "defer", 15),               # accepted
        move("E5", 0, "reschedule", 11),          # third change: over the limit
    ]
    outcome = resolve_timing(flex, elections, as_of=at(2027, 3, 1),
                             other_deliveries=[DeliveryWindow("OTHER", at(2027, 3, 1), at(2027, 3, 3))])
    assert outcome.window.window_id == "E4" and outcome.shift == timedelta(days=5)
    reasons = {e.election_id: r for e, r in outcome.history}
    assert reasons["E1"].startswith("early must move") and reasons["E3"] == "delayed further than permitted"
    assert "no more than 2" in reasons["E5"]
    late = resolve_timing(flex, [move("L", 0, "delay", 13, made=at(2027, 3, 8))], as_of=at(2027, 3, 9))
    assert late.rejected[0][1] == "made inside the notice period"
    close = resolve_timing(flex, [move("G", 0, "accelerate", 5)], as_of=at(2027, 3, 1),
                           other_deliveries=[DeliveryWindow("OTHER", at(2027, 3, 1), at(2027, 3, 4))])
    assert close.rejected[0][1] == "too close to another delivery"
    assert minimum_gap_violations([base, DeliveryWindow("N", at(2027, 3, 13), at(2027, 3, 14))], timedelta(days=2))
    assert TimingChange.SELECT in flex.allowed_changes


# -- destination, location, grade, substitution -----------------------------------------------------


def test_destination_location_and_grade_choices():
    loading = DeliveryWindow("LOAD", at(2027, 4, 10), at(2027, 4, 20), WindowKind.LOADING)
    cargo = CargoTerms("CARGO-1", "FWD-1", delivery_month(2027, 4), loading, QuantityAmount(650_000, "bbl"), "PORT",
                       destinations=DestinationRestriction(prohibited=frozenset({"EMBARGOED"})),
                       destination_rights=(DestinationRight("BUYER", frozenset({"ROTTERDAM", "AUGUSTA"}),
                                                            timedelta(days=5)),))
    flex = destination_flexibility_from_cargo(cargo, holder="BUYER", max_changes=1, default="ROTTERDAM")
    elections = [ChoiceElection("D1", flex.right.right_id, "BUYER", at(2027, 4, 1), "AUGUSTA"),
                 ChoiceElection("D2", flex.right.right_id, "BUYER", at(2027, 4, 2), "ROTTERDAM"),
                 ChoiceElection("D3", flex.right.right_id, "BUYER", at(2027, 4, 3), "AUGUSTA")]
    outcome = resolve_destination(flex, elections, as_of=at(2027, 4, 9))
    assert outcome.choice == "ROTTERDAM" and "no more than 1" in outcome.rejected[0][1]
    assert resolve_destination(flex, [], as_of=at(2027, 4, 9)).status is RightStatus.DEFAULTED
    with pytest.raises(ForwardValidationError, match="restricted"):
        type(flex)(ChoiceRight("X", "BUYER", ("EMBARGOED",), at(2027, 4, 1)), cargo.destinations)

    location_rule = DeliveryOptionalityRule(option_holder="buyer", primary_location="NBP",
                                            alternative_locations=("TTF", "ZEE"), location_differential_reference="LOC-DIFF")
    locations = LocationFlexibility.from_rule(location_rule, right_id="LOC-1", holder="BUYER", deadline=at(2027, 3, 1))
    chosen = resolve_location(locations, [ChoiceElection("L1", "LOC-1", "BUYER", at(2027, 2, 1), "TTF")],
                              as_of=at(2027, 2, 2))
    assert (chosen.location, chosen.differential_reference) == ("TTF", "LOC-DIFF")
    lapsed_default = resolve_location(locations, [], as_of=at(2027, 3, 2))
    assert lapsed_default.location == "NBP" and lapsed_default.differential_reference is None

    quality_rule = QualityOptionalityRule(option_holder="seller", base_grade="GRADE-A", substitute_grades=("GRADE-B",),
                                          adjustment_reference="QUALITY-SCALE")
    grades = GradeFlexibility.from_rule(quality_rule, right_id="GR-1", holder="SELLER", deadline=at(2027, 3, 1))
    graded = resolve_grade(grades, [ChoiceElection("G1", "GR-1", "BUYER", at(2027, 2, 1), "GRADE-B")],
                           as_of=at(2027, 2, 2))
    assert graded.grade is None and graded.outcome.status is RightStatus.OPEN


def test_product_substitution_with_consent_and_equivalence():
    right = ProductSubstitutionRight(
        ChoiceRight("SUB-1", "SELLER", ("GASOIL", "ULSD"), at(2027, 3, 1)), "GASOIL",
        (SubstituteProduct("ULSD", "EN590", "t", Decimal("0.98"), "ULSD-PREMIUM"),), requires_consent=True)
    election = ChoiceElection("S1", "SUB-1", "SELLER", at(2027, 2, 1), "ULSD")
    assert resolve_product_substitution(right, [election], as_of=at(2027, 2, 2)).product is None
    outcome = resolve_product_substitution(right, [election], as_of=at(2027, 2, 2), consents=["S1"])
    assert outcome.product == "ULSD" and outcome.delivered_quantity(t(1_000)) == t(980)


def test_nomination_rights_status():
    window = DeliveryWindow("W", at(2027, 3, 1), at(2027, 3, 11))
    requirement = NominationRequirement("BUYER", notice=timedelta(days=10), allow_revisions=False)
    right = NominationRight("NOM-1", requirement, window, opens_at=at(2027, 2, 1))
    assert nomination_right_state(right, [], as_of=at(2027, 1, 15)).status is RightStatus.NOT_YET_OPEN
    assert nomination_right_state(right, [], as_of=at(2027, 2, 10)).status is RightStatus.OPEN
    assert nomination_right_state(right, [], as_of=at(2027, 2, 20)).status is RightStatus.LAPSED
    nom = DeliveryNomination("N1", "OB1", "BUYER", at(2027, 2, 5), QuantityAmount(100, "bbl"))
    assert nomination_right_state(right, [nom], as_of=at(2027, 2, 6)).status is RightStatus.EXERCISED


# -- carry-forward, make-up, take-or-pay -----------------------------------------------------------


def test_credit_bank_uses_oldest_first_and_records_expiry():
    bank = CreditBank(("Q1", "Q2", "Q3", "Q4"), "t")
    bank = carry_forward(bank, CarryForwardRule(max_periods=1, max_fraction=Decimal("0.1")), period="Q1",
                         quantity=t(50), base=t(1_000))
    with pytest.raises(ForwardValidationError, match="At most 100"):
        carry_forward(bank, CarryForwardRule(max_fraction=Decimal("0.1")), period="Q1", quantity=t(150), base=t(1_000))
    assert bank.available("Q1").is_zero() and bank.available("Q2") == t(50) and bank.available("Q3").is_zero()
    bank, used = bank.use("Q2", t(30))
    bank, lost = bank.expire("Q2")
    assert used == t(30) and lost == t(20)
    assert [entry[0] for entry in bank.log] == ["created", "used", "expired"]


def test_take_or_pay_shortfall_and_period_adjustments():
    terms = TakeOrPayTerms(("2027", "2028"), t(1_000), Decimal(40), "USD", price_fraction=Decimal("0.8"))
    rec = reconcile_take_or_pay(terms, [
        PeriodTake("2027", t(700), excused=t(50), seller_shortfall=t(60), force_majeure=t(40)),
    ])
    year = rec.result("2027")
    assert year.adjusted_minimum == t(900) and year.eligible == t(750) and year.shortfall == t(150)
    assert year.charge.amount == Decimal(150 * 32) and year.charge.is_physical_delivery is False
    no_fm = TakeOrPayTerms(("2027",), t(1_000), Decimal(40), "USD", force_majeure_reduces_minimum=False)
    assert reconcile_take_or_pay(no_fm, [PeriodTake("2027", t(700), force_majeure=t(40))]).result("2027").shortfall == t(300)
    with pytest.raises(ForwardValidationError, match="in order"):
        reconcile_take_or_pay(terms, [PeriodTake("2028", t(1_000))])


def test_make_up_credits_are_recovered_and_expire():
    terms = TakeOrPayTerms(("Y1", "Y2", "Y3", "Y4"), t(1_000), Decimal(40), "USD",
                           make_up=MakeUpTerms(lifetime=2, max_fraction_per_period=Decimal("0.2")))
    rec = reconcile_take_or_pay(terms, [PeriodTake("Y1", t(600)), PeriodTake("Y2", t(1_300)),
                                        PeriodTake("Y3", t(1_000)), PeriodTake("Y4", t(1_500))])
    y1, y2, y3, y4 = rec.results
    assert y1.shortfall == t(400) and y1.make_up_created == t(400)
    assert y2.make_up_recovered == t(200) and y2.excess == t(300)  # capped at 20% of the minimum
    assert y3.make_up_recovered.is_zero() and y3.expired == t(200)  # credit lapses after two periods
    assert y4.make_up_recovered.is_zero()
    assert rec.total_shortfall == t(400)
    rule = MakeUpRightsRule(carry_forward_periods=3, period_unit="annual", maximum_makeup_quantity_per_period=Decimal(250),
                            quantity_unit="t")
    assert MakeUpTerms.from_rule(rule).lifetime == 3


def test_carry_forward_credit_and_cumulative_minimum():
    carry = TakeOrPayTerms(("Q1", "Q2"), t(100), Decimal(10), "EUR", carry_forward=CarryForwardRule(max_periods=1))
    rec = reconcile_take_or_pay(carry, [PeriodTake("Q1", t(130)), PeriodTake("Q2", t(80))])
    assert rec.results[0].carry_forward_created == t(30)
    assert rec.results[1].carry_forward_used == t(20) and rec.results[1].shortfall.is_zero()
    cumulative = TakeOrPayTerms(("Q1", "Q2", "Q3"), t(100), Decimal(10), "EUR", cumulative=True)
    rec = reconcile_take_or_pay(cumulative, [PeriodTake("Q1", t(60)), PeriodTake("Q2", t(150)), PeriodTake("Q3", t(70))])
    assert [r.shortfall for r in rec.results] == [t(40), t(0), t(0)]
    rule = TakeOrPayRule(minimum_take_fraction=Decimal("0.9"), quantity_unit="t", make_up_enabled=True)
    from_rule = TakeOrPayTerms.from_rule(rule, periods=("2027",), contract_quantity=Decimal(1_000),
                                         shortfall_price=Decimal(5), currency="USD")
    assert from_rule.minimum["2027"] == t(900) and from_rule.make_up is not None


def test_take_or_pay_charge_goes_through_the_cashflow_engine_as_a_payment():
    terms = TakeOrPayTerms(("2027",), t(1_000), Decimal(40), "USD")
    charge = reconcile_take_or_pay(terms, [PeriodTake("2027", t(900))]).charges[0]
    spec = charge.to_fee_spec(cashflow_id="TOP-2027", instrument_id="FWD-1",
                              payer=PartyReference(party_id="BUYER", role="buyer"),
                              receiver=PartyReference(party_id="SELLER", role="seller"), payment_date=date(2028, 1, 31))
    outcome = build_fee_cashflow(spec)
    assert outcome.cashflow.cashflow_type is CashFlowType.TAKE_OR_PAY
    assert outcome.evaluation.final_amount == Decimal(4_000)


# -- cancellation and embedded options ---------------------------------------------------------------


def test_cancellation_rights():
    right = CancellationRight("CANCEL-1", "BUYER", timedelta(days=30), at(2027, 1, 1), at(2027, 6, 30),
                              partial_allowed=True, fee_reference="CANCEL-FEE")
    notices = [CancellationNotice("C1", "CANCEL-1", "SELLER", at(2027, 2, 1), at(2027, 4, 1)),
               CancellationNotice("C2", "CANCEL-1", "BUYER", at(2027, 2, 1), at(2027, 2, 15)),
               CancellationNotice("C3", "CANCEL-1", "BUYER", at(2027, 2, 1), at(2027, 4, 1))]
    outcome = resolve_cancellation(right, notices, as_of=at(2027, 3, 1))
    assert outcome.status is RightStatus.EXERCISED and outcome.notice.notice_id == "C3"
    assert [r for _, r in outcome.history] == ["only BUYER may cancel", "insufficient notice", ""]
    obligation = ForwardDeliveryObligation("APR", "FWD-1", QuantityAmount(100, "bbl"),
                                           DeliveryWindow("APR", at(2027, 4, 1), at(2027, 4, 30)), "TERM")
    march = ForwardDeliveryObligation("MAR", "FWD-1", QuantityAmount(100, "bbl"),
                                      DeliveryWindow("MAR", at(2027, 3, 1), at(2027, 3, 31)), "TERM")
    cancelled = apply_cancellation(outcome, [ForwardDelivery.open(march), ForwardDelivery.open(obligation)])
    assert [d.status() for d in cancelled] == [ForwardDeliveryStatus.SCHEDULED, ForwardDeliveryStatus.CANCELLED]
    partial = resolve_cancellation(right, [CancellationNotice("P1", "CANCEL-1", "BUYER", at(2027, 2, 1), at(2027, 4, 1),
                                                              QuantityAmount(40, "bbl"), "2027-04")], as_of=at(2027, 3, 1))
    amendment = partial.amendment(amendment_id="AM-1")
    assert partial.status is RightStatus.PARTIALLY_EXERCISED
    assert amendment.kind is QuantityAmendmentKind.PARTIAL_TERMINATION and amendment.period == "2027-04"
    assert resolve_cancellation(right, [], as_of=at(2027, 7, 1)).status is RightStatus.EXPIRED


def test_embedded_options_are_referenced_not_valued():
    with pytest.raises(ForwardValidationError, match="non-linear"):
        EmbeddedOptionReference("SWING-1", "swing", "BUYER", "bermudan")
    register = OptionalityRegister((
        EmbeddedOptionReference("SWING-1", "swing", "BUYER", "bermudan", valuation_owner="gas",
                                payoff_reference="SWING-PAYOFF", expires_at=at(2027, 12, 31)),
        EmbeddedOptionReference("LOC-1", "location", "BUYER", "european", expires_at=at(2027, 3, 1)),
        EmbeddedOptionReference("CANCEL-1", "cancellation", "BUYER", "american", payoff_reference="CANCEL-FEE"),
    ))
    statuses = {"SWING-1": RightStatus.PARTIALLY_EXERCISED, "LOC-1": RightStatus.OPEN, "CANCEL-1": RightStatus.OPEN}
    outstanding = register.outstanding(lambda ref: statuses[ref.right_id], as_of=at(2027, 6, 1))
    assert [r.reference.right_id for r in outstanding] == ["SWING-1", "CANCEL-1"]
    assert set(register.by_owner()) == {"gas", "forwards"}
    assert all(r.requires_external_valuation for r in register.of_kind([EmbeddedOptionKind.SWING]))
    assert not register.references[1].requires_external_valuation
