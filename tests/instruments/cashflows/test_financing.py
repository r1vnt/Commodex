"""Comprehensive unit tests for cashflows/financing/ (Section 12)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.enums import BusinessDayConvention
from commodex.instruments.cashflows import (
    AmountPrecisionPolicy,
    CashFlowType,
    EconomicPurpose,
    PartyReference,
    UnresolvedAmount,
)
from commodex.instruments.cashflows.financing import (
    AdvanceDrawdownSpec,
    CollateralInterestSpec,
    CommitmentFeeSpec,
    CommodityRepoSpec,
    CompoundingSubPeriod,
    DefaultPaymentKind,
    DefaultPaymentSpec,
    DiscountChargeSpec,
    FinancingArrangementKind,
    FinancingFeeKind,
    FinancingFeeSpec,
    InterestCalculationMethod,
    InterestCalculationSpec,
    InterestRateTier,
    InterestSettlementMode,
    PrepaymentSpec,
    RepaymentKind,
    SingleRepaymentSpec,
    WaterfallTranche,
    allocate_payment_waterfall,
    apply_prepayment_delivery_offset,
    build_advance_cashflow,
    build_collateral_interest,
    build_commitment_fee_cashflow,
    build_commodity_repo_cashflows,
    build_default_payment_cashflow,
    build_discount_charge,
    build_financing_fee_cashflow,
    build_interest_cashflow,
    build_loan_repayment_and_interest_schedule,
    build_prepayment_cashflow,
    build_repayment_cashflow,
)
from commodex.instruments.cashflows.schedules import (
    AmortisationMethod,
    ScheduleFrequency,
    generate_accrual_periods,
)

BORROWER = PartyReference(party_id="PARTY-BORROWER", role="borrower")
LENDER = PartyReference(party_id="PARTY-LENDER", role="lender")
LENDER_B = PartyReference(party_id="PARTY-LENDER-B", role="lender")
AGENT = PartyReference(party_id="PARTY-AGENT", role="agent")
CAL = BusinessDayCalendar()


class TestInterestConventions:
    def test_all_14_financing_arrangements_present(self) -> None:
        assert len(FinancingArrangementKind) == 14

    def test_simple_compounded_capped_floored_tiered_negative_and_pik_interest(self) -> None:
        # 1. Simple interest: 1,000,000 * 6% * (90/360) = 15,000 USD via Core ACT/360
        simple = build_interest_cashflow(
            InterestCalculationSpec(
                cashflow_id="INT-SIMPLE",
                instrument_id="INST-LOAN-1",
                currency="USD",
                borrower=BORROWER,
                lender=LENDER,
                principal=Decimal("1000000"),
                accrual_start=date(2026, 1, 1),
                accrual_end=date(2026, 4, 1),
                payment_date=date(2026, 4, 1),
                day_count_convention="ACT/360",
                fixed_rate=Decimal("0.06"),
            )
        )
        assert simple.year_fraction == Decimal("0.25")
        assert simple.cashflow is not None
        assert simple.cashflow.signed_amount == Decimal("-15000.00")
        assert simple.balance_adjustment is None

        # 2. Compounded interest across two subperiods (each 90/360 = 0.25 @ 4% => (1.01^2 - 1) * 1M = 20,100)
        comp = build_interest_cashflow(
            InterestCalculationSpec(
                cashflow_id="INT-COMP",
                instrument_id="INST-LOAN-1",
                currency="USD",
                borrower=BORROWER,
                lender=LENDER,
                principal=Decimal("1000000"),
                accrual_start=date(2026, 1, 1),
                accrual_end=date(2026, 6, 30),
                payment_date=date(2026, 6, 30),
                day_count_convention="ACT/360",
                method=InterestCalculationMethod.COMPOUNDED,
                compounding_subperiods=(
                    CompoundingSubPeriod(start_date=date(2026, 1, 1), end_date=date(2026, 4, 1), annual_rate=Decimal("0.04")),
                    CompoundingSubPeriod(start_date=date(2026, 4, 1), end_date=date(2026, 6, 30), annual_rate=Decimal("0.04")),
                ),
            )
        )
        assert comp.cashflow is not None
        assert comp.cashflow.amount.value == Decimal("20100.00")

        # 3. Floating rate with cap & missing fixing check
        flt_spec = InterestCalculationSpec(
            cashflow_id="INT-FLT",
            instrument_id="INST-LOAN-2",
            currency="USD",
            borrower=BORROWER,
            lender=LENDER,
            principal=Decimal("1000000"),
            accrual_start=date(2026, 1, 1),
            accrual_end=date(2026, 4, 1),
            payment_date=date(2026, 4, 1),
            floating_rate_key="SOFR_3M",
            spread=Decimal("0.02"),
            rate_cap=Decimal("0.08"),
        )
        missing = build_interest_cashflow(flt_spec, observations={})
        assert missing.cashflow is not None and isinstance(missing.cashflow.amount, UnresolvedAmount)
        # Observed 7% + 2% = 9%, capped at 8% => 1M * 8% * 0.25 = 20,000
        capped = build_interest_cashflow(flt_spec, observations={"SOFR_3M": Decimal("0.07")})
        assert capped.effective_rate == Decimal("0.08")
        assert capped.cashflow is not None and capped.cashflow.amount.value == Decimal("20000.00")

        # 4. Tiered principal rates: first 500k @ 4%, next 500k @ 6% => avg 5% * 0.25 * 1M = 12,500
        tiered = build_interest_cashflow(
            InterestCalculationSpec(
                cashflow_id="INT-TIER",
                instrument_id="INST-LOAN-3",
                currency="USD",
                borrower=BORROWER,
                lender=LENDER,
                principal=Decimal("1000000"),
                accrual_start=date(2026, 1, 1),
                accrual_end=date(2026, 4, 1),
                payment_date=date(2026, 4, 1),
                tiered_rates=(
                    InterestRateTier(up_to_principal=Decimal("500000"), annual_rate=Decimal("0.04")),
                    InterestRateTier(up_to_principal=None, annual_rate=Decimal("0.06")),
                ),
            )
        )
        assert tiered.cashflow is not None and tiered.cashflow.amount.value == Decimal("12500.00")

        # 5. Negative interest rate (when allowed) reverses payer/receiver so lender pays borrower!
        neg = build_interest_cashflow(
            InterestCalculationSpec(
                cashflow_id="INT-NEG",
                instrument_id="INST-LOAN-CHF",
                currency="CHF",
                borrower=BORROWER,
                lender=LENDER,
                principal=Decimal("1000000"),
                accrual_start=date(2026, 1, 1),
                accrual_end=date(2026, 4, 1),
                payment_date=date(2026, 4, 1),
                fixed_rate=Decimal("-0.004"),
                allow_negative_rates=True,
            ),
            perspective_party=BORROWER,
        )
        assert neg.cashflow is not None
        assert neg.cashflow.payer == LENDER
        assert neg.cashflow.receiver == BORROWER
        assert neg.cashflow.signed_amount == Decimal("1000.000")

        # 6. Payment-in-kind (PIK) interest -> non-cash BalanceAdjustmentRecord ONLY (cashflow is None!)
        pik = build_interest_cashflow(
            InterestCalculationSpec(
                cashflow_id="INT-PIK",
                instrument_id="INST-LOAN-PIK",
                currency="USD",
                borrower=BORROWER,
                lender=LENDER,
                principal=Decimal("1000000"),
                accrual_start=date(2026, 1, 1),
                accrual_end=date(2026, 4, 1),
                payment_date=date(2026, 4, 1),
                fixed_rate=Decimal("0.08"),
                settlement_mode=InterestSettlementMode.PAYMENT_IN_KIND,
            )
        )
        assert pik.cashflow is None
        assert pik.balance_adjustment is not None
        assert pik.balance_adjustment.is_non_cash is True
        assert pik.balance_adjustment.amount == Decimal("20000.00")
        assert pik.balance_adjustment.closing_balance == Decimal("1020000.00")

        # 7. Split cash + PIK (50/50)
        split = build_interest_cashflow(
            InterestCalculationSpec(
                cashflow_id="INT-SPLIT",
                instrument_id="INST-LOAN-SPLIT",
                currency="USD",
                borrower=BORROWER,
                lender=LENDER,
                principal=Decimal("1000000"),
                accrual_start=date(2026, 1, 1),
                accrual_end=date(2026, 4, 1),
                payment_date=date(2026, 4, 1),
                fixed_rate=Decimal("0.08"),
                settlement_mode=InterestSettlementMode.SPLIT_CASH_AND_PIK,
                pik_fraction=Decimal("0.50"),
                precision_policy=AmountPrecisionPolicy(decimal_places=2),
            )
        )
        assert split.cashflow is not None and split.cashflow.amount.value == Decimal("10000.00")
        assert split.balance_adjustment is not None and split.balance_adjustment.amount == Decimal("10000.00")


class TestPrepaymentsAdvancesRepaymentsDiscountAndFees:
    def test_prepayment_offset_borrowing_base_advance_and_io_balloon_schedule(self) -> None:
        prep = build_prepayment_cashflow(
            PrepaymentSpec(
                cashflow_id="CF-PREP-1",
                instrument_id="INST-PXF-1",
                currency="USD",
                buyer_or_financier=LENDER,
                seller_or_producer=BORROWER,
                payment_date=date(2026, 1, 5),
                prepayment_amount=Decimal("5000000"),
                arrangement_kind=FinancingArrangementKind.PRE_EXPORT_FINANCE,
            )
        )
        assert prep.economic_purpose is EconomicPurpose.FINANCING_PRINCIPAL
        adj = apply_prepayment_delivery_offset(
            adjustment_id="ADJ-DELIV-1",
            instrument_id="INST-PXF-1",
            currency="USD",
            effective_date=date(2026, 3, 15),
            opening_prepayment_balance=Decimal("5000000"),
            delivery_offset_amount=Decimal("1250000"),
        )
        assert adj.is_non_cash is True
        assert adj.closing_balance == Decimal("3750000")

        # Borrowing-base advance cap check
        with pytest.raises(ValueError, match="exceeds available_borrowing_base"):
            AdvanceDrawdownSpec(
                cashflow_id="CF-ADV-FAIL",
                instrument_id="INST-BB-1",
                currency="USD",
                lender=LENDER,
                borrower=BORROWER,
                payment_date=date(2026, 2, 1),
                advance_amount=Decimal("2000000"),
                available_borrowing_base=Decimal("1500000"),
            )
        adv = build_advance_cashflow(
            AdvanceDrawdownSpec(
                cashflow_id="CF-ADV-1",
                instrument_id="INST-BB-1",
                currency="USD",
                lender=LENDER,
                borrower=BORROWER,
                payment_date=date(2026, 2, 1),
                advance_amount=Decimal("1000000"),
                available_borrowing_base=Decimal("1500000"),
            )
        )
        assert adv.signed_amount == Decimal("1000000")

        # Loan schedule: 1 interest-only quarter + 3 amortising quarters with $400k balloon
        periods = generate_accrual_periods(
            date(2026, 1, 2),
            date(2027, 1, 2),
            frequency=ScheduleFrequency.QUARTERLY,
            day_count_convention="ACT/360",
            accrual_adjustment=BusinessDayConvention.UNADJUSTED,
            calendar=CAL,
        )
        sched = build_loan_repayment_and_interest_schedule(
            cashflow_id_prefix="LOAN-IO",
            instrument_id="INST-LOAN-IO",
            currency="USD",
            borrower=BORROWER,
            lender=LENDER,
            principal=Decimal("1000000"),
            periods=periods,
            annual_rate=Decimal("0.08"),
            method=AmortisationMethod.BALLOON,
            interest_only_periods=1,
            balloon_amount=Decimal("400000"),
        )
        assert len(sched.interest_cashflows) == 4
        assert len(sched.principal_cashflows) == 3  # Period 1 was interest-only!
        assert sum((c.amount.value or Decimal("0") for c in sched.principal_cashflows), Decimal("0")) == Decimal("1000000")

        accel = build_repayment_cashflow(
            SingleRepaymentSpec(
                cashflow_id="CF-ACCEL-1",
                instrument_id="INST-LOAN-IO",
                currency="USD",
                borrower=BORROWER,
                lender=LENDER,
                payment_date=date(2026, 8, 1),
                repayment_amount=Decimal("250000"),
                kind=RepaymentKind.ACCELERATED,
            )
        )
        assert accel.economic_purpose is EconomicPurpose.FINANCING_PRINCIPAL

    def test_discount_commitment_financing_fees_collateral_interest_repo_defaults_and_waterfall(self) -> None:
        # Invoice discount: $1,000,000 face, 90 days ACT/360 (0.25), 8% discount -> $20k discount, $980k net advance
        disc = build_discount_charge(
            DiscountChargeSpec(
                cashflow_id_prefix="DISC-1",
                instrument_id="INST-REC-1",
                currency="USD",
                seller_or_borrower=BORROWER,
                factor_or_financier=LENDER,
                discount_date=date(2026, 1, 1),
                invoice_maturity_date=date(2026, 4, 1),
                invoice_face_value=Decimal("1000000"),
                annual_discount_rate=Decimal("0.08"),
            )
        )
        assert disc.discount_amount == Decimal("20000.00")
        assert disc.net_advance_proceeds == Decimal("980000.00")

        # Commitment fee on $400k undrawn @ 0.50% for 90/360 = $500
        comm = build_commitment_fee_cashflow(
            CommitmentFeeSpec(
                cashflow_id="CF-COMM-1",
                instrument_id="INST-BB-1",
                currency="USD",
                borrower=BORROWER,
                lender=LENDER,
                accrual_start=date(2026, 1, 1),
                accrual_end=date(2026, 4, 1),
                payment_date=date(2026, 4, 5),
                committed_amount=Decimal("1000000"),
                drawn_amount=Decimal("600000"),
                annual_commitment_fee_rate=Decimal("0.005"),
            )
        )
        assert comm.fee_base_amount == Decimal("400000")
        assert comm.cashflow.amount.value == Decimal("500.000")

        # Precious metal lease fee
        lease = build_financing_fee_cashflow(
            FinancingFeeSpec(
                cashflow_id="CF-LEASE-AU",
                instrument_id="INST-AU-LEASE",
                currency="USD",
                borrower=BORROWER,
                lender_or_agent=LENDER,
                payment_date=date(2026, 4, 5),
                kind=FinancingFeeKind.PRECIOUS_METAL_LEASE,
                arrangement_kind=FinancingArrangementKind.PRECIOUS_METAL_LEASING,
                fee_base_amount=Decimal("2000000"),
                fee_rate=Decimal("0.012"),
                accrual_start=date(2026, 1, 1),
                accrual_end=date(2026, 4, 1),
            )
        )
        assert lease.amount.value == Decimal("6000.000")

        # Cash collateral interest
        coll = build_collateral_interest(
            CollateralInterestSpec(
                cashflow_id="CF-CSA-INT",
                instrument_id="INST-CSA-1",
                currency="USD",
                collateral_holder=LENDER,
                collateral_poster=BORROWER,
                collateral_balance=Decimal("1000000"),
                accrual_start=date(2026, 1, 1),
                accrual_end=date(2026, 4, 1),
                payment_date=date(2026, 4, 3),
                fixed_rate=Decimal("0.04"),
            )
        )
        assert coll.cashflow is not None
        assert coll.cashflow.cashflow_type is CashFlowType.COLLATERAL_INTEREST
        assert coll.cashflow.signed_amount == Decimal("10000.00")

        # Commodity repo: 1000t @ $1,000, 10% haircut => $900k purchase; 90/360 @ 4% => $9k repo interest; total $909k
        repo = build_commodity_repo_cashflows(
            CommodityRepoSpec(
                cashflow_id_prefix="REPO-CU",
                instrument_id="INST-REPO-CU",
                currency="USD",
                seller_borrower=BORROWER,
                buyer_financier=LENDER,
                purchase_date=date(2026, 1, 1),
                repurchase_date=date(2026, 4, 1),
                quantity=Decimal("1000"),
                spot_unit_price=Decimal("1000"),
                haircut_fraction=Decimal("0.10"),
                repo_rate=Decimal("0.04"),
            )
        )
        assert repo.purchase_consideration == Decimal("900000.0")
        assert repo.repo_interest_amount == Decimal("9000.000")
        assert repo.total_repurchase_consideration == Decimal("909000.000")
        assert repo.repurchase_principal_cashflow.economic_purpose is EconomicPurpose.FINANCING_PRINCIPAL
        assert repo.repo_interest_cashflow.economic_purpose is EconomicPurpose.FINANCING_EXPENSE_OR_INCOME

        # Default interest: $100k overdue for 36 days ACT/360 (0.10) @ 10% = $1,000
        def_cf = build_default_payment_cashflow(
            DefaultPaymentSpec(
                cashflow_id="CF-DEF-INT",
                instrument_id="INST-LOAN-1",
                currency="USD",
                defaulting_party=BORROWER,
                non_defaulting_party=LENDER,
                payment_date=date(2026, 5, 10),
                kind=DefaultPaymentKind.DEFAULT_INTEREST,
                overdue_amount=Decimal("100000"),
                default_annual_rate=Decimal("0.10"),
                accrual_start=date(2026, 4, 1),
                accrual_end=date(2026, 5, 7),
            )
        )
        assert def_cf.amount.value == Decimal("1000.00")

        # Deterministic waterfall: $100k available
        # Rank 1: Agent fee $10k (fully paid -> $90k left)
        # Rank 2 (pari-passu): Lender A $60k & Lender B $60k (total $120k due vs $90k left -> $45k each, $15k shortfall each)
        # Rank 3: Subordinated principal $50k ($0 paid, $50k shortfall)
        wf = allocate_payment_waterfall(
            cashflow_id_prefix="WF-2026Q1",
            instrument_id="INST-PXF-1",
            currency="USD",
            payer=BORROWER,
            payment_date=date(2026, 4, 5),
            available_funds=Decimal("100000"),
            tranches=(
                WaterfallTranche(
                    tranche_id="AGENT_FEE",
                    priority_rank=1,
                    obligation_amount=Decimal("10000"),
                    recipient=AGENT,
                    cashflow_type=CashFlowType.FINANCING_FEE,
                ),
                WaterfallTranche(
                    tranche_id="SENIOR_A",
                    priority_rank=2,
                    obligation_amount=Decimal("60000"),
                    recipient=LENDER,
                    cashflow_type=CashFlowType.INTEREST,
                ),
                WaterfallTranche(
                    tranche_id="SENIOR_B",
                    priority_rank=2,
                    obligation_amount=Decimal("60000"),
                    recipient=LENDER_B,
                    cashflow_type=CashFlowType.INTEREST,
                ),
                WaterfallTranche(
                    tranche_id="SUB_PRIN",
                    priority_rank=3,
                    obligation_amount=Decimal("50000"),
                    recipient=LENDER,
                    cashflow_type=CashFlowType.REPAYMENT,
                ),
            ),
        )
        by_id = {a.tranche_id: a for a in wf.allocations}
        assert by_id["AGENT_FEE"].allocated_amount == Decimal("10000")
        assert by_id["SENIOR_A"].allocated_amount == Decimal("45000.00")
        assert by_id["SENIOR_B"].allocated_amount == Decimal("45000.00")
        assert by_id["SUB_PRIN"].allocated_amount == Decimal("0")
        assert wf.total_allocated + wf.residual_excess_funds == Decimal("100000")
        assert wf.total_shortfall == Decimal("80000.00")
