"""Leg evaluation: one period at a time, gross, never seeing the other legs."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from commodex.core.calendar.holidays import HolidayCalendar
from commodex.instruments.base.references import BenchmarkReference
from commodex.instruments.cashflows.schedules.payment_lags import PaymentLag
from commodex.instruments.observables.types import CommodityReference
from commodex.instruments.specifications.types import SpecificationReference
from commodex.instruments.swaps.base import SwapInstrument, SwapLeg
from commodex.instruments.swaps.enums import AmountStatus, FeeKind
from commodex.instruments.swaps.exceptions import (
    InvalidSwapLegError,
    InvalidSwapPriceRuleError,
    InvalidSwapTermsError,
)
from commodex.instruments.swaps.legs import (
    fees,
    financing,
    fixed,
    floating,
    formula,
    total_return,
)
from commodex.instruments.swaps.legs.base import (
    WEEKENDS_ONLY,
    LegInputs,
    evaluate_leg,
    evaluate_period,
)
from commodex.instruments.swaps.terms import (
    PeriodicFee,
    SwapFee,
    SwapFxTerms,
    SwapSettlementTerms,
)
from commodex.instruments.swaps.types import LegQuantityRule, LegRounding, LegSchedule

SPEC = SpecificationReference(specification_id="SYNTHETIC.SWAP")
BRENT = CommodityReference(commodity_id="BRENT")
DATED = BenchmarkReference(benchmark_id="SYN.DATED", currency="USD", unit="bbl")
WTI = BenchmarkReference(benchmark_id="SYN.WTI", currency="USD", unit="bbl")
SOFR = BenchmarkReference(benchmark_id="SYN.SOFR", currency="USD")
INDEX = BenchmarkReference(benchmark_id="SYN.INDEX", currency="USD")
LAG = PaymentLag(offset=5)


def weekdays(start: date, end: date):
    days = (end - start).days + 1
    return [d for d in (start + timedelta(days=i) for i in range(days)) if d.weekday() < 5]


def leg(rule, *, leg_id="L", payer="payer", receiver="receiver", quantity="1000", unit="bbl", currency="USD",
        frequency="monthly", commodity=BRENT, rounding=None, quantity_rule=None):
    return SwapLeg(leg_id=leg_id, payer=payer, receiver=receiver, commodity=commodity, price_rule=rule,
                   quantity_rule=quantity_rule or LegQuantityRule(
                       kind="notional" if rule.kind in ("financing", "total_return") else "constant",
                       unit=unit, quantity=quantity),
                   schedule=LegSchedule(frequency=frequency, payment_lag=LAG), payment_currency=currency,
                   rounding=rounding or LegRounding())


def periods(the_leg, start=date(2027, 1, 1), end=date(2027, 12, 31)):
    return the_leg.periods(start, end)


class TestFixed:
    def test_one_price(self) -> None:
        the_leg = leg(fixed.fixed_rule(currency="USD", price="70.25"))
        (amount,) = evaluate_leg(the_leg, periods(the_leg)[:1])
        assert amount.amount == D("70250.00") and amount.status is AmountStatus.RESOLVED
        assert amount.payer.value == "payer" and amount.signed_for("payer") == D("-70250.00")

    def test_per_period_stepped_and_escalating(self) -> None:
        per = fixed.FixedPriceSchedule(kind="per_period", period_prices=[
            fixed.PeriodPrice(period_start=date(2027, m, 1), price=f"7{m}") for m in (1, 2, 3)])
        the_leg = leg(fixed.fixed_rule(currency="USD", schedule=per))
        q1 = periods(the_leg, end=date(2027, 3, 31))
        assert [a.price for a in evaluate_leg(the_leg, q1)] == [D(71), D(72), D(73)]
        with pytest.raises(InvalidSwapPriceRuleError, match="missing 2027-04-01"):
            periods(the_leg, end=date(2027, 4, 30))
        stepped = fixed.FixedPriceSchedule(kind="stepped", steps=[
            fixed.PriceStep(effective_from=date(2027, 1, 1), price="70"),
            fixed.PriceStep(effective_from=date(2027, 7, 1), price="75")])
        the_leg = leg(fixed.fixed_rule(currency="USD", schedule=stepped))
        prices = [a.price for a in evaluate_leg(the_leg, periods(the_leg))]
        assert prices[5:7] == [D(70), D(75)]
        escalating = fixed.FixedPriceSchedule(kind="escalating", base_price="100", escalation_rate="0.03",
                                              escalation_from=date(2027, 1, 1))
        the_leg = leg(fixed.fixed_rule(currency="USD", schedule=escalating), frequency="annual")
        prices = [a.price for a in evaluate_leg(the_leg, periods(the_leg, end=date(2029, 12, 31)))]
        assert prices == [D(100), D("103.00"), D("106.0900")]  # compounded annually


class TestFloating:
    JAN = weekdays(date(2027, 1, 1), date(2027, 1, 31))

    def test_full_average_is_resolved(self) -> None:
        values = {d: D(70) + D(d.day % 3) for d in self.JAN}
        the_leg = leg(floating.floating_rule(currency="USD", benchmarks=[DATED], averaging="arithmetic_mean",
                                             differential="1.50"))
        amount = evaluate_period(the_leg, periods(the_leg)[0], LegInputs(fixings={"SYN.DATED": values}))
        mean = sum(values.values()) / len(values)
        assert amount.status is AmountStatus.RESOLVED and amount.price == mean + D("1.50")
        assert amount.observations[0].expected == tuple(self.JAN)
        assert amount.amount == (amount.price * 1000).quantize(D("0.01"))

    def test_partial_average_is_provisional_and_none_is_unresolved(self) -> None:
        the_leg = leg(floating.floating_rule(currency="USD", benchmarks=[DATED], averaging="arithmetic_mean"))
        period = periods(the_leg)[0]
        partial = evaluate_period(the_leg, period, LegInputs(fixings={"SYN.DATED": {d: D(70) for d in self.JAN[:10]}}))
        assert partial.status is AmountStatus.PROVISIONAL and not partial.final and partial.amount == D("70000.00")
        assert len(partial.missing) == 11 and partial.missing[0] == f"fixing:SYN.DATED@{self.JAN[10].isoformat()}"
        none = evaluate_period(the_leg, period, LegInputs())
        assert none.status is AmountStatus.UNRESOLVED and none.amount is None

    def test_single_fixing_negative_price_and_spread(self) -> None:
        last = self.JAN[-1]
        the_leg = leg(floating.floating_rule(currency="USD", benchmarks=[DATED, WTI], weights=["1", "-1"]))
        amount = evaluate_period(the_leg, periods(the_leg)[0], LegInputs(fixings={
            "SYN.DATED": {last: D("68.00")}, "SYN.WTI": {last: D("71.50")}}))
        assert amount.price == D("-3.50") and amount.amount == D("-3500.00")
        assert amount.signed_for("payer") == D("3500.00")  # a negative price flows from receiver to payer

    def test_weighted_average_needs_the_weights(self) -> None:
        the_leg = leg(floating.floating_rule(currency="USD", benchmarks=[DATED], averaging="volume_weighted_mean"))
        fixings = {"SYN.DATED": {d: D(70) for d in self.JAN}}
        assert evaluate_period(the_leg, periods(the_leg)[0], LegInputs(fixings=fixings)).status \
            is AmountStatus.UNRESOLVED
        weighted = LegInputs(fixings=fixings, weights={"SYN.DATED": {d: D(1) for d in self.JAN}})
        assert evaluate_period(the_leg, periods(the_leg)[0], weighted).price == D(70)


class TestFormula:
    def test_oil_linked_with_a_lagged_window_and_conversion(self) -> None:
        brent = formula.FormulaComponent(benchmark=DATED, weight="0.1485", lag_months=3, window_months=6,
                                         averaging="arithmetic_mean")
        hub = formula.FormulaComponent(benchmark=WTI, weight="0.5", conversion_factor="0.172",
                                       conversion_basis="synthetic contract clause 4: bbl to MMBtu")
        the_formula = formula.FormulaDefinition(formula_id="SYN.OIL.LINKED", components=(brent, hub), constant="0.50")
        the_leg = leg(formula.formula_rule(currency="USD", formula=the_formula), unit="MMBtu")
        april = periods(the_leg)[3]
        # Brent: six months ending three months before April (July-December 2026); WTI: April itself
        assert (april.fixing_start, april.fixing_end) == (date(2026, 7, 1), date(2027, 4, 30))
        inputs = LegInputs(fixings={"SYN.DATED": {d: D(80) for d in weekdays(date(2026, 7, 1), date(2026, 12, 31))},
                                    "SYN.WTI": {date(2027, 4, 30): D(70)}})
        amount = evaluate_period(the_leg, april, inputs)
        assert amount.price == D("0.50") + D("0.1485") * 80 + D("0.5") * D("0.172") * 70
        with pytest.raises(InvalidSwapPriceRuleError, match="basis"):
            formula.FormulaComponent(benchmark=WTI, conversion_factor="0.172")


class TestTotalReturnAndFinancing:
    def test_total_return_on_a_notional(self) -> None:
        the_leg = leg(total_return.total_return_rule(currency="USD", index=INDEX, initial_level="100"),
                      quantity="1000000", unit="USD", frequency="quarterly")
        q1, q2 = periods(the_leg)[:2]
        inputs = LegInputs(fixings={"SYN.INDEX": {date(2027, 3, 31): D(105), date(2027, 6, 30): D("99.75")}})
        first, second = evaluate_period(the_leg, q1, inputs), evaluate_period(the_leg, q2, inputs)
        assert first.amount == D("50000.00")  # 1,000,000 x (105 / 100 - 1)
        assert second.amount == D("-50000.00")  # 1,000,000 x (99.75 / 105 - 1): the receiver pays

    def test_fixed_and_floating_financing(self) -> None:
        fixed_rate = leg(financing.financing_rule(currency="USD", rate="0.05", day_count_convention="ACT/360"),
                         commodity=None, quantity="10000000", unit="USD", frequency="quarterly")
        assert evaluate_period(fixed_rate, periods(fixed_rate)[0]).amount == D("125000.00")  # 90 days
        floating_rate = leg(financing.financing_rule(currency="USD", benchmark=SOFR, spread="0.0025",
                                                     day_count_convention="ACT/360"),
                            commodity=None, quantity="10000000", unit="USD", frequency="quarterly")
        amount = evaluate_period(floating_rate, periods(floating_rate)[0],
                                 LegInputs(fixings={"SYN.SOFR": {date(2027, 1, 1): D("0.0475")}}))
        assert amount.price == D("0.0500") and amount.amount == D("125000.00")  # reset on the first fixing day


class TestFixingConventions:
    def test_weekday_fixing_is_flagged_and_a_named_calendar_is_recorded(self) -> None:
        the_leg = leg(floating.floating_rule(currency="USD", benchmarks=[DATED], averaging="arithmetic_mean"))
        jan = periods(the_leg)[0]
        days = weekdays(date(2027, 1, 1), date(2027, 1, 31))
        fixings = {"SYN.DATED": dict.fromkeys(days, D(70))}
        bare = evaluate_period(the_leg, jan, LegInputs(fixings=fixings))
        assert bare.observations[0].fixing_calendar == WEEKENDS_ONLY and bare.warnings
        calendar = HolidayCalendar("SYN.CAL")
        mismatched = evaluate_period(the_leg, jan, LegInputs(fixings=fixings, fixing_calendar=calendar))
        assert mismatched.observations[0].fixing_calendar == "SYN.CAL"
        assert "scheduled on fixing calendar weekends_only" in mismatched.warnings[0]
        jan_on_calendar = the_leg.periods(date(2027, 1, 1), date(2027, 12, 31), fixing_calendar=calendar)[0]
        assert jan_on_calendar.fixing_calendar == "SYN.CAL"
        named = evaluate_period(the_leg, jan_on_calendar, LegInputs(fixings=fixings, fixing_calendar=calendar))
        assert not named.warnings

    def test_single_fixing_day_is_configurable(self) -> None:
        jan_fixings = {"SYN.DATED": {date(2027, 1, 1): D(60), date(2027, 1, 29): D(80)}}
        last = leg(floating.floating_rule(currency="USD", benchmarks=[DATED]))
        first = leg(floating.floating_rule(currency="USD", benchmarks=[DATED], fixing_day="first"))
        assert evaluate_period(last, periods(last)[0], LegInputs(fixings=jan_fixings)).price == D(80)
        assert evaluate_period(first, periods(first)[0], LegInputs(fixings=jan_fixings)).price == D(60)
        with pytest.raises(InvalidSwapPriceRuleError):
            floating.floating_rule(currency="USD", benchmarks=[DATED], fixing_day="middle")

    def test_compounding_in_arrears(self) -> None:
        the_leg = leg(financing.financing_rule(currency="USD", benchmark=SOFR, day_count_convention="ACT/360",
                                               compounding=True),
                      commodity=None, quantity="10000000", unit="USD")
        jan = periods(the_leg)[0]
        days = weekdays(date(2027, 1, 1), date(2027, 1, 31))
        full = evaluate_period(the_leg, jan, LegInputs(fixings={"SYN.SOFR": dict.fromkeys(days, D("0.05"))}))
        factor = D(1)
        for i, day in enumerate(days):  # each rate runs to the next fixing day; Friday covers the weekend
            following = days[i + 1] if i + 1 < len(days) else date(2027, 2, 1)
            factor *= 1 + D("0.05") * (following - day).days / 360
        assert full.status is AmountStatus.RESOLVED
        assert full.price == (factor - 1) * 360 / 31 and full.price > D("0.05")
        partial = evaluate_period(the_leg, jan, LegInputs(fixings={"SYN.SOFR": {days[0]: D("0.05")}}))
        assert partial.status is AmountStatus.PROVISIONAL
        assert evaluate_period(the_leg, jan).status is AmountStatus.UNRESOLVED
        with pytest.raises(InvalidSwapPriceRuleError):
            bad = leg(financing.financing_rule(currency="USD", benchmark=SOFR, day_count_convention="30E/360",
                                               compounding=True), commodity=None, quantity="1", unit="USD")
            evaluate_period(bad, periods(bad)[0], LegInputs(fixings={"SYN.SOFR": {days[0]: D("0.05")}}))

    def test_total_return_starts_from_the_previous_fixing_day(self) -> None:
        the_leg = leg(total_return.total_return_rule(currency="USD", index=INDEX, initial_level="100"),
                      quantity="1000000", unit="USD", frequency="quarterly")
        q2 = periods(the_leg)[1]
        # Q2 starts from the level on 31 March exactly, the fixing day before 1 April; 30 March is ignored.
        inputs = LegInputs(fixings={"SYN.INDEX": {date(2027, 3, 30): D(100), date(2027, 3, 31): D(500),
                                                  date(2027, 6, 30): D(110)}})
        amount = evaluate_period(the_leg, q2, inputs)
        assert amount.observations[0].used == (date(2027, 3, 31),) and amount.amount == D("-780000.00")
        missing = evaluate_period(the_leg, q2, LegInputs(fixings={"SYN.INDEX": {date(2027, 3, 30): D(100),
                                                                                 date(2027, 6, 30): D(110)}}))
        assert missing.status is AmountStatus.UNRESOLVED and missing.observations[0].missing == (date(2027, 3, 31),)


class TestCurrencyRoundingAndQuantity:
    def test_quanto_and_floating_conversion(self) -> None:
        the_leg = leg(fixed.fixed_rule(currency="USD", price="70"), currency="EUR")
        period = periods(the_leg)[0]
        with pytest.raises(InvalidSwapTermsError, match="conversion terms"):
            evaluate_period(the_leg, period)
        quanto = SwapFxTerms(kind="quanto_fixed", base="EUR", quote="USD", fixed_rate="1.25")
        assert evaluate_period(the_leg, period, fx=quanto).amount == D("56000.00")  # 70,000 USD / 1.25
        floating_fx = SwapFxTerms(kind="floating_fixing", base="EUR", quote="USD", fixing_source="SYN.FX")
        unresolved = evaluate_period(the_leg, period, fx=floating_fx)
        assert unresolved.status is AmountStatus.UNRESOLVED and unresolved.missing == ("fx:EUR/USD@2027-02-03",)
        resolved = evaluate_period(the_leg, period, LegInputs(fx_rates={"EUR/USD": {date(2027, 2, 3): D("1.12")}}),
                                   fx=floating_fx)
        assert resolved.amount == D("62500.00") and resolved.price_amount == D(70000)

    def test_amounts_round_to_the_payment_currency(self) -> None:
        the_leg = leg(fixed.fixed_rule(currency="JPY", price="10000.6"), currency="JPY", quantity="1")
        assert evaluate_period(the_leg, periods(the_leg)[0]).amount == D(10001)

    def test_production_linked_quantity_waits_for_the_report(self) -> None:
        production = LegQuantityRule(kind="production_linked", unit="bbl", production_key="SYN.FIELD", share="0.5")
        the_leg = leg(fixed.fixed_rule(currency="USD", price="70"), quantity_rule=production)
        period = periods(the_leg)[0]
        waiting = evaluate_period(the_leg, period)
        assert waiting.status is AmountStatus.UNRESOLVED and waiting.missing == ("volume:SYN.FIELD@2027-01-01/2027-01-31",)
        assert evaluate_period(the_leg, period, LegInputs(volumes={"SYN.FIELD@2027-01-01/2027-01-31": "2000"})).amount == D("70000.00")

    def test_a_leg_only_evaluates_its_own_periods(self) -> None:
        one, other = leg(fixed.fixed_rule(currency="USD", price="70")), leg(
            fixed.fixed_rule(currency="USD", price="71"), leg_id="OTHER")
        with pytest.raises(InvalidSwapLegError, match="belongs to leg OTHER"):
            evaluate_period(one, periods(other)[0])


class TestFees:
    def test_upfront_periodic_and_termination(self) -> None:
        fixed_leg = leg(fixed.fixed_rule(currency="USD", price="70"), payer="fixed_payer", receiver="floating_payer")
        floating_leg = leg(floating.floating_rule(currency="USD", benchmarks=[DATED]), leg_id="F",
                           payer="floating_payer", receiver="fixed_payer")
        swap = SwapInstrument(
            instrument_id="S", specification=SPEC, trade_date=date(2026, 12, 1), effective_date=date(2027, 1, 1),
            termination_date=date(2027, 3, 31), legs=(fixed_leg, floating_leg), settlement_terms=SwapSettlementTerms(),
            fees=(SwapFee(fee_id="UP", kind="upfront", payer="fixed_payer", receiver="floating_payer", amount="5000",
                          currency="USD", payment_date=date(2027, 1, 5)),
                  SwapFee(fee_id="TERM", kind="termination", payer="fixed_payer", receiver="floating_payer",
                          amount="20000", currency="USD", payment_date=date(2027, 3, 31)),
                  PeriodicFee(fee_id="BROKER", payer="fixed_payer", receiver="floating_payer", currency="USD",
                              leg_id="L", rate_per_unit="0.02", kind="brokerage")))
        amounts = fees.fee_amounts(swap)
        upfront, termination, *periodic = amounts
        assert upfront.status is AmountStatus.RESOLVED and upfront.amount == D("5000.00")
        assert termination.status is AmountStatus.CONTINGENT and termination.amount is None
        assert [p.amount for p in periodic] == [D("20.00")] * 3 and periodic[0].kind is FeeKind.BROKERAGE
        terminated = fees.fee_amounts(swap, terminated_on=date(2027, 2, 15))[1]
        assert terminated.status is AmountStatus.RESOLVED and terminated.amount == D("20000.00")
