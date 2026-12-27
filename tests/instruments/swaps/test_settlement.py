"""Swap settlement (section 11): period states, netting, corrections, currency and fees."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest

from commodex.core.conventions.settlement.netting import (
    CrossCurrencyNettingRule,
    NettingConvention,
)
from commodex.instruments.base.contract import MasterAgreementReference
from commodex.instruments.base.references import BenchmarkReference
from commodex.instruments.base.types import PartyReference
from commodex.instruments.cashflows import (
    CashFlow,
    CashFlowDirection,
    CashFlowType,
    KnownAmount,
)
from commodex.instruments.cashflows.enums import CashFlowStatus
from commodex.instruments.cashflows.generation.enums import IncrementalChangeKind
from commodex.instruments.cashflows.schedules.payment_lags import PaymentLag
from commodex.instruments.observables.types import CommodityReference
from commodex.instruments.specifications.types import SpecificationReference
from commodex.instruments.swaps.base import SwapTrade
from commodex.instruments.swaps.contracts.common import (
    build_leg,
    build_swap,
    constant_quantity,
)
from commodex.instruments.swaps.contracts.fixed_floating import fixed_floating_swap
from commodex.instruments.swaps.conventions import SwapConventions
from commodex.instruments.swaps.enums import (
    AmountStatus,
    PeriodFixingState,
    SwapPeriodState,
)
from commodex.instruments.swaps.exceptions import (
    InvalidSwapCorrectionError,
    InvalidSwapPaymentError,
    InvalidSwapTermsError,
)
from commodex.instruments.swaps.legs.base import LegInputs, evaluate_period
from commodex.instruments.swaps.legs.fixed import fixed_rule
from commodex.instruments.swaps.legs.floating import floating_rule
from commodex.instruments.swaps.settlement import (
    BrokerFee,
    CloseoutAmount,
    CurrencyArrangement,
    PaymentRecord,
    PeriodCorrection,
    correct_period,
    currency_arrangements,
    determine_periods,
    fee_schedule,
    netting_entries,
    netting_groups,
    off_market_upfront,
    principal_payments,
    supersede_cashflows,
    terminate,
)
from commodex.instruments.swaps.terms import (
    PrincipalExchange,
    SwapFxTerms,
    SwapSettlementTerms,
)
from commodex.instruments.swaps.types import LegSchedule

SPEC = SpecificationReference(specification_id="SYNTHETIC.SWAP")
BRENT = CommodityReference(commodity_id="BRENT")
DATED = BenchmarkReference(benchmark_id="SYN.DATED", currency="USD", unit="bbl")
MONTHLY = LegSchedule(frequency="monthly", payment_lag=PaymentLag(offset=5))
QUARTERLY = LegSchedule(frequency="quarterly", payment_lag=PaymentLag(offset=5))
DATES = {"specification": SPEC, "trade_date": date(2026, 12, 1), "effective_date": date(2027, 1, 1)}


def weekdays(start: date, end: date) -> list[date]:
    return [d for d in (start + timedelta(days=i) for i in range((end - start).days + 1)) if d.weekday() < 5]


def month(m: int) -> list[date]:
    end = (date(2027, m + 1, 1) if m < 12 else date(2028, 1, 1)) - timedelta(days=1)
    return weekdays(date(2027, m, 1), end)


def swap(**overrides):
    terms = {"instrument_id": "SWP-1", **DATES, "termination_date": date(2027, 3, 31), "commodity": BRENT,
             "benchmark": DATED, "currency": "USD", "schedule": MONTHLY, "fixed_price": "70", "quantity": "10000",
             "unit": "bbl"}
    return fixed_floating_swap(**{**terms, **overrides})


def eur_floating_swap():
    """Fixed leg paid in USD; floating leg priced in USD and paid in EUR at a quanto rate of 1.25 USD per EUR."""
    fixed = build_leg(leg_id="FIXED", payer="fixed_payer", receiver="floating_payer",
                      rule=fixed_rule(currency="USD", price="70", unit="bbl"),
                      quantity_rule=constant_quantity("10000", "bbl"), schedule=MONTHLY, currency="USD",
                      commodity=BRENT)
    floating = build_leg(leg_id="FLOATING", payer="floating_payer", receiver="fixed_payer",
                         rule=floating_rule(currency="USD", benchmarks=[DATED], averaging="arithmetic_mean",
                                            unit="bbl"),
                         quantity_rule=constant_quantity("10000", "bbl"), schedule=MONTHLY, currency="EUR",
                         commodity=BRENT)
    terms = SwapSettlementTerms(fx=SwapFxTerms(kind="quanto_fixed", base="EUR", quote="USD", fixed_rate="1.25"))
    return build_swap(instrument_id="SWP-EUR", **DATES, termination_date=date(2027, 3, 31), legs=(fixed, floating),
                      options={"settlement_terms": terms})


def fixings(prices: dict[int, str], partial: dict[int, int] | None = None) -> LegInputs:
    series = {}
    for m, price in prices.items():
        days = month(m)[: (partial or {}).get(m, len(month(m)))]
        series.update(dict.fromkeys(days, D(price)))
    return LegInputs(fixings={"SYN.DATED": series})


class TestPeriodStates:
    def test_periods_move_independently(self) -> None:
        s = swap()
        inputs = fixings({1: "78", 2: "66"}, partial={2: 8})
        jan_float = next(p for p in s.periods("FLOATING"))
        statuses = determine_periods(s, inputs, as_of=date(2027, 2, 15), payments=[
            PaymentRecord(payment_id="P1", leg_id="FLOATING", period_id=jan_float.period_id, amount="780000",
                          currency="USD", paid_on=date(2027, 2, 8)),
        ])
        by = {(str(x.leg_id), i % 3): x for i, x in enumerate(statuses)}
        assert by[("FLOATING", 0)].state is SwapPeriodState.PAID
        assert by[("FIXED", 0)].state is SwapPeriodState.PAYABLE  # determined, its date has come, unpaid
        assert by[("FLOATING", 1)].state is SwapPeriodState.FIXING  # 8 of February's fixings known
        assert by[("FLOATING", 1)].fixing_state is PeriodFixingState.IN_PROGRESS
        assert by[("FLOATING", 2)].state is SwapPeriodState.SCHEDULED
        assert by[("FIXED", 2)].state is SwapPeriodState.DETERMINED  # known, but March has not ended
        assert by[("FIXED", 0)].outstanding == D("700000.00")

    def test_partly_paid_and_refused_payments(self) -> None:
        s = swap()
        inputs = fixings({1: "78"})
        jan = s.periods("FLOATING")[0]

        def pay(amount, **kw):
            record = PaymentRecord(payment_id="P", leg_id=kw.get("leg", "FLOATING"),
                                   period_id=kw.get("period", jan.period_id), amount=amount, currency="USD",
                                   paid_on=date(2027, 2, 8))
            return determine_periods(s, inputs, as_of=date(2027, 2, 15), payments=[record])

        partly = next(x for x in pay("500000") if x.period_id == jan.period_id and x.leg_id == "FLOATING")
        assert partly.state is SwapPeriodState.PARTLY_PAID and partly.outstanding == D("280000.00")
        with pytest.raises(InvalidSwapPaymentError, match="does not have"):
            pay("1", period="FLOATING-2099")
        with pytest.raises(InvalidSwapPaymentError, match="do not fit"):
            pay("900000")
        with pytest.raises(InvalidSwapPaymentError, match="before it is determined"):
            pay("1", period=s.periods("FLOATING")[1].period_id)


class TestNetting:
    def test_legs_with_different_frequencies_net_on_a_shared_date(self) -> None:
        fixed = build_leg(leg_id="FIXED", payer="fixed_payer", receiver="floating_payer",
                          rule=fixed_rule(currency="USD", price="70", unit="bbl"),
                          quantity_rule=constant_quantity("30000", "bbl"), schedule=QUARTERLY, currency="USD",
                          commodity=BRENT)
        floating = build_leg(leg_id="FLOATING", payer="floating_payer", receiver="fixed_payer",
                             rule=floating_rule(currency="USD", benchmarks=[DATED], averaging="arithmetic_mean",
                                                unit="bbl"),
                             quantity_rule=constant_quantity("10000", "bbl"), schedule=MONTHLY, currency="USD",
                             commodity=BRENT)
        s = build_swap(instrument_id="SWP-2", **DATES, termination_date=date(2027, 3, 31), legs=(fixed, floating),
                       options={})
        groups = netting_groups(s, fixings({1: "78", 2: "66", 3: "71"}))
        assert [len(g.lines) for g in groups] == [1, 1, 2]  # January, February, then March with the quarter
        quarter = groups[-1]
        assert quarter.netted and quarter.net == D("-1390000.00")  # floating_payer: 710,000 - 2,100,000
        assert {line.leg_id for line in quarter.lines} == {"FIXED", "FLOATING"}

    def test_a_group_is_payable_only_when_every_leg_is_determined(self) -> None:
        s = swap()
        missing_march = netting_groups(s, fixings({1: "78", 2: "66", 3: "71"}, partial={3: 10}))
        march = missing_march[-1]
        assert not march.payable and march.payments == () and march.net is None
        assert [line.leg_id for line in march.known_gross] == ["FIXED", "FLOATING"]  # floating is an estimate
        assert march.lines[1].status is AmountStatus.PROVISIONAL
        complete = netting_groups(s, fixings({1: "78", 2: "66", 3: "71"}))
        jan = complete[0]
        assert jan.payable and jan.netted and len(jan.payments) == 1
        payment = jan.payments[0]
        assert payment.amount == D("80000.00") and payment.receiver == "fixed_payer"
        assert set(payment.lines) == {("FIXED", s.periods("FIXED")[0].period_id),
                                      ("FLOATING", s.periods("FLOATING")[0].period_id)}

    def test_gross_payment_and_convention_permission(self) -> None:
        inputs = fixings({1: "78", 2: "66", 3: "71"})
        gross = netting_groups(swap(settlement_terms=SwapSettlementTerms(payment_method="gross")), inputs)[0]
        assert not gross.netted and len(gross.payments) == 2 and "gross" in gross.reasons[0]
        agreement = MasterAgreementReference(agreement_id="SYN.ISDA")
        netted = swap(conventions=SwapConventions(agreement=agreement, netting_set="NS-1"))
        trade = SwapTrade(trade_id="T-1", instrument=netted, executed_at=datetime(2026, 12, 1, 12, tzinfo=UTC),
            parties={"fixed_payer": PartyReference(party_id="SYN.BANK"),
                     "floating_payer": PartyReference(party_id="SYN.FUND")})
        refused = NettingConvention(convention_id="SYN.NET", version="1", mode="net_cash")
        allowed = NettingConvention(convention_id="SYN.NET", version="1", mode="net_cash",
                                    contractual_permission=True,
                                    legal_enforceability_assumption="assumed_enforceable",
                                    enforceability_source="synthetic opinion", require_same_commodity=False,
                                    require_same_delivery_location=False, require_same_delivery_period=False)
        no = netting_groups(netted, inputs, trade=trade, convention=refused)[0]
        yes = netting_groups(netted, inputs, trade=trade, convention=allowed)[0]
        assert not no.netted and any("contractual_permission" in r for r in no.reasons)
        assert yes.netted and yes.payments[0].receiver == "SYN.BANK" and yes.key.agreement_id == "SYN.ISDA"
        entries = netting_entries(netted, yes, allowed)
        assert len(entries) == 2 and entries[0].netting_set_id == "NS-1"

    def test_currencies_never_net_without_an_agreed_rule(self) -> None:
        s = eur_floating_swap()
        inputs = fixings({1: "80", 2: "80", 3: "80"})
        separate = netting_groups(s, inputs)
        assert len(separate) == 6 and {g.key.currency for g in separate} == {"USD", "EUR"}
        rule = CrossCurrencyNettingRule(settlement_currency="USD", fx_rates={"EUR": D("1.25")},
                                        fx_reference_id="synthetic netting rate")
        convention = NettingConvention(convention_id="SYN.NET", version="1", mode="net_cash",
                                       contractual_permission=True, require_same_currency=False,
                                       allow_cross_currency_netting=True, cross_currency_rule=rule,
                                       legal_enforceability_assumption="assumed_enforceable",
                                       enforceability_source="synthetic opinion", require_same_commodity=False,
                                       require_same_delivery_location=False, require_same_delivery_period=False,
                                       require_same_legal_agreement=False, require_same_netting_set=False)
        joined = netting_groups(s, inputs, convention=convention)
        assert len(joined) == 3 and joined[0].key.currency == "USD"
        # floating 800,000 USD paid as 640,000 EUR, restated at 1.25: nets to 100,000 against fixed 700,000
        assert joined[0].net == D("100000.00") and "synthetic netting rate" in joined[0].lines[1].fx_basis


    def test_payments_are_created_by_the_swap_payment_engine(self) -> None:
        groups = netting_groups(swap(), fixings({1: "78", 2: "66", 3: "71"}))
        payment = groups[0].payments[0]
        cf = payment.cashflow
        assert cf is not None and cf.cashflow_type is CashFlowType.SWAP_SETTLEMENT
        assert cf.amount.value == payment.amount == D("80000.00")
        assert (cf.payer.party_id, cf.receiver.party_id) == ("floating_payer", "fixed_payer")
        assert "NET-2027-02" in str(cf.cashflow_id) and len(cf.components) == 2
        gross = netting_groups(swap(settlement_terms=SwapSettlementTerms(payment_method="gross")),
                               fixings({1: "78"}))[0]
        assert all(p.cashflow is not None and len(p.lines) == 1 for p in gross.payments)

    def test_net_only_rounding_rounds_the_engine_net_once(self) -> None:
        # 10,000.25 bbl: fixed 700,117.5025 and floating 780,219.5050 before rounding.
        trade = {"quantity": "10000.25", "fixed_price": "70.01"}
        inputs = fixings({1: "78.02"})
        legs_first = netting_groups(swap(**trade), inputs)[0].payments[0]
        net_only = netting_groups(swap(**trade, settlement_terms=SwapSettlementTerms(net_rounding="net_only")),
                                  inputs)[0].payments[0]
        assert legs_first.amount == D("80102.01")  # 780,219.51 - 700,117.50
        assert net_only.amount == D("80102.00")  # 80,102.0025 rounded once
        assert net_only.cashflow.amount.value == D("80102.00")

class TestCorrections:
    HOLIDAY = date(2027, 1, 1)

    class Calendar:
        calendar_id = "SYN.PRA"

        def is_business_day(self, day):
            return day.weekday() < 5 and day != date(2027, 1, 1)

        def is_holiday(self, day):
            return day == date(2027, 1, 1)

    def setup(self):
        s = swap(settlement_terms=SwapSettlementTerms(correction_window_days=30))
        days = [d for d in month(1) if d != self.HOLIDAY]
        assert len(days) == 20
        inputs = LegInputs(fixings={"SYN.DATED": dict.fromkeys(days, D(70))}, fixing_calendar=self.Calendar())
        leg = s.leg("FLOATING")
        period = s.periods("FLOATING")[0]
        settled = evaluate_period(leg, period, inputs)
        return s, inputs, period, settled, days

    def test_one_day_revised_by_a_dollar_changes_the_payment_by_500(self) -> None:
        s, inputs, period, settled, days = self.setup()
        correction = PeriodCorrection(correction_id="C1", leg_id="FLOATING", period_id=period.period_id,
                                      prior_price=settled.price, revised_on=settled.payment_date + timedelta(days=5),
                                      revised_fixings={"SYN.DATED": {days[3]: D(71)}})
        result = correct_period(s, correction, settled=settled, inputs=inputs)
        assert result.applied and result.delta == D("500.00") and result.revised_price == D("70.05")
        assert result.original is settled  # the original record is kept

    def test_identity_and_window_rules(self) -> None:
        s, inputs, period, settled, _days = self.setup()

        def correction(**kw):
            terms = {"correction_id": "C", "leg_id": "FLOATING", "period_id": period.period_id,
                     "prior_price": settled.price, "revised_on": settled.payment_date + timedelta(days=1),
                     "revised_price": "71"}
            return PeriodCorrection(**{**terms, **kw})

        with pytest.raises(InvalidSwapCorrectionError, match="does not have"):
            correct_period(s, correction(period_id="FLOATING-9"), settled=settled, inputs=inputs)
        with pytest.raises(InvalidSwapCorrectionError, match="settled at 70"):
            correct_period(s, correction(prior_price="69"), settled=settled, inputs=inputs)
        late = correct_period(s, correction(revised_on=settled.payment_date + timedelta(days=31)), settled=settled,
                              inputs=inputs)
        assert not late.applied and late.delta == 0 and "more than 30 days" in late.reason
        direct = correct_period(s, correction(), settled=settled, inputs=inputs)
        assert direct.delta == D("10000.00")  # 10,000 bbl x $1.00

    def test_the_cash_flow_engine_supersedes_with_a_linked_adjustment(self) -> None:
        s, inputs, period, settled, days = self.setup()
        bank, fund = PartyReference(party_id="SYN.FUND"), PartyReference(party_id="SYN.BANK")
        paid = CashFlow(cashflow_id="CF-JAN-FLOAT", instrument_id="SWP-1", cashflow_type=CashFlowType.SWAP_SETTLEMENT,
                        amount=KnownAmount(value=settled.amount, currency="USD"), currency="USD",
                        direction=CashFlowDirection.PAY, payment_date=settled.payment_date, payer=bank, receiver=fund,
                        status=CashFlowStatus.CONFIRMED, leg_id="FLOATING")
        result = correct_period(s, PeriodCorrection(
            correction_id="C1", leg_id="FLOATING", period_id=period.period_id, prior_price=settled.price,
            revised_on=settled.payment_date + timedelta(days=5), revised_fixings={"SYN.DATED": {days[3]: D(71)}}),
            settled=settled, inputs=inputs)
        cashflows, diff = supersede_cashflows([paid], [result],
                                              cashflow_ids={("FLOATING", str(period.period_id)): "CF-JAN-FLOAT"})
        kinds = [e.change_kind for e in diff.entries]
        assert IncrementalChangeKind.ADJUSTMENT_TO_DETERMINED in kinds
        adjustment = next(cf for cf in cashflows if cf.cashflow_id != "CF-JAN-FLOAT")
        assert adjustment.amount.value == D("500.00")
        assert adjustment.metadata.revision.prior_cashflow_id == "CF-JAN-FLOAT"
        assert any(cf.cashflow_id == "CF-JAN-FLOAT" and cf.amount.value == settled.amount for cf in cashflows)


class TestCurrencyAndFees:
    def test_arrangements_and_explicit_principal(self) -> None:
        s = swap()
        assert currency_arrangements(s)["swap"] is CurrencyArrangement.SINGLE
        arrangements = currency_arrangements(eur_floating_swap())
        assert arrangements["FLOATING"] is CurrencyArrangement.QUANTO
        assert arrangements["swap"] is CurrencyArrangement.CROSS_CURRENCY
        exchange = PrincipalExchange(exchange_id="PX-1", payer="fixed_payer", receiver="floating_payer",
                                     amount="1000000", currency="USD", payment_date=date(2027, 1, 4))
        with_principal = swap(settlement_terms=SwapSettlementTerms(principal_exchanges=(exchange,)))
        assert principal_payments(s) == () and principal_payments(with_principal) == (exchange,)
        with pytest.raises(InvalidSwapTermsError, match="two parties"):
            swap(settlement_terms=SwapSettlementTerms(principal_exchanges=(PrincipalExchange(
                exchange_id="PX-2", payer="payer", receiver="receiver", amount="1", currency="USD",
                payment_date=date(2027, 1, 4)),)))

    def test_an_upfront_never_changes_the_fixed_price(self) -> None:
        s = swap()
        upfront = off_market_upfront(s, fee_id="UPF-1", amount="25000", currency="USD", payment_date=date(2026, 12, 3),
                                     agreed_price="68", market_price="70", basis="synthetic agreed amount")
        assert upfront.payer == "fixed_payer"  # a fixed price below market favours the fixed payer
        with_fee = swap(fees=(upfront,))
        assert with_fee.leg("FIXED").price_rule.fixed_price == D(70)
        schedule = fee_schedule(with_fee, broker_fees=[BrokerFee(
            fee_id="BRK-1", broker=PartyReference(party_id="SYN.BROKER"), payer="fixed_payer", amount="150",
            currency="USD", payment_date=date(2026, 12, 3))])
        assert schedule.upfront()[0].amount == D("25000.00") and schedule.broker_fees[0].rounded == D("150.00")

    def test_termination_splits_periods_and_records_the_closeout(self) -> None:
        s = swap()
        statuses = determine_periods(s, fixings({1: "78"}), as_of=date(2027, 2, 20))
        settled = terminate(s, statuses, termination_date=date(2027, 2, 15), closeout=CloseoutAmount(
            payer="floating_payer", receiver="fixed_payer", amount="120000", currency="USD",
            payment_date=date(2027, 2, 17), source="synthetic agreed closeout"))
        assert {x.period_id for x in settled.owed} == {s.periods("FIXED")[0].period_id,
                                                        s.periods("FLOATING")[0].period_id}
        assert len(settled.straddling) == 2 and len(settled.cancelled) == 2
        assert len(settled.unpaid) == 2 and settled.closeout.amount == D(120000)
