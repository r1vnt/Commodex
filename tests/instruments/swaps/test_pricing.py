"""Floating prices (section 9): averaging, futures-based pricing, common pricing, formulas, lags,
conversion, rounding and disruption."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest

from commodex.instruments.base.references import BenchmarkReference
from commodex.instruments.base.support.physical import PhysicalFactor
from commodex.instruments.cashflows.schedules.payment_lags import PaymentLag
from commodex.instruments.observables.fixings.pinned import ContractListing
from commodex.instruments.observables.types import CommodityReference
from commodex.instruments.specifications.types import SpecificationReference
from commodex.instruments.swaps.contracts.basis import basis_swap
from commodex.instruments.swaps.contracts.common import (
    build_leg,
    constant_quantity,
    settlements_by_payment_date,
)
from commodex.instruments.swaps.contracts.fixed_floating import fixed_floating_swap
from commodex.instruments.swaps.enums import AmountStatus, CommonPricing
from commodex.instruments.swaps.exceptions import (
    InvalidSwapPriceRuleError,
    InvalidSwapTermsError,
    PartialAverageError,
)
from commodex.instruments.swaps.legs.base import LegInputs, evaluate_period
from commodex.instruments.swaps.legs.floating import floating_rule
from commodex.instruments.swaps.legs.formula import (
    FormulaComponent,
    FormulaDefinition,
    formula_rule,
)
from commodex.instruments.swaps.pricing.averaging import (
    WeightBasis,
    day_weights,
    split_average,
    weighted_average,
)
from commodex.instruments.swaps.pricing.common_pricing import pricing_days
from commodex.instruments.swaps.pricing.conversion import (
    ConversionKind,
    convert_in_order,
)
from commodex.instruments.swaps.pricing.disruption import (
    BenchmarkCessation,
    FallbackStep,
    FallbackTerms,
    MethodChange,
    PublishedFixing,
    resolve_fixings,
)
from commodex.instruments.swaps.pricing.formulas import (
    SlopeBand,
    TermShape,
    evaluate_terms,
)
from commodex.instruments.swaps.pricing.futures_based import (
    FuturesPriceRule,
    pin_schedule,
    revise_schedule,
)
from commodex.instruments.swaps.pricing.lagged import LaggedAverage
from commodex.instruments.swaps.pricing.references import PriceReference
from commodex.instruments.swaps.terms import SwapFxTerms, SwapSettlementTerms
from commodex.instruments.swaps.types import LegRounding, LegSchedule

SPEC = SpecificationReference(specification_id="SYNTHETIC.SWAP")
BRENT = CommodityReference(commodity_id="BRENT")
DATED = BenchmarkReference(benchmark_id="SYN.DATED", currency="USD", unit="bbl")
WTI = BenchmarkReference(benchmark_id="SYN.WTI", currency="USD", unit="bbl")
MONTHLY = LegSchedule(frequency="monthly", payment_lag=PaymentLag(offset=5))
DATES = {"specification": SPEC, "trade_date": date(2026, 12, 1), "effective_date": date(2027, 1, 1)}


class Calendar:
    """A synthetic publication calendar: weekdays except the stated holidays."""

    def __init__(self, calendar_id: str, holidays=()):
        self.calendar_id, self.holidays = calendar_id, set(holidays)

    def is_business_day(self, day: date) -> bool:
        return day.weekday() < 5 and day not in self.holidays

    def is_holiday(self, day: date) -> bool:
        return day in self.holidays


def weekdays(start: date, end: date) -> list[date]:
    return [d for d in (start + timedelta(days=i) for i in range((end - start).days + 1)) if d.weekday() < 5]


JANUARY = weekdays(date(2027, 1, 1), date(2027, 1, 31))


def at(day: date, hour: int = 18) -> datetime:
    return datetime(day.year, day.month, day.day, hour, tzinfo=UTC)


class TestAveraging:
    def test_twelve_of_twenty_known_is_sixty_percent_fixed(self) -> None:
        days = JANUARY[:20]
        partial = split_average(days, dict.fromkeys(days[:12], D(72)))
        assert (partial.m, partial.n, partial.known_average) == (12, 20, D(72))
        assert partial.fixed_fraction == D("0.6") and not partial.final
        assert partial.implied_average(D(80)) == D("75.2")  # 0.6 x 72 + 0.4 x 80
        with pytest.raises(PartialAverageError, match="12 of 20"):
            _ = partial.settlement_price
        complete = split_average(days, dict.fromkeys(days, D(72)))
        assert complete.final and complete.settlement_price == D(72)

    def test_weights_by_days_volume_and_hours(self) -> None:
        friday, monday = date(2027, 1, 8), date(2027, 1, 11)
        assert day_weights([friday, monday], date(2027, 1, 11)) == {friday: D(3), monday: D(1)}
        prices = {friday: D(70), monday: D(74)}
        assert weighted_average(prices, basis="days", window_end=monday) == D(71)  # (3 x 70 + 74) / 4
        assert weighted_average(prices, basis="volume", weights={friday: D(1), monday: D(3)}) == D(73)
        assert weighted_average(prices, basis="hours", weights={friday: D(24), monday: D(24)}) == D(72)
        # volumes still to be reported: the fixed share of the period is unknown
        partial = split_average([friday, monday], {friday: D(70)}, basis=WeightBasis.VOLUME, weights={friday: D(1)})
        assert partial.fixed_fraction is None and partial.known_average == D(70)
        with pytest.raises(InvalidSwapPriceRuleError, match="remaining weights"):
            partial.implied_average(D(74))

    def test_rounding_at_the_fixing_and_the_average(self) -> None:
        from commodex.instruments.swaps.pricing.rounding import RoundingStep

        prices = {date(2027, 1, 4): D("70.005"), date(2027, 1, 5): D("70.001"), date(2027, 1, 6): D("70.001")}
        assert weighted_average(prices) == D("70.00233333333333333333333333")
        steps = (RoundingStep(point="fixing", places=2), RoundingStep(point="average", places=2))
        assert weighted_average(prices, rounding=steps) == D("70.00")  # (70.01 + 70.00 + 70.00) / 3 = 70.0033


class TestLaggedAverages:
    def test_six_one_three(self) -> None:
        lag = LaggedAverage.parse("6-1-3")
        assert lag.notation == "6-1-3" and lag.block(date(2027, 2, 10)) == (date(2027, 1, 1), date(2027, 3, 31))
        # January to March prices on June to November: December is the one-month lag
        expected = (date(2026, 6, 1), date(2026, 11, 30))
        assert lag.window(date(2027, 1, 1), date(2027, 1, 31)) == expected
        assert lag.window(date(2027, 3, 1), date(2027, 3, 31)) == expected  # the price holds for three months
        assert lag.window(date(2027, 4, 1), date(2027, 4, 30)) == (date(2026, 9, 1), date(2027, 2, 28))
        with pytest.raises(InvalidSwapPriceRuleError, match="crosses"):
            lag.window(date(2027, 3, 1), date(2027, 4, 30))
        with pytest.raises(InvalidSwapPriceRuleError, match="window-lag-hold"):
            LaggedAverage.parse("6/1/3")

    def test_a_leg_on_a_six_one_three_price(self) -> None:
        rule = floating_rule(currency="USD", benchmarks=[DATED], averaging="arithmetic_mean",
                             **LaggedAverage.parse("6-1-3").rule_terms())
        leg = build_leg(leg_id="OIL", payer="payer", receiver="receiver", rule=rule,
                        quantity_rule=constant_quantity("1000", "bbl"), schedule=MONTHLY, currency="USD",
                        commodity=BRENT)
        feb = leg.periods(date(2027, 1, 1), date(2027, 6, 30))[1]
        assert (feb.fixing_start, feb.fixing_end) == (date(2026, 6, 1), date(2026, 11, 30))
        fixings = {"SYN.DATED": dict.fromkeys(weekdays(date(2026, 6, 1), date(2026, 11, 30)), D(75))}
        assert evaluate_period(leg, feb, LegInputs(fixings=fixings)).amount == D("75000.00")


class TestCommonPricing:
    A = Calendar("SYN.A", holidays=[date(2027, 1, 18)])
    B = Calendar("SYN.B", holidays=[date(2027, 1, 25)])

    def test_the_two_rules_choose_different_days(self) -> None:
        calendars = {"SYN.DATED": self.A, "SYN.WTI": self.B}
        separate = pricing_days(date(2027, 1, 1), date(2027, 1, 31), calendars, CommonPricing.DOES_NOT_APPLY)
        common = pricing_days(date(2027, 1, 1), date(2027, 1, 31), calendars, CommonPricing.APPLIES)
        assert len(separate["SYN.DATED"]) == len(separate["SYN.WTI"]) == 20
        assert common["SYN.DATED"] == common["SYN.WTI"] and len(common["SYN.WTI"]) == 19

    def test_common_pricing_is_a_required_term_and_changes_the_average(self) -> None:
        def swap(rule):
            return basis_swap(instrument_id="BAS-1", **DATES, termination_date=date(2027, 1, 31), commodity=BRENT,
                              first_benchmark=DATED, second_benchmark=WTI, currency="USD", schedule=MONTHLY,
                              quantity="1000", unit="bbl", common_pricing=rule)

        with pytest.raises(InvalidSwapTermsError, match="common pricing"):
            swap(None)
        # DATED is 80 except 90 on 25 January, a WTI holiday; WTI is 77 every day
        fixings = {"SYN.DATED": {d: D(90) if d == date(2027, 1, 25) else D(80) for d in JANUARY},
                   "SYN.WTI": dict.fromkeys(JANUARY, D(77))}
        inputs = LegInputs(fixings=fixings, benchmark_calendars={"SYN.DATED": self.A, "SYN.WTI": self.B})
        separate = settlements_by_payment_date(swap("separate_pricing"), "receiver", inputs)[0]
        common = settlements_by_payment_date(swap("common_pricing"), "receiver", inputs)[0]
        assert separate.net == D("3500.00")  # DATED averages 80.5 over its own 20 days
        assert common.net == D("3000.00")  # 25 January is not a common day: DATED averages 80
        observation = common.amounts[0].observations[0]
        assert len(observation.expected) == 19 and observation.fixing_calendar == "common(SYN.A+SYN.B)"


class TestFuturesBased:
    VENUE = Calendar("SYN.VENUE")
    FEB = ContractListing(instrument_id="SYN.CL.2027-02", product_id="SYN.CL", maturity="2027-02",
                          maturity_start=date(2027, 2, 1), last_trading_date=date(2027, 1, 20))
    MAR = ContractListing(instrument_id="SYN.CL.2027-03", product_id="SYN.CL", maturity="2027-03",
                          maturity_start=date(2027, 3, 1), last_trading_date=date(2027, 2, 19))
    APR = ContractListing(instrument_id="SYN.CL.2027-04", product_id="SYN.CL", maturity="2027-04",
                          maturity_start=date(2027, 4, 1), last_trading_date=date(2027, 3, 22))

    def rule(self, **kw):
        terms = {"benchmark_id": "SYN.CL.NEARBY", "product_id": "SYN.CL", "selection": "nearby",
                 "last_trading_day": "keep_expiring", "settlement_calendar": self.VENUE}
        return FuturesPriceRule(**{**terms, **kw})

    def test_the_last_trading_day_rule_is_explicit(self) -> None:
        chain = (self.FEB, self.MAR, self.APR)
        keep = pin_schedule(self.rule(), date(2027, 1, 1), date(2027, 1, 31), chain)
        roll = pin_schedule(self.rule(last_trading_day="roll_to_next"), date(2027, 1, 1), date(2027, 1, 31), chain)
        expiry = date(2027, 1, 20)
        assert keep.pin_on(expiry).instrument_id == "SYN.CL.2027-02"
        assert roll.pin_on(expiry).instrument_id == "SYN.CL.2027-03"
        assert keep.pin_on(date(2027, 1, 21)).instrument_id == "SYN.CL.2027-03"
        second = pin_schedule(self.rule(nearby=2), date(2027, 1, 1), date(2027, 1, 31), chain)
        assert second.pin_on(date(2027, 1, 4)).instrument_id == "SYN.CL.2027-03"
        assert second.pin_on(date(2027, 1, 21)).instrument_id == "SYN.CL.2027-04"
        with pytest.raises(InvalidSwapPriceRuleError, match="settlement calendar"):
            self.rule(settlement_calendar=None)

    def test_named_month_and_custom_rules(self) -> None:
        chain = (self.FEB, self.MAR, self.APR)
        named = pin_schedule(self.rule(selection="named_month", named_months={"2027-01": "2027-03"}),
                             date(2027, 1, 1), date(2027, 1, 31), chain)
        assert named.contracts == ("SYN.CL.2027-03",)
        last_live = pin_schedule(self.rule(selection="custom", custom_rule=lambda day, live: live[-1]),
                                 date(2027, 1, 1), date(2027, 1, 31), chain)
        assert last_live.contracts == ("SYN.CL.2027-04",)

    def test_prices_come_from_each_pinned_contract_never_a_continuous_series(self) -> None:
        schedule = pin_schedule(self.rule(), date(2027, 1, 1), date(2027, 1, 31), (self.FEB, self.MAR))
        published = {"SYN.CL.2027-02:daily_settlement": dict.fromkeys(JANUARY, D(70)),
                     "SYN.CL.2027-03:daily_settlement": dict.fromkeys(JANUARY[:-1], D(71))}
        series, missing = schedule.series(published)
        assert series[date(2027, 1, 20)] == D(70) and series[date(2027, 1, 21)] == D(71)
        assert missing == ("fixing:SYN.CL.2027-03:daily_settlement@2027-01-29",)
        with pytest.raises(InvalidSwapPriceRuleError, match="continuous series"):
            schedule.series({"SYN.CL": dict.fromkeys(JANUARY, D(70))})
        with pytest.raises(InvalidSwapPriceRuleError, match="never published"):
            PriceReference(benchmark=DATED, source="exchange_settlement", publisher="SYN.VENUE", adjusted=True)

    def test_an_expiry_change_creates_a_new_version_and_keeps_settled_days(self) -> None:
        schedule = pin_schedule(self.rule(), date(2027, 1, 1), date(2027, 1, 31), (self.FEB, self.MAR))
        moved = ContractListing(instrument_id="SYN.CL.2027-02", product_id="SYN.CL", maturity="2027-02",
                                maturity_start=date(2027, 2, 1), last_trading_date=date(2027, 1, 14))
        revised = revise_schedule(schedule, (moved, self.MAR), settled_through=date(2027, 1, 15))
        assert (revised.version, revised.supersedes) == (2, 1)
        assert revised.pin_on(date(2027, 1, 15)).instrument_id == "SYN.CL.2027-02"  # settled: keeps its pin
        assert revised.pin_on(date(2027, 1, 18)).instrument_id == "SYN.CL.2027-03"
        assert schedule.pin_on(date(2027, 1, 18)).instrument_id == "SYN.CL.2027-02"  # the old version is unchanged
        assert revise_schedule(schedule, (self.FEB, self.MAR), settled_through=None) is schedule


class TestFormulas:
    def test_slope_changes_floors_and_caps(self) -> None:
        s_curve = TermShape(slope="0.1", bands=(SlopeBand(threshold="60", slope="0.05"),))
        result = evaluate_terms([s_curve], [D(80)], constant=D("0.5"))
        assert result.value == D("7.5")  # 0.5 + 0.1 x 60 + 0.05 x 20
        assert evaluate_terms([s_curve], [D(50)]).value == D("5.0")
        bounded = TermShape(slope="0.1", floor="40", cap="100")
        assert evaluate_terms([bounded], [D(20)]).value == D("4.0") and evaluate_terms([bounded], [D(20)]).bounded == (
            D(40),)
        assert evaluate_terms([bounded], [D(130)]).value == D("10.0")

    def test_weights_sum_to_the_stated_total(self) -> None:
        a = FormulaComponent(benchmark=DATED, weight="60", averaging="arithmetic_mean")
        b = FormulaComponent(benchmark=WTI, weight="40", averaging="arithmetic_mean")
        FormulaDefinition(formula_id="SYN.BASKET", components=(a, b), weight_total="100")
        with pytest.raises(InvalidSwapPriceRuleError, match="add up to 100"):
            FormulaDefinition(formula_id="SYN.BASKET", components=(a, b), weight_total="1")

    def test_a_floored_oil_linked_leg(self) -> None:
        brent = FormulaComponent(benchmark=DATED, weight="0.1485", floor="40", cap="100",
                                 averaging="arithmetic_mean", **LaggedAverage.parse("6-0-1").rule_terms())
        formula = FormulaDefinition(formula_id="SYN.OIL", components=(brent,), constant="0.50")
        leg = build_leg(leg_id="GAS", payer="payer", receiver="receiver", rule=formula_rule(currency="USD",
                        formula=formula), quantity_rule=constant_quantity("1000", "MMBtu"), schedule=MONTHLY,
                        currency="USD", commodity=BRENT)
        jan = leg.periods(date(2027, 1, 1), date(2027, 1, 31))[0]
        fixings = {"SYN.DATED": dict.fromkeys(weekdays(date(2026, 7, 1), date(2026, 12, 31)), D(30))}
        amount = evaluate_period(leg, jan, LegInputs(fixings=fixings))
        assert amount.price == D("0.50") + D("0.1485") * 40  # Brent at 30 is floored at 40
        assert "max(min(x0, cap0), floor0)" in amount.components["expression"]


class TestConversion:
    HEAT = PhysicalFactor(from_unit="bbl", to_unit="MMBtu", factor=D("5.8"), source="synthetic clause 7",
                          kind="heat_content")

    def test_price_unit_then_quantity_then_currency(self) -> None:
        result = convert_in_order(D(84), "USD/bbl", D(1000), "bbl", target_price_unit="gal",
                                  target_quantity_unit="gal", fx_rate=D("0.9"), target_currency="EUR")
        assert [s.kind for s in result.steps] == [ConversionKind.PRICE_UNIT, ConversionKind.QUANTITY_UNIT,
                                                   ConversionKind.CURRENCY]
        assert result.price == D("1.8") and result.quantity == D(42000) and result.amount == D("75600.0")
        with pytest.raises(InvalidSwapPriceRuleError, match="physical factor"):
            convert_in_order(D(84), "USD/bbl", D(1000), "MMBtu", target_price_unit="MMBtu")
        energy = convert_in_order(D(58), "USD/bbl", D(1000), "MMBtu", target_price_unit="MMBtu", factors=[self.HEAT])
        assert energy.price == D(10) and "synthetic clause 7" in energy.steps[0].basis

    def test_a_leg_priced_per_barrel_on_energy_needs_a_stated_factor(self) -> None:
        def leg(factors=()):
            rule = floating_rule(currency="USD", benchmarks=[DATED], averaging="arithmetic_mean", unit="USD/bbl",
                                 conversion_factors=factors)
            return build_leg(leg_id="GAS", payer="payer", receiver="receiver", rule=rule,
                             quantity_rule=constant_quantity("5800", "MMBtu"), schedule=MONTHLY, currency="USD",
                             commodity=BRENT)

        with pytest.raises(InvalidSwapPriceRuleError, match="physical factor"):
            leg()
        energy = leg([self.HEAT])
        jan = energy.periods(date(2027, 1, 1), date(2027, 1, 31))[0]
        amount = evaluate_period(energy, jan, LegInputs(fixings={"SYN.DATED": dict.fromkeys(JANUARY, D(70))}))
        assert amount.amount == D("70000.00")  # 5,800 MMBtu is 1,000 bbl at $70
        assert amount.conversions[0].startswith("price_unit MMBtu -> bbl")

    def test_fx_on_each_daily_fixing_or_on_the_period(self) -> None:
        days = JANUARY[:2]
        rule = floating_rule(currency="USD", benchmarks=[DATED], averaging="arithmetic_mean")
        leg = build_leg(leg_id="EUR", payer="payer", receiver="receiver", rule=rule,
                        quantity_rule=constant_quantity("1000", "bbl"), schedule=MONTHLY, currency="EUR",
                        commodity=BRENT)
        jan = leg.periods(date(2027, 1, 1), date(2027, 1, 31))[0]
        inputs = LegInputs(fixings={"SYN.DATED": {days[0]: D(60), days[1]: D(100)}},
                           fx_rates={"EUR/USD": {days[0]: D("1.0"), days[1]: D("1.25"), jan.payment_date: D("1.25"),
                                                 date(2027, 2, 3): D("1.25")}},
                           fixing_calendar=Calendar("SYN.TWO", holidays=set(JANUARY[2:])))
        period = SwapFxTerms(kind="floating_fixing", base="EUR", quote="USD", fixing_source="SYN.FX",
                             fixing_offset_days=0)
        daily = SwapFxTerms(kind="floating_fixing", base="EUR", quote="USD", fixing_source="SYN.FX",
                            fixing_offset_days=0, application="daily_fixing")
        on_period = evaluate_period(leg, jan, inputs, fx=period)
        on_days = evaluate_period(leg, jan, inputs, fx=daily)
        assert on_period.amount == D("64000.00")  # average 80 USD, / 1.25
        assert on_days.amount == D("70000.00")  # (60 / 1.0 + 100 / 1.25) / 2 = 70 EUR
        with pytest.raises(InvalidSwapTermsError, match="floating FX fixing"):
            SwapFxTerms(kind="quanto_fixed", base="EUR", quote="USD", fixed_rate="1.1", application="daily_fixing")


class TestRounding:
    def test_rounding_legs_first_or_only_the_net(self) -> None:
        def swap(**options):
            return fixed_floating_swap(instrument_id="RND-1", **DATES, termination_date=date(2027, 1, 31),
                                       commodity=BRENT, benchmark=DATED, currency="USD", schedule=MONTHLY,
                                       fixed_price="1.005", quantity="1", unit="bbl", **options)

        inputs = LegInputs(fixings={"SYN.DATED": dict.fromkeys(JANUARY, D("2.013"))})
        legs_first = settlements_by_payment_date(swap(), "fixed_payer", inputs)[0]
        net_only = settlements_by_payment_date(
            swap(settlement_terms=SwapSettlementTerms(net_rounding="net_only")), "fixed_payer", inputs)[0]
        assert legs_first.net == D("1.00")  # 2.01 - 1.01
        assert net_only.net == D("1.01")  # round(2.013 - 1.005)
        assert legs_first.amounts[0].unrounded_amount == D("1.005")

    def test_nothing_is_rounded_before_the_leg_amount_by_default(self) -> None:
        rounding = LegRounding(fixing_places=1)
        rule = floating_rule(currency="USD", benchmarks=[DATED], averaging="arithmetic_mean")
        leg = build_leg(leg_id="F", payer="payer", receiver="receiver", rule=rule,
                        quantity_rule=constant_quantity("1000", "bbl"), schedule=MONTHLY, currency="USD",
                        commodity=BRENT, rounding=rounding)
        plain = build_leg(leg_id="F", payer="payer", receiver="receiver", rule=rule,
                          quantity_rule=constant_quantity("1000", "bbl"), schedule=MONTHLY, currency="USD",
                          commodity=BRENT)
        jan = leg.periods(date(2027, 1, 1), date(2027, 1, 31))[0]
        inputs = LegInputs(fixings={"SYN.DATED": dict.fromkeys(JANUARY, D("70.04"))})
        assert evaluate_period(plain, jan, inputs).amount == D("70040.00")
        assert evaluate_period(leg, jan, inputs).amount == D("70000.00")  # each fixing rounded to 70.0


class TestDisruption:
    DAYS = JANUARY[:8]
    AS_OF = at(date(2027, 2, 1))

    def record(self, day, value, *, published=None, received=None, version=1, benchmark="SYN.DATED"):
        published = published or at(day)
        return PublishedFixing(benchmark_id=benchmark, day=day, value=value, published_at=published,
                               received_at=received or published, version=version, source="SYN.PRA")

    def test_each_disruption_is_resolved_and_recorded(self) -> None:
        d = self.DAYS
        records = [
            self.record(d[0], D(70)),
            self.record(d[1], D(71), published=at(d[2], 9)),  # published late
            self.record(d[2], D(72)), self.record(d[2], D("72.5"), published=at(d[3]), version=2),  # corrected
            self.record(d[3], D(73)), self.record(d[3], D(99), published=at(d[3] + timedelta(days=10)), version=2),
            self.record(d[4], D(68), benchmark="SYN.WTI"),  # only the alternate published on day 5
            self.record(d[7], D(77), received=at(date(2027, 2, 2))),  # received after the cutoff
        ]
        terms = FallbackTerms(sequence=("alternate_benchmark", "dealer_poll", "calculation_agent"),
                              correction_window_days=2, alternates={"SYN.DATED": ("SYN.WTI", "4")},
                              max_disrupted_days=2)
        report = resolve_fixings("SYN.DATED", d, records, terms, as_of=self.AS_OF,
                                 dealer_quotes={d[5]: [D(74), D(75), D(76)]}, agent_determinations={d[6]: D(76)},
                                 method_changes=[MethodChange(benchmark_id="SYN.DATED", effective=d[0],
                                                              description="synthetic window change")])
        steps = [x.step for x in report.decisions]
        assert steps == [FallbackStep.PUBLISHED, FallbackStep.LATE_PUBLICATION, FallbackStep.CORRECTED,
                         FallbackStep.PUBLISHED, FallbackStep.ALTERNATE_BENCHMARK, FallbackStep.DEALER_POLL,
                         FallbackStep.CALCULATION_AGENT, FallbackStep.UNRESOLVED]
        values = [x.value for x in report.decisions]
        assert values == [D(70), D(71), D("72.5"), D(73), D(72), D(75), D(76), None]
        assert "outside the 2-day correction window" in report.decisions[3].notes[0]
        assert report.decisions[5].decided_by == "dealer poll (3 quotes)"
        assert report.decisions[6].decided_by == "calculation_agent"
        assert report.decisions[1].received_at == at(d[2], 9)
        assert report.referred_to_agent and not report.final  # three disrupted days, two allowed
        assert len(report.method_changes) == 1 and report.unresolved == (d[7],)

    def test_cessation_uses_the_replacement_with_its_spread(self) -> None:
        d = self.DAYS[:2]
        records = [self.record(d[0], D(70)), self.record(d[1], D(66), benchmark="SYN.NEW")]
        cessation = BenchmarkCessation(benchmark_id="SYN.DATED", effective=d[1], replacement_id="SYN.NEW",
                                       spread="1.25", source="synthetic fallback protocol")
        report = resolve_fixings("SYN.DATED", d, records, FallbackTerms(), as_of=self.AS_OF, cessations=[cessation])
        assert report.fixings == {d[0]: D(70), d[1]: D("67.25")}
        assert report.decisions[1].step is FallbackStep.REPLACEMENT_BENCHMARK and report.final

    def test_a_late_price_resolves_only_once_received(self) -> None:
        day = self.DAYS[0]
        late = self.record(day, D(70), published=at(day + timedelta(days=1)), received=at(day + timedelta(days=2)))
        before = resolve_fixings("SYN.DATED", [day], [late], FallbackTerms(), as_of=at(day + timedelta(days=1), 20))
        after = resolve_fixings("SYN.DATED", [day], [late], FallbackTerms(), as_of=self.AS_OF)
        assert before.decisions[0].step is FallbackStep.UNRESOLVED and before.unresolved == (day,)
        assert after.decisions[0].step is FallbackStep.LATE_PUBLICATION and after.fixings[day] == D(70)


def test_a_provisional_average_is_never_payable_as_final() -> None:
    swap = fixed_floating_swap(instrument_id="PRV-1", **DATES, termination_date=date(2027, 1, 31), commodity=BRENT,
                               benchmark=DATED, currency="USD", schedule=MONTHLY, fixed_price="70", quantity="1000",
                               unit="bbl")
    inputs = LegInputs(fixings={"SYN.DATED": dict.fromkeys(JANUARY[:12], D(72))})
    row = settlements_by_payment_date(swap, "fixed_payer", inputs)[0]
    floating = next(a for a in row.amounts if a.leg_id == "FLOATING")
    assert floating.status is AmountStatus.PROVISIONAL and not floating.final
    assert floating.observations[0].fixed_fraction == D(12) / D(len(JANUARY))
