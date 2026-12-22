"""Section 8: forward quantity and delivery profiles."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import pytest

from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.periods.types import PricingPeriodContext
from commodex.core.calendar.physical.power_delivery import (
    create_power_convention,
    load_product,
)
from commodex.core.calendar.types import TimeInterval, UTCTimestamp
from commodex.core.conventions.quantity.tolerances import QuantityToleranceRule
from commodex.instruments.forwards.exceptions import ForwardValidationError
from commodex.instruments.forwards.quantities import (
    AllocationDimension,
    CargoProgramme,
    CargoQuantity,
    ContractLots,
    ElectionStatus,
    FlowRate,
    FlowSegment,
    Interruption,
    LegQuantity,
    MeterReading,
    MultiCommodityQuantity,
    Nomination,
    NominationTerms,
    QuantityAllocation,
    QuantityAmendment,
    QuantityAmendmentKind,
    QuantityAmount,
    QuantityConversion,
    QuantityElection,
    QuantityElectionRight,
    QuantityLedger,
    QuantityRange,
    VariableQuantity,
    VariableQuantityStatus,
    allocate,
    allocate_explicit,
    allocate_over_schedule,
    check_tolerance,
    constant_flow_total,
    determine_quantity,
    evaluate_commitments,
    fixed_total,
    hour_of_day_shape,
    interval_deliveries,
    irregular_flow_total,
    metered_quantity,
    monthly_commitments,
    monthly_rate_segments,
    monthly_schedule,
    qualifying_hours,
    resolve_nominations,
    resolve_quantity_election,
    seasonal_schedule,
    shaped_delivery,
    shaped_schedule,
)

KNOWN = UTCTimestamp(datetime(2026, 12, 1, tzinfo=UTC))
NOW = UTCTimestamp(datetime(2026, 12, 10, tzinfo=UTC))
CONTEXT = PricingPeriodContext(NOW, NOW, strict=False)
PEAK = load_product("SYNTHETIC.MKT.PEAK", kind="peakload", weekdays=(0, 1, 2, 3, 4),
                    time_windows=((time(8), time(20)),))


def at(*args) -> datetime:
    return datetime(*args, tzinfo=UTC)


def mwh(value) -> QuantityAmount:
    return QuantityAmount(value, "MWh")


@pytest.fixture
def power():
    return create_power_convention("SYNTHETIC.POWER", timezone="UTC", published_at=KNOWN, recorded_at=KNOWN,
                                   effective_from=date(2026, 1, 1))


# -- 8.1 quantity structures --------------------------------------------------


def test_fixed_total_lots_and_multi_commodity_legs():
    assert fixed_total(100_000, "bbl") == QuantityAmount(100_000, "bbl")
    assert ContractLots(20, QuantityAmount(1_000, "bbl")).total == QuantityAmount(20_000, "bbl")
    with pytest.raises(ForwardValidationError):
        fixed_total(-1, "bbl")
    package = MultiCommodityQuantity((
        LegQuantity("CRUDE", "crude", QuantityAmount(50_000, "bbl")),
        LegQuantity("GAS", "natural_gas", QuantityAmount(10_000, "MMBtu")),
    ))
    assert package.commodities() == ("crude", "natural_gas")
    assert package.leg("GAS").amount.unit == "MMBtu"
    with pytest.raises(ForwardValidationError, match="explicitly"):
        _ = package.leg("CRUDE").amount + package.leg("GAS").amount


def test_amounts_and_rates_are_distinct_types():
    assert FlowRate(10, "MW").volume_unit == "MWh"
    assert FlowRate(5_000, "MMBtu/day").volume_unit == "MMBtu"
    for not_a_rate in ("MWh", "bbl", "bbl/month"):
        with pytest.raises(ForwardValidationError):
            FlowRate(1, not_a_rate)


def test_variable_quantity_stays_unresolved_until_determined():
    limits = QuantityRange(QuantityAmount(80_000, "bbl"), QuantityAmount(120_000, "bbl"),
                           step=QuantityAmount(1_000, "bbl"))
    open_quantity = VariableQuantity(limits)
    assert open_quantity.status is VariableQuantityStatus.UNRESOLVED
    assert open_quantity.bounds == (limits.minimum, limits.maximum)
    with pytest.raises(ForwardValidationError):
        open_quantity.require()
    fixed = determine_quantity(limits, QuantityAmount(95_000, "bbl"), source="buyer election")
    assert fixed.require() == QuantityAmount(95_000, "bbl")
    assert "steps" in limits.violation(QuantityAmount(95_500, "bbl"))
    with pytest.raises(ForwardValidationError):
        determine_quantity(limits, QuantityAmount(130_000, "bbl"), source="x")


def test_monthly_and_seasonal_schedules():
    schedule = monthly_schedule({(2027, 1): 30_000, (2027, 2): 28_000, (2027, 3): 31_000}, "t")
    assert schedule.total == QuantityAmount(89_000, "t")
    assert schedule.entry_for(date(2027, 2, 14)).label == "2027-02"
    assert schedule.entry("2027-02").daily_rate() == FlowRate(1_000, "t/day")
    seasons = seasonal_schedule([("Winter-27", date(2027, 10, 1), date(2028, 4, 1), 900_000),
                                 ("Summer-28", date(2028, 4, 1), date(2028, 10, 1), 400_000)], "MMBtu")
    assert seasons.total == QuantityAmount(1_300_000, "MMBtu") and seasons.gaps() == ()
    with pytest.raises(ForwardValidationError, match="overlap"):
        seasonal_schedule([("A", date(2027, 1, 1), date(2027, 3, 1), 1), ("B", date(2027, 2, 1), date(2027, 4, 1), 1)], "t")


def test_cargo_quantities_and_tolerances():
    rule = QuantityToleranceRule.symmetric_percentage(Decimal("0.05"))
    check = check_tolerance(QuantityAmount(100_000, "bbl"), QuantityAmount(94_000, "bbl"), rule)
    assert not check.within and check.shortfall == QuantityAmount(1_000, "bbl")
    programme = CargoProgramme((
        CargoQuantity("C1", QuantityAmount(650_000, "bbl"), rule),
        CargoQuantity("C2", QuantityAmount(600_000, "bbl"),
                      QuantityToleranceRule.absolute(under_quantity=10_000, quantity_unit="bbl")),
    ))
    assert programme.nominal_total == QuantityAmount(1_250_000, "bbl")
    assert programme.band.minimum == QuantityAmount(617_500 + 590_000, "bbl")
    assert programme.band.maximum == QuantityAmount(682_500 + 610_000, "bbl")
    result = programme.check({"C1": QuantityAmount(660_000, "bbl")})
    assert result.checks["C1"].within and result.pending == ("C2",) and not result.all_within


# -- 8.2 flow-based forwards --------------------------------------------------


def test_annual_10mw_baseload_is_87600_mwh():
    year = TimeInterval(at(2027, 1, 1), at(2028, 1, 1))
    assert constant_flow_total(FlowRate(10, "MW"), year) == mwh(87_600)
    assert qualifying_hours(year) == 8_760


def test_flow_totals_are_exact_over_calendar_schedules(power):
    daily = FlowRate(5_000, "MMBtu/day")
    assert constant_flow_total(daily, timedelta(days=30)) == QuantityAmount(150_000, "MMBtu")
    irregular = irregular_flow_total([
        FlowSegment(daily, TimeInterval(at(2027, 1, 1), at(2027, 1, 11))),
        FlowSegment(FlowRate(3_000, "MMBtu/day"), TimeInterval(at(2027, 1, 11), at(2027, 2, 1))),
    ])
    assert irregular == QuantityAmount(5_000 * 10 + 3_000 * 21, "MMBtu")
    week = shaped_schedule("2027-W01", power, "baseload", context=CONTEXT)
    deliveries = interval_deliveries(FlowRate(10, "MW"), week)
    assert len(deliveries) == 336 and deliveries[0].amount == mwh(5)
    assert constant_flow_total(FlowRate(10, "MW"), week) == mwh(1_680)
    with pytest.raises(ForwardValidationError, match="not a rate"):
        constant_flow_total(mwh(10), week)


# -- 8.3 shaped power and gas -------------------------------------------------


def test_load_shapes_select_market_specific_intervals(power):
    hours = {shape: qualifying_hours(shaped_schedule("2027-W01", power, shape, context=CONTEXT, peak_product=PEAK))
             for shape in ("peak", "off_peak")}
    hours.update({shape: qualifying_hours(shaped_schedule("2027-W01", power, shape, context=CONTEXT))
                  for shape in ("baseload", "weekday", "weekend")})
    assert hours == {"baseload": 168, "peak": 60, "off_peak": 108, "weekday": 120, "weekend": 48}
    with pytest.raises(ForwardValidationError, match="no universal peak"):
        shaped_schedule("2027-W01", power, "peak", context=CONTEXT)


def test_business_day_delivery_uses_the_supplied_calendar(power):
    context = replace(CONTEXT, calendars={"CAL": BusinessDayCalendar(holidays=(date(2027, 1, 1),))},
                      unknown_publication="include_unpublished")
    schedule = shaped_schedule("2027-01", power, "business_day", context=context, calendar_id="CAL")
    assert qualifying_hours(schedule) == 20 * 24
    with pytest.raises(ForwardValidationError):
        shaped_schedule("2027-01", power, "business_day", context=context)


def test_monthly_shape_hourly_and_sub_hourly_resolution(power):
    year = shaped_schedule("CAL27", power, "baseload", context=CONTEXT, resolution=timedelta(hours=1))
    rates = {month: FlowRate(1_000 - 50 * month, "MWh/day") for month in range(1, 13)}
    delivery = shaped_delivery(year, monthly_rate_segments(2027, rates))
    days = {m: (date(2027 + m // 12, m % 12 + 1, 1) - date(2027, m, 1)).days for m in range(1, 13)}
    assert delivery.by_month()["2027-02"] == mwh(900 * 28)
    assert delivery.total == mwh(sum((1_000 - 50 * m) * days[m] for m in range(1, 13)))
    quarter_hours = shaped_schedule("2027-W01", power, "baseload", context=CONTEXT, resolution=timedelta(minutes=15))
    assert len(quarter_hours.intervals) == 672
    assert constant_flow_total(FlowRate(10, "MW"), quarter_hours) == mwh(1_680)


def test_hourly_shape_capacity_and_interruptions(power):
    week = shaped_schedule("2027-W01", power, "baseload", context=CONTEXT, resolution=timedelta(hours=1))
    shape = hour_of_day_shape({h: FlowRate(5 if 8 <= h < 20 else 2, "MW") for h in range(24)})
    assert shaped_delivery(week, shape).total == mwh(7 * (12 * 5 + 12 * 2))
    outage = Interruption(TimeInterval(at(2027, 1, 4, 10, 15), at(2027, 1, 4, 12)), FlowRate(4, "MW"), "maintenance")
    stop = Interruption(TimeInterval(at(2027, 1, 5), at(2027, 1, 5, 2)))
    delivered = shaped_delivery(week, FlowRate(10, "MW"), interruptions=[outage, stop])
    assert delivered.contracted_total == mwh(1_680)
    assert delivered.curtailed_total == mwh(Decimal("10.5") + 20)
    assert delivered.by_day()[date(2027, 1, 5)] == mwh(220)


def test_uncovered_rate_segments_are_not_silently_zero(power):
    week = shaped_schedule("2027-W01", power, "baseload", context=CONTEXT)
    january_only = monthly_rate_segments(2026, {12: FlowRate(1, "MW")})
    with pytest.raises(ForwardValidationError):
        shaped_delivery(week, january_only)


# -- 8.4 allocation -----------------------------------------------------------


def test_allocation_preserves_the_total_exactly():
    split = allocate(QuantityAmount(100, "bbl"), {"A": 1, "B": 1, "C": 1}, dimension="cargo")
    total = split.shares[0].amount + split.shares[1].amount + split.shares[2].amount
    assert total == QuantityAmount(100, "bbl") and split.dimension is AllocationDimension.CARGO
    rounded = allocate(QuantityAmount(100, "bbl"), {"A": 1, "B": 1, "C": 1}, quantum=1)
    assert [s.amount.magnitude for s in rounded.shares] == [34, 33, 33]
    buyers = rounded.subdivide("A", {"BUYER1": 3, "BUYER2": 1}, dimension="counterparty", quantum=1)
    assert buyers.amounts() == {"BUYER1": QuantityAmount(26, "bbl"), "BUYER2": QuantityAmount(8, "bbl")}
    with pytest.raises(ForwardValidationError):
        allocate(QuantityAmount("100.5", "bbl"), {"A": 1}, quantum=1)
    with pytest.raises(ForwardValidationError):
        allocate_explicit(QuantityAmount(100, "t"), {"GRADE_A": QuantityAmount(60, "t"), "GRADE_B": QuantityAmount(30, "t")})


def test_total_energy_divided_over_hours_is_not_the_rate(power):
    week = shaped_schedule("2027-W01", power, "baseload", context=CONTEXT, resolution=timedelta(hours=1))
    hourly = allocate_over_schedule(mwh(1_680), week)
    assert len(hourly.shares) == 168
    assert hourly.shares[0].amount == mwh(10)
    assert hourly.shares[0].implied_rate() == FlowRate(10, "MWh/hour")
    daily = allocate_over_schedule(mwh(1_680), week, by="day")
    assert daily.amounts()["2027-01-04"] == mwh(240)
    assert daily.share("2027-01-04").implied_rate(per="hour") == FlowRate(10, "MWh/hour")
    with pytest.raises(ForwardValidationError, match="delivery rate"):
        allocate_over_schedule(FlowRate(10, "MW"), week)


def test_explicit_conversion_is_the_only_way_to_change_the_total():
    split = allocate(QuantityAmount(1_000, "t"), {"ROTTERDAM": 3, "ANTWERP": 2}, dimension="location")
    converted = split.convert(QuantityConversion("t", "bbl", Decimal("7.33"), "contract density"))
    assert isinstance(converted, QuantityAllocation)
    assert converted.total == QuantityAmount(7_330, "bbl") and converted.share("ANTWERP").amount == QuantityAmount(2_932, "bbl")
    assert converted.conversions[0].reference == "contract density"


# -- nominations, metering, commitments, elections ---------------------------------


def test_nominations_keep_history_and_respect_deadlines_and_knowledge_time():
    terms = NominationTerms(deadlines={"2027-01-05": at(2027, 1, 4, 13)},
                            limits=QuantityRange(QuantityAmount(0, "MMBtu"), QuantityAmount(10_000, "MMBtu")),
                            party="SHIPPER")
    noms = [
        Nomination("N1", "2027-01-05", QuantityAmount(8_000, "MMBtu"), at(2027, 1, 4, 9), "SHIPPER"),
        Nomination("N2", "2027-01-05", QuantityAmount(12_000, "MMBtu"), at(2027, 1, 4, 10), "SHIPPER"),
        Nomination("N3", "2027-01-05", QuantityAmount(9_000, "MMBtu"), at(2027, 1, 4, 11), "SHIPPER"),
        Nomination("N4", "2027-01-05", QuantityAmount(5_000, "MMBtu"), at(2027, 1, 4, 14), "SHIPPER"),
    ]
    early = resolve_nominations(noms, terms, as_of=at(2027, 1, 4, 9, 30))["2027-01-05"]
    assert early.quantity == QuantityAmount(8_000, "MMBtu") and not early.is_final
    final = resolve_nominations(noms, terms, as_of=at(2027, 1, 5))["2027-01-05"]
    assert final.quantity == QuantityAmount(9_000, "MMBtu") and final.is_final
    assert [o.nomination.nomination_id for o in final.rejected] == ["N2", "N4"]
    assert len(final.history) == 4
    pending = resolve_nominations([], replace(terms, deadlines=lambda p: at(2027, 1, 4, 13)), as_of=at(2027, 1, 1),
                                  periods=["2027-01-05"])
    assert pending["2027-01-05"].quantity is None


def test_meter_corrections_are_revisions_and_gaps_are_reported():
    day = TimeInterval(at(2027, 1, 1), at(2027, 1, 2))
    readings = [
        MeterReading("R1", day, mwh(240), at(2027, 1, 2, 6), estimated=True),
        MeterReading("R2", TimeInterval(at(2027, 1, 2), at(2027, 1, 3)), mwh(236), at(2027, 1, 3, 6)),
        MeterReading("R1b", day, mwh(238), at(2027, 1, 10), supersedes="R1"),
    ]
    before = metered_quantity(readings, as_of=at(2027, 1, 5))
    assert before.total == mwh(476) and before.is_estimated
    current = metered_quantity(readings)
    assert current.total == mwh(474) and not current.is_estimated
    assert [r.reading_id for r in current.corrections_of("R1")] == ["R1b"]
    assert len(current.history) == 3
    assert current.gaps(TimeInterval(at(2027, 1, 1), at(2027, 1, 4))) == (TimeInterval(at(2027, 1, 3), at(2027, 1, 4)),)
    with pytest.raises(ForwardValidationError, match="overlap"):
        metered_quantity([*readings[:2], MeterReading("R9", day, mwh(1), at(2027, 1, 4))])


def test_minimum_commitments_report_shortfall_without_prejudging_open_periods():
    commitments = monthly_commitments(2027, QuantityAmount(10_000, "t"), months=(1, 2, 3))
    deliveries = [(date(2027, 1, 10), QuantityAmount(6_000, "t")), (date(2027, 1, 20), QuantityAmount(3_000, "t")),
                  (date(2027, 2, 5), QuantityAmount(4_000, "t"))]
    jan, feb, mar = evaluate_commitments(commitments, deliveries, as_of=date(2027, 2, 15))
    assert jan.met is False and jan.shortfall == QuantityAmount(1_000, "t")
    assert feb.met is None and feb.shortfall == QuantityAmount(6_000, "t")
    assert mar.delivered is None and mar.shortfall is None and mar.met is None


def test_quantity_elections_follow_the_right():
    right = QuantityElectionRight("TRANCHE-1", "BUYER", at(2027, 3, 1),
                                  QuantityRange(QuantityAmount(50_000, "bbl"), QuantityAmount(100_000, "bbl")),
                                  default=QuantityAmount(75_000, "bbl"), amendable=True)
    elections = [
        QuantityElection("E1", "TRANCHE-1", "SELLER", at(2027, 2, 1), QuantityAmount(60_000, "bbl")),
        QuantityElection("E2", "TRANCHE-1", "BUYER", at(2027, 2, 2), QuantityAmount(90_000, "bbl")),
        QuantityElection("E3", "TRANCHE-1", "BUYER", at(2027, 2, 3), QuantityAmount(80_000, "bbl")),
        QuantityElection("E4", "TRANCHE-1", "BUYER", at(2027, 2, 4), None),
    ]
    result = resolve_quantity_election(right, elections, as_of=at(2027, 3, 2))
    assert result.status is ElectionStatus.ELECTED and result.quantity == QuantityAmount(80_000, "bbl")
    assert [(o.election.election_id, o.accepted) for o in result.history] == [
        ("E1", False), ("E2", True), ("E3", True), ("E4", False)]
    assert resolve_quantity_election(right, [], as_of=at(2027, 2, 1)).status is ElectionStatus.PENDING
    assert resolve_quantity_election(right, [], as_of=at(2027, 3, 2)).quantity == QuantityAmount(75_000, "bbl")
    lapsed = resolve_quantity_election(replace(right, default=None), [], as_of=at(2027, 3, 2))
    assert lapsed.status is ElectionStatus.LAPSED and lapsed.bounds == (right.limits.minimum, right.limits.maximum)


# -- 8.5 amendments -------------------------------------------------------------


def _amend(ledger, aid, kind, period, qty, day, to=None):
    return ledger.record(QuantityAmendment(aid, kind, period, QuantityAmount(qty, "t"), at(2027, 1, day), to))


def test_amendment_ledger_keeps_original_contracted_and_delivered_apart():
    K = QuantityAmendmentKind
    ledger = QuantityLedger("L1", {m: QuantityAmount(10_000, "t") for m in ("2027-01", "2027-02", "2027-03")})
    ledger = _amend(ledger, "A1", K.INCREASE, "2027-01", 2_000, 2)
    ledger = _amend(ledger, "A2", K.DELIVERY, "2027-01", 9_000, 31)
    ledger = _amend(ledger, "A3", K.SHORTFALL, "2027-01", 3_000, 31)
    ledger = _amend(ledger, "A4", K.CARRY_FORWARD, "2027-01", 3_000, 31, "2027-02")
    ledger = _amend(ledger, "A5", K.PARTIAL_TERMINATION, "2027-03", 4_000, 15)
    ledger = _amend(ledger, "A6", K.REVISED_NOMINATION, "2027-02", 12_500, 20)
    ledger = _amend(ledger, "A7", K.FINAL_MEASUREMENT, "2027-01", 8_950, 25)

    assert ledger.original() == QuantityAmount(30_000, "t")
    assert ledger.contracted() == QuantityAmount(28_000, "t")
    jan, feb = ledger.position("2027-01"), ledger.position("2027-02")
    assert jan.original == QuantityAmount(10_000, "t") and jan.contracted == QuantityAmount(9_000, "t")
    assert jan.delivered == QuantityAmount(9_000, "t") and jan.settled == QuantityAmount(8_950, "t")
    assert feb.contracted == QuantityAmount(13_000, "t") and feb.nominated == QuantityAmount(12_500, "t")
    assert ledger.contracted("2027-01", as_of=at(2027, 1, 10)) == QuantityAmount(12_000, "t")
    assert ledger.contracted(as_of=at(2027, 1, 1)) == ledger.original()
    assert [e.amendment_id for e in ledger.history("2027-02")] == ["A4", "A6"]


def test_amendment_rules_are_enforced():
    K = QuantityAmendmentKind
    ledger = QuantityLedger("L2", {"Q1": QuantityAmount(100, "t"), "Q2": QuantityAmount(100, "t")})
    with pytest.raises(ForwardValidationError, match="does not permit"):
        _amend(ledger, "B1", K.BRING_FORWARD, "Q2", 10, 1, "Q1")
    with pytest.raises(ForwardValidationError, match="later period"):
        _amend(ledger, "B2", K.CARRY_FORWARD, "Q2", 10, 1, "Q1")
    allowed = QuantityLedger("L3", {"Q1": QuantityAmount(100, "t"), "Q2": QuantityAmount(100, "t")},
                             allow_bring_forward=True)
    assert _amend(allowed, "B3", K.BRING_FORWARD, "Q2", 10, 1, "Q1").contracted("Q1") == QuantityAmount(110, "t")
    delivered = _amend(ledger, "B4", K.DELIVERY, "Q1", 80, 1)
    with pytest.raises(ForwardValidationError, match="undelivered"):
        _amend(delivered, "B5", K.REDUCTION, "Q1", 30, 2)
    short = _amend(delivered, "B6", K.SHORTFALL, "Q1", 20, 2)
    with pytest.raises(ForwardValidationError, match="shortfall"):
        _amend(short, "B7", K.REPLACEMENT, "Q1", 25, 3, "Q2")
    replaced = _amend(short, "B8", K.REPLACEMENT, "Q1", 20, 3, "Q2")
    assert replaced.position("Q1").outstanding_shortfall.is_zero()
    assert replaced.contracted("Q2") == QuantityAmount(120, "t")
    realloc = _amend(ledger, "B9", K.REALLOCATION, "Q2", 40, 1, "Q1")
    assert realloc.contracted() == ledger.contracted()
    with pytest.raises(ForwardValidationError, match="already recorded"):
        _amend(realloc, "B9", K.INCREASE, "Q1", 1, 2)
    assert ledger.entries == ()
