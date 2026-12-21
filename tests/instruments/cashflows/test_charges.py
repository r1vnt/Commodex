"""Comprehensive unit tests for charges/ — fees, commissions, clearing/exchange/brokerage, taxes, duties, penalties, late payment, discounts, rebates, and gross-up."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from commodex.instruments.cashflows import (
    AmountCertainty,
    CashFlowDirection,
    CashFlowStatus,
    CashFlowType,
    ConditionalAmount,
    EconomicPurpose,
    KnownAmount,
    PartyReference,
    SettlementMethod,
    UnresolvedAmount,
    ZeroAmount,
)
from commodex.instruments.cashflows.charges import (
    BrokerageRole,
    BrokerageSpec,
    BrokerSplitAllocation,
    ChargeCalculationBasis,
    ChargeCalculationRule,
    ChargeRateKind,
    ClearingFeeKind,
    ClearingFeeSpec,
    CommissionPricingKind,
    CommissionSpec,
    DiscountKind,
    DiscountSpec,
    DiscountTreatment,
    DutyKind,
    DutyRuleReference,
    DutySpec,
    DutyValuationBasis,
    ExchangeFeeKind,
    ExchangeFeeSpec,
    FeeSpec,
    FeeTier,
    GrossUpMode,
    GrossUpSpec,
    LatePaymentChargeMode,
    LatePaymentSpec,
    PenaltyKind,
    PenaltySpec,
    RebateConditionStatus,
    RebateKind,
    RebateSpec,
    TaxInclusionMode,
    TaxKind,
    TaxRuleReference,
    TaxSpec,
    VenueFeeSchedule,
    build_brokerage_cashflow,
    build_clearing_fee_cashflow,
    build_commission_cashflow,
    build_discount,
    build_duty_cashflow,
    build_exchange_fee_cashflow,
    build_fee_cashflow,
    build_gross_up_cashflows,
    build_late_payment_cashflow,
    build_penalty_cashflow,
    build_rebate_cashflow,
    build_split_brokerage_cashflows,
    build_tax_cashflow,
    evaluate_charge_rule,
)

TRADER = PartyReference(party_id="PARTY-TRADER", role="trader")
BROKER_A = PartyReference(party_id="BROKER-A", role="broker")
BROKER_B = PartyReference(party_id="BROKER-B", role="broker")
CCP = PartyReference(party_id="CCP-ICE", role="clearing_house")
EXCHANGE = PartyReference(party_id="EXCH-ICE", role="exchange")
TAX_AUTH = PartyReference(party_id="TAX-AUTH", role="tax_authority")
CUSTOMS = PartyReference(party_id="CUSTOMS-AUTH", role="customs_authority")
SELLER = PartyReference(party_id="SELLER-1", role="seller")
BUYER = PartyReference(party_id="BUYER-1", role="buyer")


class TestFeesAndAllCalculationBases:
    @pytest.mark.parametrize(
        ("basis", "rate_kind", "basis_val", "rate", "fixed", "threshold", "expected"),
        [
            (ChargeCalculationBasis.TRANSACTION_QUANTITY, ChargeRateKind.PER_UNIT, Decimal("1000"), Decimal("0.25"), Decimal("0"), None, Decimal("250.00")),
            (ChargeCalculationBasis.CONTRACT_COUNT, ChargeRateKind.PER_UNIT, Decimal("50"), Decimal("1.50"), Decimal("0"), None, Decimal("75.00")),
            (ChargeCalculationBasis.MONETARY_NOTIONAL, ChargeRateKind.BPS, Decimal("2000000"), Decimal("5"), Decimal("0"), None, Decimal("1000")),
            (ChargeCalculationBasis.GROSS_CONSIDERATION, ChargeRateKind.PERCENTAGE, Decimal("500000"), Decimal("0.002"), Decimal("0"), None, Decimal("1000.000")),
            (ChargeCalculationBasis.NET_CONSIDERATION, ChargeRateKind.PERCENTAGE, Decimal("480000"), Decimal("0.0025"), Decimal("0"), None, Decimal("1200.0000")),
            (ChargeCalculationBasis.DELIVERED_QUANTITY, ChargeRateKind.PER_UNIT, Decimal("12500"), Decimal("0.10"), Decimal("0"), None, Decimal("1250.00")),
            (ChargeCalculationBasis.STORAGE_DURATION, ChargeRateKind.PER_UNIT, Decimal("45"), Decimal("120"), Decimal("0"), None, Decimal("5400")),
            (ChargeCalculationBasis.TRANSPORTATION_DISTANCE, ChargeRateKind.PER_UNIT, Decimal("850"), Decimal("2.40"), Decimal("0"), None, Decimal("2040.00")),
            (ChargeCalculationBasis.OUTSTANDING_PRINCIPAL, ChargeRateKind.PERCENTAGE, Decimal("10000000"), Decimal("0.001"), Decimal("0"), None, Decimal("10000.000")),
            (ChargeCalculationBasis.TRADING_VOLUME, ChargeRateKind.PER_UNIT, Decimal("25000"), Decimal("0.04"), Decimal("0"), None, Decimal("1000.00")),
            (ChargeCalculationBasis.PERCENTAGE_RATE, ChargeRateKind.PERCENTAGE, Decimal("250000"), Decimal("0.015"), Decimal("0"), None, Decimal("3750.000")),
            (ChargeCalculationBasis.FIXED_THRESHOLD, ChargeRateKind.THRESHOLD_EXCESS, Decimal("1500"), Decimal("2"), Decimal("0"), Decimal("1000"), Decimal("1000")),
            (ChargeCalculationBasis.FIXED_THRESHOLD, ChargeRateKind.THRESHOLD_FLAT, Decimal("1500"), Decimal("0"), Decimal("750"), Decimal("1000"), Decimal("750")),
        ],
    )
    def test_all_twelve_calculation_bases(
        self,
        basis: ChargeCalculationBasis,
        rate_kind: ChargeRateKind,
        basis_val: Decimal,
        rate: Decimal,
        fixed: Decimal,
        threshold: Decimal | None,
        expected: Decimal,
    ) -> None:
        rule = ChargeCalculationRule(
            basis=basis,
            rate_kind=rate_kind,
            rate=rate,
            fixed_amount=fixed,
            threshold=threshold,
        )
        res = evaluate_charge_rule(rule, basis_val)
        assert res.resolved is True
        assert res.final_amount == expected

    def test_marginal_and_cliff_tiered_fees_with_min_max_caps_and_unresolved(self) -> None:
        tiers = (
            FeeTier(lower_bound=Decimal("0"), upper_bound=Decimal("100"), rate=Decimal("2.00"), label="Tier 1"),
            FeeTier(lower_bound=Decimal("100"), upper_bound=Decimal("500"), rate=Decimal("1.50"), label="Tier 2"),
            FeeTier(lower_bound=Decimal("500"), upper_bound=None, rate=Decimal("1.00"), label="Tier 3"),
        )
        marginal_rule = ChargeCalculationRule(
            basis=ChargeCalculationBasis.CONTRACT_COUNT,
            rate_kind=ChargeRateKind.TIERED_MARGINAL,
            tiers=tiers,
            minimum_charge=Decimal("50"),
            maximum_charge=Decimal("1000"),
        )
        # 600 contracts => 100*2 + 400*1.5 + 100*1 = 200 + 600 + 100 = 900
        out = build_fee_cashflow(
            FeeSpec(
                cashflow_id="FEE-MARG-1",
                instrument_id="INST-FUT-1",
                currency="USD",
                payer=TRADER,
                receiver=BROKER_A,
                payment_date=date(2026, 6, 30),
                rule=marginal_rule,
                basis_value=Decimal("600"),
            )
        )
        assert out.evaluation.final_amount == Decimal("900.00")
        assert len(out.cashflow.components) == 3
        assert out.cashflow.cashflow_type is CashFlowType.FEE
        assert out.cashflow.economic_purpose is EconomicPurpose.SERVICE_CHARGE
        assert out.cashflow.direction is CashFlowDirection.PAY

        # Minimum floor triggered on 10 contracts (raw=20 -> min=50)
        low = build_fee_cashflow(
            FeeSpec(
                cashflow_id="FEE-MIN-1",
                instrument_id="INST-FUT-1",
                currency="USD",
                payer=TRADER,
                receiver=BROKER_A,
                payment_date=date(2026, 6, 30),
                rule=marginal_rule,
                basis_value=Decimal("10"),
            )
        )
        assert low.evaluation.minimum_applied is True
        assert low.evaluation.final_amount == Decimal("50")

        # Maximum cap triggered on 2000 contracts (raw=2300 -> cap=1000)
        high = build_fee_cashflow(
            FeeSpec(
                cashflow_id="FEE-MAX-1",
                instrument_id="INST-FUT-1",
                currency="USD",
                payer=TRADER,
                receiver=BROKER_A,
                payment_date=date(2026, 6, 30),
                rule=marginal_rule,
                basis_value=Decimal("2000"),
            )
        )
        assert high.evaluation.maximum_applied is True
        assert high.evaluation.final_amount == Decimal("1000")

        # Cliff tiering on 600 contracts => falls into Tier 3 (rate 1.00) => 600
        cliff_rule = ChargeCalculationRule(
            basis=ChargeCalculationBasis.CONTRACT_COUNT,
            rate_kind=ChargeRateKind.TIERED_CLIFF,
            tiers=tiers,
        )
        cliff_eval = evaluate_charge_rule(cliff_rule, Decimal("600"))
        assert cliff_eval.final_amount == Decimal("600.00")

        # Missing basis_value produces UnresolvedAmount (never silent zero)
        missing = build_fee_cashflow(
            FeeSpec(
                cashflow_id="FEE-UNRES-1",
                instrument_id="INST-FUT-1",
                currency="USD",
                payer=TRADER,
                receiver=BROKER_A,
                payment_date=None,
                rule=marginal_rule,
                basis_value=None,
            )
        )
        assert isinstance(missing.cashflow.amount, UnresolvedAmount)
        assert missing.cashflow.status is CashFlowStatus.UNRESOLVED


class TestCommissionsClearingExchangeAndBrokerage:
    def test_commissions_clearing_exchange_and_split_brokerage(self) -> None:
        # Per-contract commission with minimum
        comm = build_commission_cashflow(
            CommissionSpec(
                cashflow_id="COMM-1",
                instrument_id="BRN-Q3",
                currency="USD",
                payer=TRADER,
                receiver=BROKER_A,
                payment_date=date(2026, 7, 2),
                pricing_kind=CommissionPricingKind.PER_CONTRACT,
                basis=ChargeCalculationBasis.CONTRACT_COUNT,
                basis_value=Decimal("40"),
                rate=Decimal("1.25"),
                minimum_commission=Decimal("25"),
            )
        )
        assert comm.cashflow.cashflow_type is CashFlowType.COMMISSION
        assert comm.evaluation.final_amount == Decimal("50.00")

        # Clearing fee
        clr = build_clearing_fee_cashflow(
            ClearingFeeSpec(
                cashflow_id="CLR-1",
                instrument_id="BRN-Q3",
                currency="USD",
                clearing_member=TRADER,
                clearing_house=CCP,
                clearing_house_id="ICEU",
                payment_date=date(2026, 7, 2),
                kind=ClearingFeeKind.TRANSACTION,
                rule=ChargeCalculationRule(
                    basis=ChargeCalculationBasis.CONTRACT_COUNT,
                    rate_kind=ChargeRateKind.PER_UNIT,
                    rate=Decimal("0.85"),
                ),
                basis_value=Decimal("40"),
            )
        )
        assert clr.cashflow.cashflow_type is CashFlowType.CLEARING_FEE
        assert clr.cashflow.metadata.settlement_method is SettlementMethod.CLEARING_HOUSE
        assert clr.evaluation.final_amount == Decimal("34.00")

        # Venue-configured exchange fee schedule (zero hardcoded exchange tariffs)
        sched = VenueFeeSchedule(
            venue_id="IFEU",
            schedule_id="USER-IFEU-2026",
            currency="USD",
            effective_from=date(2026, 1, 1),
            effective_to=date(2026, 12, 31),
            rules_by_kind={
                ExchangeFeeKind.MAKER: ChargeCalculationRule(
                    basis=ChargeCalculationBasis.CONTRACT_COUNT,
                    rate_kind=ChargeRateKind.PER_UNIT,
                    rate=Decimal("0.30"),
                ),
                ExchangeFeeKind.TAKER: ChargeCalculationRule(
                    basis=ChargeCalculationBasis.CONTRACT_COUNT,
                    rate_kind=ChargeRateKind.PER_UNIT,
                    rate=Decimal("0.55"),
                ),
            },
        )
        exch = build_exchange_fee_cashflow(
            ExchangeFeeSpec(
                cashflow_id="EXCH-1",
                instrument_id="BRN-Q3",
                currency="USD",
                participant=TRADER,
                venue=EXCHANGE,
                venue_id="IFEU",
                payment_date=date(2026, 7, 2),
                trade_date=date(2026, 7, 1),
                kind=ExchangeFeeKind.TAKER,
                schedule=sched,
                basis_value=Decimal("40"),
            )
        )
        assert exch.cashflow.cashflow_type is CashFlowType.EXCHANGE_FEE
        assert exch.evaluation.final_amount == Decimal("22.00")
        assert exch.cashflow.metadata.attributes["venue_fee_schedule_id"] == "USER-IFEU-2026"

        # Brokerage and split brokerage across two co-brokers
        brok_spec = BrokerageSpec(
            cashflow_id="BRK-1",
            instrument_id="VOYAGE-1",
            currency="USD",
            principal=SELLER,
            broker=BROKER_A,
            payment_date=date(2026, 7, 10),
            role=BrokerageRole.SHIPBROKER,
            rule=ChargeCalculationRule(
                basis=ChargeCalculationBasis.GROSS_CONSIDERATION,
                rate_kind=ChargeRateKind.PERCENTAGE,
                rate=Decimal("0.0125"),
            ),
            basis_value=Decimal("800000"),
        )
        single = build_brokerage_cashflow(brok_spec)
        assert single.cashflow.cashflow_type is CashFlowType.BROKERAGE
        assert single.evaluation.final_amount == Decimal("10000.0000")

        splits = build_split_brokerage_cashflows(
            brok_spec,
            (
                BrokerSplitAllocation(broker=BROKER_A, share=Decimal("0.6"), role=BrokerageRole.SHIPBROKER),
                BrokerSplitAllocation(broker=BROKER_B, share=Decimal("0.4"), role=BrokerageRole.INTRODUCING_BROKER),
            ),
        )
        assert len(splits) == 2
        assert splits[0].evaluation.final_amount == Decimal("6000.00000")
        assert splits[1].evaluation.final_amount == Decimal("4000.00000")
        assert splits[0].cashflow.receiver == BROKER_A
        assert splits[1].cashflow.receiver == BROKER_B


class TestConfigurableTaxesDutiesAndGrossUp:
    def test_exclusive_inclusive_cascading_and_exempt_taxes(self) -> None:
        ref = TaxRuleReference(
            rule_id="USER-TAX-VAT-20",
            jurisdiction_label="USER-SUPPLIED-JURISDICTION",
            validated_externally=True,
        )
        # Exclusive 20% VAT on 100,000 net consideration => tax 20,000, gross 120,000
        excl = build_tax_cashflow(
            TaxSpec(
                cashflow_id="TAX-1",
                instrument_id="PHYS-GAS-1",
                currency="EUR",
                payer=BUYER,
                receiver=TAX_AUTH,
                payment_date=date(2026, 8, 15),
                kind=TaxKind.VAT,
                taxable_basis=ChargeCalculationBasis.NET_CONSIDERATION,
                inclusion_mode=TaxInclusionMode.EXCLUSIVE,
                tax_rate=Decimal("0.20"),
                taxable_base_value=Decimal("100000"),
                rule_reference=ref,
            )
        )
        assert excl.tax_amount == Decimal("20000.00")
        assert excl.gross_amount_including_tax == Decimal("120000.00")
        assert excl.cashflow.economic_purpose is EconomicPurpose.TAX
        assert excl.cashflow.economic_purpose.is_trading_pnl_component is False

        # Inclusive 20% VAT extracted from 120,000 gross => tax 20,000, net 100,000
        incl = build_tax_cashflow(
            TaxSpec(
                cashflow_id="TAX-2",
                instrument_id="PHYS-GAS-1",
                currency="EUR",
                payer=BUYER,
                receiver=TAX_AUTH,
                payment_date=date(2026, 8, 15),
                kind=TaxKind.VAT,
                taxable_basis=ChargeCalculationBasis.GROSS_CONSIDERATION,
                inclusion_mode=TaxInclusionMode.INCLUSIVE,
                tax_rate=Decimal("0.20"),
                taxable_base_value=Decimal("120000"),
                rule_reference=ref,
            )
        )
        assert incl.tax_amount == Decimal("20000")
        assert incl.net_amount_excluding_tax == Decimal("100000")

        # Cascading VAT on (base + excise duty)
        cascading = build_tax_cashflow(
            TaxSpec(
                cashflow_id="TAX-3",
                instrument_id="PHYS-FUEL-1",
                currency="EUR",
                payer=BUYER,
                receiver=TAX_AUTH,
                payment_date=date(2026, 8, 15),
                kind=TaxKind.VAT,
                taxable_basis=ChargeCalculationBasis.NET_CONSIDERATION,
                inclusion_mode=TaxInclusionMode.EXCLUSIVE,
                tax_rate=Decimal("0.10"),
                taxable_base_value=Decimal("100000"),
                prior_tax_amount=Decimal("5000"),
                include_prior_tax_in_base=True,
            )
        )
        assert cascading.effective_taxable_base == Decimal("105000")
        assert cascading.tax_amount == Decimal("10500.00")

        # Exempt zero-rated tax => explicit ZeroAmount
        exempt = build_tax_cashflow(
            TaxSpec(
                cashflow_id="TAX-EXEMPT",
                instrument_id="PHYS-EXP-1",
                currency="EUR",
                payer=BUYER,
                receiver=TAX_AUTH,
                payment_date=date(2026, 8, 15),
                kind=TaxKind.VAT,
                taxable_basis=ChargeCalculationBasis.NET_CONSIDERATION,
                inclusion_mode=TaxInclusionMode.EXEMPT_ZERO_RATED,
                tax_rate=Decimal("0"),
                taxable_base_value=Decimal("100000"),
                rule_reference=TaxRuleReference(
                    rule_id="USER-EXPORT-ZERO",
                    exemption_reference="CERT-EXPORT-2026",
                    validated_externally=True,
                ),
            )
        )
        assert isinstance(exempt.cashflow.amount, ZeroAmount)

    def test_compound_and_mixed_customs_duties(self) -> None:
        duty_ref = DutyRuleReference(
            rule_id="USER-TARIFF-001",
            tariff_code="USER-HS-2709",
            valuation_incoterm="CIF",
            validated_externally=True,
        )
        # Compound duty: 2.5% of 2,000,000 CIF + 1.50/mt * 10,000 mt = 50,000 + 15,000 = 65,000
        compound = build_duty_cashflow(
            DutySpec(
                cashflow_id="DUTY-1",
                instrument_id="CARGO-1",
                currency="USD",
                payer=BUYER,
                customs_authority=CUSTOMS,
                payment_date=date(2026, 9, 1),
                kind=DutyKind.IMPORT_DUTY,
                valuation_basis=DutyValuationBasis.COMPOUND,
                ad_valorem_rate=Decimal("0.025"),
                customs_value=Decimal("2000000"),
                specific_rate_per_unit=Decimal("1.50"),
                quantity=Decimal("10000"),
                quantity_unit="mt",
                rule_reference=duty_ref,
            )
        )
        assert compound.ad_valorem_amount == Decimal("50000.000")
        assert compound.specific_amount == Decimal("15000.00")
        assert compound.total_duty == Decimal("65000.000")
        assert compound.cashflow.cashflow_type is CashFlowType.DUTY
        assert len(compound.cashflow.components) == 2

        # Missing customs_value => UnresolvedAmount
        unresolved = build_duty_cashflow(
            DutySpec(
                cashflow_id="DUTY-UNRES",
                instrument_id="CARGO-1",
                currency="USD",
                payer=BUYER,
                customs_authority=CUSTOMS,
                payment_date=None,
                kind=DutyKind.IMPORT_DUTY,
                valuation_basis=DutyValuationBasis.AD_VALOREM,
                ad_valorem_rate=Decimal("0.05"),
                customs_value=None,
            )
        )
        assert isinstance(unresolved.cashflow.amount, UnresolvedAmount)

    def test_full_tax_on_tax_and_capped_gross_up(self) -> None:
        # Target net = 80,000, withholding = 20% => Gross = 100,000, Gross-up = 20,000, WHT = 20,000, actual_net = 80,000
        full = build_gross_up_cashflows(
            GrossUpSpec(
                gross_up_cashflow_id="GU-1",
                withholding_cashflow_id="WHT-1",
                instrument_id="FIN-1",
                currency="USD",
                payer=BUYER,
                payee=SELLER,
                tax_authority=TAX_AUTH,
                payment_date=date(2026, 9, 15),
                target_net_amount=Decimal("80000"),
                withholding_rate=Decimal("0.20"),
                mode=GrossUpMode.FULL_TAX_ON_TAX,
            )
        )
        assert full.gross_amount == Decimal("100000")
        assert full.gross_up_amount == Decimal("20000")
        assert full.withholding_amount == Decimal("20000")
        assert full.actual_net_to_payee == Decimal("80000")
        assert full.effective_gross_up_factor == Decimal("1.25")
        assert full.gross_up_cashflow.cashflow_type is CashFlowType.GROSS_UP
        assert full.withholding_cashflow is not None
        assert full.withholding_cashflow.cashflow_type is CashFlowType.WITHHOLDING

        # Contractual cap at 10% gross-up rate when statutory WHT is 20%
        capped = build_gross_up_cashflows(
            GrossUpSpec(
                gross_up_cashflow_id="GU-CAP",
                instrument_id="FIN-1",
                currency="USD",
                payer=BUYER,
                payee=SELLER,
                payment_date=date(2026, 9, 15),
                target_net_amount=Decimal("90000"),
                withholding_rate=Decimal("0.20"),
                maximum_gross_up_rate=Decimal("0.10"),
            )
        )
        assert capped.cap_applied is True
        # Capped gross-up = 90000 * 0.10 / 0.90 = 10,000; gross = 100,000; WHT = 20,000; actual_net = 80,000
        assert capped.gross_up_amount == Decimal("10000")
        assert capped.gross_amount == Decimal("100000")
        assert capped.withholding_amount == Decimal("20000")
        assert capped.actual_net_to_payee == Decimal("80000")


class TestPenaltiesLatePaymentDiscountsAndRebates:
    def test_penalties_and_late_payment_with_grace_period_and_day_count(self) -> None:
        pen = build_penalty_cashflow(
            PenaltySpec(
                cashflow_id="PEN-1",
                instrument_id="SUP-1",
                currency="USD",
                obligor=SELLER,
                beneficiary=BUYER,
                payment_date=date(2026, 10, 5),
                kind=PenaltyKind.LIQUIDATED_DAMAGES,
                breach_reference="SHORTFALL-OCT-2026",
                rule=ChargeCalculationRule(
                    basis=ChargeCalculationBasis.DELIVERED_QUANTITY,
                    rate_kind=ChargeRateKind.PER_UNIT,
                    rate=Decimal("15.00"),
                    maximum_charge=Decimal("50000"),
                ),
                basis_value=Decimal("2000"),
            )
        )
        assert pen.cashflow.cashflow_type is CashFlowType.DAMAGES
        assert pen.cashflow.economic_purpose is EconomicPurpose.COMPENSATION
        assert pen.evaluation.final_amount == Decimal("30000.00")

        # Within 5-day grace period => ZeroAmount
        grace = build_late_payment_cashflow(
            LatePaymentSpec(
                cashflow_id="LATE-GRACE",
                instrument_id="INV-1",
                currency="USD",
                payer=BUYER,
                receiver=SELLER,
                due_date=date(2026, 10, 1),
                settlement_or_as_of_date=date(2026, 10, 5),
                payment_date=date(2026, 10, 5),
                grace_period_days=5,
                overdue_amount=Decimal("360000"),
                annual_interest_rate=Decimal("0.10"),
                day_count_convention="ACT/360",
            )
        )
        assert grace.within_grace_period is True
        assert isinstance(grace.cashflow.amount, ZeroAmount)

        # Past grace period (30 days from due date on ACT/360, 10% + $250 admin fee)
        # Interest = 360,000 * 0.10 * (30/360) = 3,000; fee = 250; total = 3,250
        overdue = build_late_payment_cashflow(
            LatePaymentSpec(
                cashflow_id="LATE-1",
                instrument_id="INV-1",
                currency="USD",
                payer=BUYER,
                receiver=SELLER,
                due_date=date(2026, 10, 1),
                settlement_or_as_of_date=date(2026, 10, 31),
                payment_date=date(2026, 10, 31),
                grace_period_days=5,
                accrue_from_due_date_after_grace=True,
                mode=LatePaymentChargeMode.INTEREST_PLUS_FIXED_FEE,
                overdue_amount=Decimal("360000"),
                annual_interest_rate=Decimal("0.10"),
                day_count_convention="ACT/360",
                fixed_charge_amount=Decimal("250"),
            )
        )
        assert overdue.within_grace_period is False
        assert overdue.overdue_days == 30
        assert overdue.interest_component == Decimal("3000")
        assert overdue.fee_component == Decimal("250")
        assert overdue.total_charge == Decimal("3250")
        assert len(overdue.cashflow.components) == 2

    def test_early_payment_discount_invoice_deduction_and_conditional_rebates(self) -> None:
        disc_rule = ChargeCalculationRule(
            basis=ChargeCalculationBasis.GROSS_CONSIDERATION,
            rate_kind=ChargeRateKind.PERCENTAGE,
            rate=Decimal("0.02"),
        )
        # Early payment settled before deadline -> 2% discount on 100,000 = 2,000 (net 98,000)
        early_ok = build_discount(
            DiscountSpec(
                cashflow_id="DISC-1",
                instrument_id="INV-10",
                currency="USD",
                grantor=SELLER,
                beneficiary=BUYER,
                payment_date=date(2026, 11, 5),
                kind=DiscountKind.EARLY_PAYMENT,
                rule=disc_rule,
                basis_value=Decimal("100000"),
                gross_invoice_amount=Decimal("100000"),
                treatment=DiscountTreatment.INVOICE_DEDUCTION,
                early_payment_deadline=date(2026, 11, 10),
                actual_payment_date=date(2026, 11, 5),
            )
        )
        assert early_ok.eligible is True
        assert early_ok.discount_amount == Decimal("2000.00")
        assert early_ok.net_amount_after_discount == Decimal("98000.00")
        assert early_ok.invoice_component is not None
        assert early_ok.invoice_component.amount == Decimal("2000.00")
        assert early_ok.invoice_component.direction is CashFlowDirection.RECEIVE
        assert early_ok.cashflow is None  # invoice deduction mode

        # Early payment with unknown payment date -> ConditionalAmount (never silent zero)
        early_pending = build_discount(
            DiscountSpec(
                cashflow_id="DISC-PEND",
                instrument_id="INV-10",
                currency="USD",
                grantor=SELLER,
                beneficiary=BUYER,
                payment_date=None,
                kind=DiscountKind.EARLY_PAYMENT,
                rule=disc_rule,
                basis_value=Decimal("100000"),
                treatment=DiscountTreatment.SEPARATE_CASHFLOW,
                early_payment_deadline=date(2026, 11, 10),
                actual_payment_date=None,
            )
        )
        assert early_pending.resolved is False
        assert early_pending.cashflow is not None
        assert isinstance(early_pending.cashflow.amount, ConditionalAmount)

        # Retrospective volume rebate (satisfied vs pending vs not satisfied)
        rebate_rule = ChargeCalculationRule(
            basis=ChargeCalculationBasis.TRADING_VOLUME,
            rate_kind=ChargeRateKind.TIERED_MARGINAL,
            tiers=(
                FeeTier(lower_bound=Decimal("0"), upper_bound=Decimal("10000"), rate=Decimal("0.00")),
                FeeTier(lower_bound=Decimal("10000"), upper_bound=None, rate=Decimal("0.50"), label="Retrospective tier"),
            ),
        )
        reb_ok = build_rebate_cashflow(
            RebateSpec(
                cashflow_id="REB-1",
                instrument_id="AGREE-VOL-2026",
                currency="USD",
                grantor=SELLER,
                beneficiary=BUYER,
                payment_date=date(2027, 1, 15),
                kind=RebateKind.VOLUME_RETROSPECTIVE,
                rule=rebate_rule,
                basis_value=Decimal("16000"),
                condition_status=RebateConditionStatus.SATISFIED,
                retrospective_period_start=date(2026, 1, 1),
                retrospective_period_end=date(2026, 12, 31),
            )
        )
        assert reb_ok.rebate_amount == Decimal("3000.00")
        assert reb_ok.cashflow.cashflow_type is CashFlowType.REBATE
        assert reb_ok.cashflow.direction is CashFlowDirection.RECEIVE

        reb_pending = build_rebate_cashflow(
            RebateSpec(
                cashflow_id="REB-PEND",
                instrument_id="AGREE-VOL-2026",
                currency="USD",
                grantor=SELLER,
                beneficiary=BUYER,
                payment_date=date(2027, 1, 15),
                kind=RebateKind.CONDITIONAL_PERFORMANCE,
                rule=rebate_rule,
                basis_value=Decimal("16000"),
                condition_status=RebateConditionStatus.PENDING,
                condition_expression="annual_volume >= 15000 AND zero_defaults",
            )
        )
        assert isinstance(reb_pending.cashflow.amount, ConditionalAmount)
        assert reb_pending.cashflow.amount.certainty is AmountCertainty.CONDITIONAL

        reb_miss = build_rebate_cashflow(
            RebateSpec(
                cashflow_id="REB-MISS",
                instrument_id="AGREE-VOL-2026",
                currency="USD",
                grantor=SELLER,
                beneficiary=BUYER,
                payment_date=date(2027, 1, 15),
                kind=RebateKind.CONDITIONAL_PERFORMANCE,
                rule=rebate_rule,
                basis_value=Decimal("8000"),
                condition_status=RebateConditionStatus.NOT_SATISFIED,
            )
        )
        assert isinstance(reb_miss.cashflow.amount, ZeroAmount)
        assert reb_miss.rebate_amount == Decimal("0")
