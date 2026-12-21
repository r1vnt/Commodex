"""Unit tests for all 13 generic contractual cashflow modules in cashflows/contractual/."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.enums import BusinessDayConvention
from commodex.instruments.cashflows import (
    CashFlowDirection,
    CashFlowType,
    ConditionalAmount,
    EconomicPurpose,
    EstimatedAmount,
    FormulaAmount,
    KnownAmount,
    ObligationStatus,
    PartyReference,
    UnresolvedAmount,
    ZeroAmount,
)
from commodex.instruments.cashflows.contractual import (
    ConditionTruth,
    ConditionalCashFlowSpec,
    ContingentCashFlowSpec,
    ContingentEventStatus,
    CouponKind,
    CouponSpec,
    DeferredCashFlowSpec,
    DeferredPricingSpec,
    DeferredPricingStage,
    FixedCashFlowSpec,
    FloatingCashFlowSpec,
    IndexedCashFlowSpec,
    PremiumCashFlowSpec,
    PremiumScheduleKind,
    PrincipalCashFlowSpec,
    PrincipalTransferKind,
    TerminationCashFlowSpec,
    TerminationClauseKind,
    UpfrontCashFlowSpec,
    VolumeBasis,
    VolumeLinkedCashFlowSpec,
    build_conditional_cashflow,
    build_contingent_cashflow,
    build_coupon_cashflows,
    build_deferred_cashflow,
    build_deferred_pricing_cashflows,
    build_fixed_cashflow,
    build_floating_cashflow,
    build_indexed_cashflow,
    build_premium_cashflows,
    build_principal_cashflow,
    build_principal_repayment_schedule,
    build_termination_cashflow,
    build_upfront_cashflow,
    build_volume_linked_cashflow,
)
from commodex.instruments.cashflows.schedules import (
    AmortisationMethod,
    PaymentLag,
    PaymentTrigger,
    ScheduleFrequency,
    generate_accrual_periods,
)
from commodex.instruments.payoffs.linear.indexed import IndexComponentSpec, IndexedLinearPayoff

BUYER = PartyReference(party_id="PARTY-BUYER", role="buyer")
SELLER = PartyReference(party_id="PARTY-SELLER", role="seller")
CAL = BusinessDayCalendar(holidays=frozenset({date(2026, 1, 1)}))


class TestFixedFloatingAndIndexed:
    def test_fixed_amount_and_fixed_price_times_quantity(self) -> None:
        # C = P_fixed * Q = 75.50 * 10,000 = 755,000 USD
        spec = FixedCashFlowSpec(
            cashflow_id="CF-FIX-PQ",
            instrument_id="INST-PHYS-1",
            currency="USD",
            payer=BUYER,
            receiver=SELLER,
            payment_date=date(2026, 4, 5),
            fixed_price=Decimal("75.50"),
            quantity=Decimal("10000"),
            cashflow_type=CashFlowType.PURCHASE,
        )
        cf = build_fixed_cashflow(spec, perspective_party=BUYER)
        assert isinstance(cf.amount, KnownAmount)
        assert cf.amount.value == Decimal("755000.00")
        assert cf.signed_amount == Decimal("-755000.00")
        assert cf.payoff_reference is not None
        assert cf.payoff_reference.payoff_type == "fixed"

        # Negative fixed price reverses direction explicitly
        neg_spec = FixedCashFlowSpec(
            cashflow_id="CF-FIX-NEG",
            instrument_id="INST-PWR-1",
            currency="EUR",
            payer=BUYER,
            receiver=SELLER,
            payment_date=date(2026, 4, 5),
            fixed_price=Decimal("-12.00"),
            quantity=Decimal("100"),
        )
        neg_cf = build_fixed_cashflow(neg_spec, perspective_party=BUYER)
        assert neg_cf.payer == SELLER
        assert neg_cf.receiver == BUYER
        assert neg_cf.direction is CashFlowDirection.RECEIVE
        assert neg_cf.signed_amount == Decimal("1200.00")

    def test_floating_resolved_unresolved_and_negative_price_reversal(self) -> None:
        spec = FloatingCashFlowSpec(
            cashflow_id="CF-FLT-1",
            instrument_id="INST-PWR-2",
            currency="EUR",
            payer=BUYER,
            receiver=SELLER,
            payment_date=date(2026, 5, 10),
            reference_price_key="PWR_DA_DE",
            quantity=Decimal("500"),
            spread=Decimal("2.50"),
        )
        # Missing fixing -> UnresolvedAmount (never zero!)
        unres = build_floating_cashflow(spec, observations={}, perspective_party=BUYER)
        assert isinstance(unres.amount, UnresolvedAmount)
        assert unres.is_zero is False
        assert "PWR_DA_DE" in unres.amount.outstanding_inputs

        # Positive price: 500 * (60 + 2.50) = 31,250 EUR
        res = build_floating_cashflow(spec, observations={"PWR_DA_DE": Decimal("60")}, perspective_party=BUYER)
        assert isinstance(res.amount, KnownAmount)
        assert res.amount.value == Decimal("31250.00")
        assert res.signed_amount == Decimal("-31250.00")

        # Negative price (-20 + 2.50 = -17.50) -> Seller pays Buyer 8,750 EUR
        neg = build_floating_cashflow(spec, observations={"PWR_DA_DE": Decimal("-20")}, perspective_party=BUYER)
        assert neg.payer == SELLER
        assert neg.receiver == BUYER
        assert neg.signed_amount == Decimal("8750.00")

    def test_indexed_formula_q_times_aI_plus_b_via_payoffs(self) -> None:
        # C = Q * (a * I + b) = 100,000 * (0.145 * 80.00 + 0.50) = 100,000 * 12.10 = 1,210,000 USD
        spec = IndexedCashFlowSpec(
            cashflow_id="CF-LNG-IDX",
            instrument_id="INST-LNG-1",
            currency="USD",
            payer=BUYER,
            receiver=SELLER,
            payment_date=date(2026, 6, 15),
            benchmark_key="JCC_CRUDE",
            multiplier=Decimal("0.145"),
            differential=Decimal("0.50"),
            quantity=Decimal("100000"),
            cashflow_type=CashFlowType.DELIVERY_PAYMENT,
        )
        cf = build_indexed_cashflow(spec, observations={"JCC_CRUDE": Decimal("80.00")}, perspective_party=BUYER)
        assert isinstance(cf.amount, KnownAmount)
        assert cf.amount.value == Decimal("1210000.000")
        assert cf.signed_amount == Decimal("-1210000.000")
        assert cf.payoff_reference is not None
        assert cf.payoff_reference.payoff_type == "indexed"

        # Missing benchmark stays unresolved
        missing = build_indexed_cashflow(spec, observations={})
        assert isinstance(missing.amount, UnresolvedAmount)
        assert "JCC_CRUDE" in missing.amount.outstanding_inputs


class TestPremiumsPrincipalCouponsUpfrontAndDeferred:
    def test_upfront_deferred_and_periodic_premiums(self) -> None:
        upfront = build_premium_cashflows(
            PremiumCashFlowSpec(
                cashflow_id_prefix="PREM-UP",
                instrument_id="INST-OPT-1",
                currency="USD",
                payer=BUYER,
                receiver=SELLER,
                total_premium=Decimal("50000"),
                kind=PremiumScheduleKind.UPFRONT,
                payment_date=date(2026, 3, 5),
            )
        )
        assert len(upfront) == 1
        assert upfront[0].cashflow_type is CashFlowType.UPFRONT_PREMIUM
        assert upfront[0].amount.value == Decimal("50000")

        periodic = build_premium_cashflows(
            PremiumCashFlowSpec(
                cashflow_id_prefix="PREM-PER",
                instrument_id="INST-OPT-2",
                currency="USD",
                payer=BUYER,
                receiver=SELLER,
                total_premium=Decimal("100.00"),
                kind=PremiumScheduleKind.PERIODIC,
                payment_dates=(date(2026, 4, 1), date(2026, 5, 1), date(2026, 6, 1)),
            )
        )
        assert len(periodic) == 3
        assert sum((c.amount.value for c in periodic if c.amount.value is not None), Decimal("0")) == Decimal("100.00")
        assert all(c.cashflow_type is CashFlowType.PERIODIC_PREMIUM for c in periodic)

    def test_principal_transfers_and_amortising_repayment_schedule(self) -> None:
        advance = build_principal_cashflow(
            PrincipalCashFlowSpec(
                cashflow_id="CF-ADV-1",
                instrument_id="INST-LOAN-1",
                currency="USD",
                payer=SELLER,
                receiver=BUYER,
                payment_date=date(2026, 1, 2),
                principal_amount=Decimal("1000000"),
                kind=PrincipalTransferKind.ADVANCE,
            )
        )
        assert advance.economic_purpose is EconomicPurpose.FINANCING_PRINCIPAL
        assert advance.economic_purpose.is_commodity_revenue_or_cost is False

        periods = generate_accrual_periods(
            date(2026, 1, 2),
            date(2027, 1, 2),
            frequency=ScheduleFrequency.QUARTERLY,
            day_count_convention="ACT/360",
            accrual_adjustment=BusinessDayConvention.UNADJUSTED,
            calendar=CAL,
        )
        repayments = build_principal_repayment_schedule(
            cashflow_id_prefix="CF-REP",
            instrument_id="INST-LOAN-1",
            currency="USD",
            borrower=BUYER,
            lender=SELLER,
            principal=Decimal("1000000"),
            periods=periods,
            method=AmortisationMethod.BALLOON,
            balloon_amount=Decimal("400000"),
        )
        assert len(repayments) == 4
        assert sum((c.amount.value for c in repayments if c.amount.value is not None), Decimal("0")) == Decimal("1000000")
        assert all(c.economic_purpose is EconomicPurpose.FINANCING_PRINCIPAL for c in repayments)

    def test_fixed_floating_and_commodity_linked_coupons(self) -> None:
        periods = generate_accrual_periods(
            date(2026, 1, 2),
            date(2026, 7, 2),
            frequency=ScheduleFrequency.QUARTERLY,
            day_count_convention="ACT/360",
            accrual_adjustment=BusinessDayConvention.UNADJUSTED,
            calendar=CAL,
        )
        # Fixed 6% on 1,000,000 for 90/360 = 15,000 USD
        fixed_cpns = build_coupon_cashflows(
            CouponSpec(
                cashflow_id_prefix="CPN-FIX",
                instrument_id="INST-NOTE-1",
                currency="USD",
                payer=BUYER,
                receiver=SELLER,
                notional=Decimal("1000000"),
                kind=CouponKind.FIXED,
                fixed_rate=Decimal("0.06"),
            ),
            periods,
        )
        assert fixed_cpns[0].amount.value == Decimal("15000.00")
        assert fixed_cpns[0].economic_purpose is EconomicPurpose.FINANCING_EXPENSE_OR_INCOME

        # Floating: period 0 observed (SOFR 4% + 1% spread = 5% * 0.25 * 1M = 12,500), period 1 missing -> Unresolved
        flt_cpns = build_coupon_cashflows(
            CouponSpec(
                cashflow_id_prefix="CPN-FLT",
                instrument_id="INST-NOTE-2",
                currency="USD",
                payer=BUYER,
                receiver=SELLER,
                notional=Decimal("1000000"),
                kind=CouponKind.FLOATING,
                floating_rate_key="SOFR_3M",
                spread=Decimal("0.01"),
            ),
            periods,
            period_observations=({"SOFR_3M": Decimal("0.04")}, {}),
        )
        assert flt_cpns[0].amount.value == Decimal("12500.00")
        assert isinstance(flt_cpns[1].amount, UnresolvedAmount)

        # Commodity-linked coupon referencing IndexedLinearPayoff
        comm_payoff = IndexedLinearPayoff(
            payoff_id="PO-GOLD-CPN",
            components=(IndexComponentSpec(index_key="GOLD_SPOT", weight=Decimal("10")),),
            quantity=Decimal("1"),
            currency="USD",
        )
        comm_cpns = build_coupon_cashflows(
            CouponSpec(
                cashflow_id_prefix="CPN-COMM",
                instrument_id="INST-CLN-1",
                currency="USD",
                payer=BUYER,
                receiver=SELLER,
                notional=Decimal("1000000"),
                kind=CouponKind.COMMODITY_LINKED,
                commodity_payoff=comm_payoff,
            ),
            periods[:1],
            period_observations=({"GOLD_SPOT": Decimal("2500")},),
        )
        assert comm_cpns[0].amount.value == Decimal("25000")

    def test_upfront_and_deferred_cashflows(self) -> None:
        up = build_upfront_cashflow(
            UpfrontCashFlowSpec(
                cashflow_id="CF-UP-1",
                instrument_id="INST-SWP-1",
                currency="USD",
                payer=BUYER,
                receiver=SELLER,
                amount=Decimal("25000"),
                trigger=PaymentTrigger.TRADE_DATE,
                payment_lag=PaymentLag.business_days(2),
            ),
            trigger_dates={PaymentTrigger.TRADE_DATE: date(2025, 12, 31)},
            calendar=CAL,
        )
        assert up.payment_date == date(2026, 1, 5)
        assert up.amount.value == Decimal("25000")

        defn = build_deferred_cashflow(
            DeferredCashFlowSpec(
                cashflow_id="CF-DEF-1",
                instrument_id="INST-SWP-1",
                currency="USD",
                payer=BUYER,
                receiver=SELLER,
                determination_date=date(2026, 1, 31),
                trigger=PaymentTrigger.FINAL_FIXING_DATE,
                deferral_lag=PaymentLag.calendar_days(30),
                fixed_amount=Decimal("40000"),
            ),
            trigger_dates={PaymentTrigger.FINAL_FIXING_DATE: date(2026, 1, 31)},
            calendar=CAL,
        )
        assert defn.determination_date == date(2026, 1, 31)
        assert defn.payment_date == date(2026, 3, 2)


class TestContingentConditionalDeferredPricingVolumeAndTermination:
    def test_contingent_pending_occurred_and_did_not_occur(self) -> None:
        spec = ContingentCashFlowSpec(
            cashflow_id="CF-DIG-1",
            instrument_id="INST-DIG-1",
            currency="USD",
            payer=SELLER,
            receiver=BUYER,
            event_name="BRENT_TOUCH_100",
            payment_date=date(2026, 7, 10),
            fixed_amount=Decimal("100000"),
        )
        pending = build_contingent_cashflow(spec, event_status=ContingentEventStatus.PENDING, perspective_party=BUYER)
        assert isinstance(pending.amount, ConditionalAmount)
        assert pending.state is not None and pending.state.obligation_status is ObligationStatus.CONDITIONAL
        assert pending.is_zero is False

        occurred = build_contingent_cashflow(spec, event_status=ContingentEventStatus.OCCURRED, perspective_party=BUYER)
        assert isinstance(occurred.amount, KnownAmount)
        assert occurred.signed_amount == Decimal("100000")

        not_occ = build_contingent_cashflow(
            spec, event_status=ContingentEventStatus.DID_NOT_OCCUR, perspective_party=BUYER
        )
        assert isinstance(not_occ.amount, ZeroAmount)
        assert not_occ.is_zero is True
        assert not_occ.state is not None and not_occ.state.obligation_status is ObligationStatus.EXTINGUISHED

    def test_conditional_three_valued_true_false_unknown(self) -> None:
        spec = ConditionalCashFlowSpec(
            cashflow_id="CF-COND-1",
            instrument_id="INST-STRUCT-1",
            currency="USD",
            payer=SELLER,
            receiver=BUYER,
            condition_expression="HDD_WINTER > 1200",
            payment_date=date(2026, 4, 15),
            if_true_amount=Decimal("75000"),
            if_false_amount=Decimal("10000"),
        )
        unk = build_conditional_cashflow(spec, condition_truth=ConditionTruth.UNKNOWN, perspective_party=BUYER)
        assert isinstance(unk.amount, ConditionalAmount)
        assert unk.is_zero is False

        t_cf = build_conditional_cashflow(spec, condition_truth=ConditionTruth.TRUE, perspective_party=BUYER)
        assert t_cf.signed_amount == Decimal("75000")

        f_cf = build_conditional_cashflow(spec, condition_truth=ConditionTruth.FALSE, perspective_party=BUYER)
        assert f_cf.signed_amount == Decimal("10000")

    def test_deferred_pricing_unpriced_provisional_and_reverse_true_up(self) -> None:
        payoff = IndexedLinearPayoff(
            payoff_id="PO-CRUDE-M1",
            components=(IndexComponentSpec(index_key="BRENT_M1", weight=Decimal("1")),),
            quantity=Decimal("10000"),
            spread=Decimal("1.50"),
            currency="USD",
        )
        spec = DeferredPricingSpec(
            cashflow_id_prefix="CF-CARGO",
            instrument_id="INST-CARGO-1",
            currency="USD",
            buyer=BUYER,
            seller=SELLER,
            pricing_payoff=payoff,
            provisional_payment_date=date(2026, 4, 10),
            final_payment_date=date(2026, 5, 15),
            provisional_price_assumption=Decimal("80.00"),
            quantity=Decimal("10000"),
            provisional_percentage=Decimal("0.95"),
        )
        unpriced = build_deferred_pricing_cashflows(spec, stage=DeferredPricingStage.UNPRICED)
        assert len(unpriced) == 1
        assert isinstance(unpriced[0].amount, FormulaAmount)

        prov, tu_placeholder = build_deferred_pricing_cashflows(spec, stage=DeferredPricingStage.PROVISIONAL)
        assert isinstance(prov.amount, EstimatedAmount)
        assert prov.amount.value == Decimal("760000.00")
        assert isinstance(tu_placeholder.amount, UnresolvedAmount)

        # Final price drops to 72.00 + 1.50 = 73.50 => final = 735,000 < provisional 760,000 => Seller refunds Buyer 25,000!
        (true_up,) = build_deferred_pricing_cashflows(
            spec,
            stage=DeferredPricingStage.FINAL,
            observations={"BRENT_M1": Decimal("72.00")},
            prior_provisional_paid=Decimal("760000.00"),
            perspective_party=BUYER,
        )
        assert isinstance(true_up.amount, KnownAmount)
        assert true_up.payer == SELLER
        assert true_up.receiver == BUYER
        assert true_up.amount.value == Decimal("25000.00")
        assert true_up.signed_amount == Decimal("25000.00")

    def test_volume_linked_missing_volume_and_clamped_metered_quantity(self) -> None:
        spec = VolumeLinkedCashFlowSpec(
            cashflow_id="CF-PPA-1",
            instrument_id="INST-PPA-1",
            currency="EUR",
            payer=BUYER,
            receiver=SELLER,
            payment_date=date(2026, 5, 20),
            quantity_key="METERED_MWH",
            volume_basis=VolumeBasis.METERED,
            fixed_unit_price=Decimal("55.00"),
            min_billable_quantity=Decimal("1000"),
            max_billable_quantity=Decimal("5000"),
        )
        missing = build_volume_linked_cashflow(spec, observations={})
        assert isinstance(missing.amount, UnresolvedAmount)
        assert missing.is_zero is False

        # Observed 600 MWh clamped to contractual minimum 1,000 MWh => 55,000 EUR
        clamped = build_volume_linked_cashflow(spec, observations={"METERED_MWH": Decimal("600")}, perspective_party=BUYER)
        assert clamped.amount.value == Decimal("55000.00")
        assert clamped.metadata.attributes["volume_basis"] == "metered"

    def test_termination_closeout_and_sign_reversal(self) -> None:
        spec = TerminationCashFlowSpec(
            cashflow_id="CF-CLOSE-1",
            instrument_id="INST-SWP-9",
            currency="USD",
            nominal_payer=BUYER,
            nominal_receiver=SELLER,
            termination_date=date(2026, 6, 1),
            payment_date=date(2026, 6, 3),
            clause_kind=TerminationClauseKind.CLOSEOUT,
            signed_termination_amount=Decimal("-45000"),
            termination_reason="mutual_early_termination",
            lifecycle_event_id="EV-TERM-1",
        )
        cf = build_termination_cashflow(spec, perspective_party=BUYER)
        assert cf.cashflow_type is CashFlowType.CLOSEOUT
        assert cf.economic_purpose is EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT
        assert cf.payer == SELLER
        assert cf.receiver == BUYER
        assert cf.signed_amount == Decimal("45000")
        assert str(cf.lifecycle_event_id) == "EV-TERM-1"
