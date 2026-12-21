"""Comprehensive unit tests for aggregation/ — 15 grouping dimensions, 8 time buckets, and 7 netting types."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.core.units.currencies import FXFixing
from commodex.instruments.cashflows import (
    AgreementReference,
    CashFlow,
    CashFlowDirection,
    CashFlowMetadata,
    CashFlowType,
    EconomicPurpose,
    KnownAmount,
    NettingEligibility,
    PartyReference,
    ScenarioAmount,
    SettlementMethod,
)
from commodex.instruments.cashflows.aggregation import (
    AggregationDimension,
    CrossCurrencyNettingRule,
    CustomDateBucket,
    NettingAgreementRule,
    NettingRejectionReason,
    NettingType,
    TimeBucketGranularity,
    aggregate_by_time_bucket,
    aggregate_cashflows,
    assign_time_bucket,
    execute_netting,
    extract_dimension_value,
    net_instrument_legs,
)

DESK = PartyReference(
    party_id="DESK-UK",
    role="desk",
    legal_entity_identifier="LEI-DESK-UK-001",
    account_id="ACC-USD-01",
)
BANK = PartyReference(
    party_id="BANK-LDN",
    role="counterparty",
    legal_entity_identifier="LEI-BANK-LDN-999",
    account_id="ACC-BANK-01",
)
OTHER_SUBSIDIARY = PartyReference(
    party_id="BANK-SG",
    role="counterparty",
    legal_entity_identifier="LEI-BANK-SG-888",
)
CCP = PartyReference(
    party_id="CCP-ICEU",
    role="clearing_house",
    legal_entity_identifier="LEI-ICEU-000",
)


class TestCalculationalAggregationAndTimeBuckets:
    def test_all_fifteen_grouping_dimensions_and_multi_currency_preservation(self) -> None:
        assert len(AggregationDimension) == 15

        cf_usd = CashFlow(
            cashflow_id="CF-AGG-USD",
            instrument_id="INST-SWP-1",
            cashflow_type=CashFlowType.SWAP_SETTLEMENT,
            amount=ScenarioAmount(scenario_id="STRESS", value=Decimal("100000"), currency="USD"),
            currency="USD",
            direction=CashFlowDirection.RECEIVE,
            payment_date=date(2026, 7, 15),
            payer=BANK,
            receiver=DESK,
            metadata=CashFlowMetadata(
                commodity_id="CRUDE-BRENT",
                clearing_house_id="ICEU",
                delivery_location_id="ROTTERDAM",
                agreement_reference=AgreementReference(agreement_id="ISDA-2026-01"),
                settlement_method=SettlementMethod.CLEARING_HOUSE,
                attributes={"instrument_family": "energy_swap", "portfolio_id": "BOOK-OIL"},
            ),
        )
        cf_eur = CashFlow(
            cashflow_id="CF-AGG-EUR",
            instrument_id="INST-SWP-1",
            cashflow_type=CashFlowType.FEE,
            amount=KnownAmount(value=Decimal("5000"), currency="EUR"),
            currency="EUR",
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 7, 15),
            payer=DESK,
            receiver=BANK,
            metadata=CashFlowMetadata(
                commodity_id="CRUDE-BRENT",
                clearing_house_id="ICEU",
                delivery_location_id="ROTTERDAM",
                agreement_reference=AgreementReference(agreement_id="ISDA-2026-01"),
                settlement_method=SettlementMethod.CASH_WIRE,
                attributes={"instrument_family": "energy_swap", "portfolio_id": "BOOK-OIL"},
            ),
        )

        # Every single one of the 15 dimensions resolves cleanly
        for dim in AggregationDimension:
            val = extract_dimension_value(cf_usd, dim, perspective_party=DESK)
            assert isinstance(val, str) and len(val) > 0

        assert extract_dimension_value(cf_usd, AggregationDimension.INSTRUMENT) == "INST-SWP-1"
        assert extract_dimension_value(cf_usd, AggregationDimension.INSTRUMENT_FAMILY) == "energy_swap"
        assert extract_dimension_value(cf_usd, AggregationDimension.COMMODITY) == "CRUDE-BRENT"
        assert extract_dimension_value(cf_usd, AggregationDimension.COUNTERPARTY, perspective_party=DESK) == "BANK-LDN"
        assert extract_dimension_value(cf_usd, AggregationDimension.LEGAL_ENTITY, perspective_party=DESK) == "LEI-DESK-UK-001"
        assert extract_dimension_value(cf_usd, AggregationDimension.PORTFOLIO_REFERENCE) == "BOOK-OIL"
        assert extract_dimension_value(cf_usd, AggregationDimension.CLEARING_VENUE) == "ICEU"
        assert extract_dimension_value(cf_usd, AggregationDimension.DELIVERY_LOCATION) == "ROTTERDAM"
        assert extract_dimension_value(cf_usd, AggregationDimension.SCENARIO) == "STRESS"
        assert extract_dimension_value(cf_usd, AggregationDimension.SETTLEMENT_ACCOUNT, perspective_party=DESK) == "ACC-USD-01"

        # Aggregating by portfolio preserves USD and EUR separately (never sums cross-currency!)
        res = aggregate_cashflows(
            (cf_usd, cf_eur),
            dimensions=(AggregationDimension.PORTFOLIO_REFERENCE,),
            perspective_party=DESK,
        )
        assert res.is_contractual_netting is False
        assert len(res.buckets) == 1
        bucket = res.buckets[0]
        assert bucket.totals_by_currency["USD"].net_amount == Decimal("100000")
        assert bucket.totals_by_currency["USD"].projected_net == Decimal("100000")
        assert bucket.totals_by_currency["USD"].determined_net == Decimal("0")
        assert bucket.totals_by_currency["EUR"].net_amount == Decimal("-5000")
        assert bucket.totals_by_currency["EUR"].determined_net == Decimal("-5000")

    def test_all_eight_time_bucket_granularities(self) -> None:
        assert len(TimeBucketGranularity) == 8
        d_summer = date(2026, 7, 15)
        d_winter_jan = date(2027, 1, 20)
        ts = datetime(2026, 7, 15, 14, 35, tzinfo=timezone.utc)

        assert assign_time_bucket(d_summer, TimeBucketGranularity.INTRADAY, timestamp_utc=ts, intraday_interval_minutes=30).bucket_id == "2026-07-15T14:30Z"
        assert assign_time_bucket(d_summer, TimeBucketGranularity.DAILY).bucket_id == "2026-07-15"
        assert assign_time_bucket(d_summer, TimeBucketGranularity.WEEKLY).bucket_id == "2026-W29"
        assert assign_time_bucket(d_summer, TimeBucketGranularity.MONTHLY).bucket_id == "2026-07"
        assert assign_time_bucket(d_summer, TimeBucketGranularity.QUARTERLY).bucket_id == "2026-Q3"
        assert assign_time_bucket(d_summer, TimeBucketGranularity.SEASONAL).bucket_id == "2026-SUMMER"
        assert assign_time_bucket(d_winter_jan, TimeBucketGranularity.SEASONAL).bucket_id == "2026-WINTER"
        assert assign_time_bucket(d_summer, TimeBucketGranularity.CALENDAR_YEAR).bucket_id == "2026"

        custom = (
            CustomDateBucket(bucket_id="H2-2026", start_date=date(2026, 7, 1), end_date=date(2026, 12, 31)),
        )
        assert assign_time_bucket(d_summer, TimeBucketGranularity.CUSTOM, custom_buckets=custom).bucket_id == "H2-2026"

        cf1 = CashFlow(
            cashflow_id="CF-T1",
            instrument_id="I1",
            cashflow_type=CashFlowType.FEE,
            amount=KnownAmount(value=Decimal("100"), currency="USD"),
            currency="USD",
            direction=CashFlowDirection.PAY,
            payment_date=d_summer,
            payer=DESK,
            receiver=BANK,
        )
        tb_res = aggregate_by_time_bucket((cf1,), TimeBucketGranularity.QUARTERLY, perspective_party=DESK)
        assert tb_res.buckets[0].time_bucket is not None
        assert tb_res.buckets[0].time_bucket.bucket_id == "2026-Q3"


class TestContractualPaymentNetting:
    def test_swap_leg_netting_example_preserves_original_gross_cashflows(self) -> None:
        # Prompt example: Floating leg received +$850,000, Fixed leg paid -$800,000 => Net received $50,000
        floating_leg = CashFlow(
            cashflow_id="CF-SWP-FLOAT",
            instrument_id="INST-SWAP-WTI",
            cashflow_type=CashFlowType.SWAP_SETTLEMENT,
            amount=KnownAmount(value=Decimal("850000"), currency="USD"),
            currency="USD",
            direction=CashFlowDirection.RECEIVE,
            payment_date=date(2026, 8, 5),
            payer=BANK,
            receiver=DESK,
            metadata=CashFlowMetadata(
                settlement_method=SettlementMethod.CASH_WIRE,
                netting_eligibility=NettingEligibility.ELIGIBLE,
            ),
        )
        fixed_leg = CashFlow(
            cashflow_id="CF-SWP-FIXED",
            instrument_id="INST-SWAP-WTI",
            cashflow_type=CashFlowType.SWAP_SETTLEMENT,
            amount=KnownAmount(value=Decimal("800000"), currency="USD"),
            currency="USD",
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 8, 5),
            payer=DESK,
            receiver=BANK,
            metadata=CashFlowMetadata(
                settlement_method=SettlementMethod.CASH_WIRE,
                netting_eligibility=NettingEligibility.ELIGIBLE,
            ),
        )

        res = net_instrument_legs((floating_leg, fixed_leg), perspective_party=DESK)
        assert res.modifies_payment_obligation is True
        assert len(res.net_instructions) == 1
        instr = res.net_instructions[0]
        assert instr.gross_inflows == Decimal("850000")
        assert instr.gross_outflows == Decimal("800000")
        assert instr.net_amount == Decimal("50000")
        assert instr.direction is CashFlowDirection.RECEIVE
        assert instr.payer == BANK
        assert instr.receiver == DESK
        # Original gross cashflows are preserved completely intact!
        assert instr.gross_cashflows == (floating_leg, fixed_leg)
        assert res.preserved_gross_cashflows == (floating_leg, fixed_leg)

    def test_same_counterparty_without_agreement_rejected_and_all_validation_rules(self) -> None:
        meta_isda = CashFlowMetadata(
            agreement_reference=AgreementReference(agreement_id="ISDA-MAIN"),
            settlement_method=SettlementMethod.CASH_WIRE,
            netting_eligibility=NettingEligibility.ELIGIBLE,
        )
        cf_a = CashFlow(
            cashflow_id="CF-A",
            instrument_id="INST-1",
            cashflow_type=CashFlowType.SWAP_SETTLEMENT,
            amount=KnownAmount(value=Decimal("300000"), currency="USD"),
            currency="USD",
            direction=CashFlowDirection.RECEIVE,
            payment_date=date(2026, 9, 1),
            payer=BANK,
            receiver=DESK,
            metadata=meta_isda,
        )
        cf_b = CashFlow(
            cashflow_id="CF-B",
            instrument_id="INST-2",
            cashflow_type=CashFlowType.FORWARD_SETTLEMENT,
            amount=KnownAmount(value=Decimal("100000"), currency="USD"),
            currency="USD",
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 9, 1),
            payer=DESK,
            receiver=BANK,
            metadata=meta_isda,
        )
        # Ineligible tax cashflow (excluded by economic purpose AND INELIGIBLE)
        cf_tax = CashFlow(
            cashflow_id="CF-TAX",
            instrument_id="INST-2",
            cashflow_type=CashFlowType.TAX,
            amount=KnownAmount(value=Decimal("15000"), currency="USD"),
            currency="USD",
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 9, 1),
            payer=DESK,
            receiver=BANK,
            metadata=CashFlowMetadata(
                agreement_reference=AgreementReference(agreement_id="ISDA-MAIN"),
                settlement_method=SettlementMethod.CASH_WIRE,
                netting_eligibility=NettingEligibility.INELIGIBLE,
            ),
        )
        # Different legal entity subsidiary
        cf_wrong_le = CashFlow(
            cashflow_id="CF-WRONG-LE",
            instrument_id="INST-3",
            cashflow_type=CashFlowType.SWAP_SETTLEMENT,
            amount=KnownAmount(value=Decimal("50000"), currency="USD"),
            currency="USD",
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 9, 1),
            payer=DESK,
            receiver=OTHER_SUBSIDIARY,
            metadata=meta_isda,
        )

        # 1. Without an explicit agreement, BILATERAL_PAYMENT MUST reject every cashflow (same counterparty != right to net!)
        no_agr = execute_netting((cf_a, cf_b), netting_type=NettingType.BILATERAL_PAYMENT, agreement_rule=None)
        assert len(no_agr.net_instructions) == 0
        assert all(NettingRejectionReason.MISSING_AGREEMENT in e.reasons for e in no_agr.exclusions)

        # 2. Same-currency arithmetic netting works for reporting without altering payment obligations
        arith = execute_netting((cf_a, cf_b), netting_type=NettingType.SAME_CURRENCY_ARITHMETIC, perspective_party=DESK)
        assert arith.modifies_payment_obligation is False
        assert arith.net_instructions[0].net_amount == Decimal("200000")

        # 3. Valid MULTI_TRANSACTION netting under explicit enforceable agreement excludes tax & wrong legal entity
        rule = NettingAgreementRule(
            agreement_id="ISDA-MAIN",
            netting_type=NettingType.MULTI_TRANSACTION,
            enforceable=True,
            party_a=DESK,
            party_b=BANK,
            allowed_settlement_methods=frozenset({SettlementMethod.CASH_WIRE}),
            excluded_economic_purposes=frozenset({EconomicPurpose.TAX}),
        )
        mt = execute_netting(
            (cf_a, cf_b, cf_tax, cf_wrong_le),
            netting_type=NettingType.MULTI_TRANSACTION,
            agreement_rule=rule,
            perspective_party=DESK,
        )
        assert len(mt.net_instructions) == 1
        assert mt.net_instructions[0].net_amount == Decimal("200000")
        assert len(mt.exclusions) == 2
        excl_map = {e.cashflow_id: e.reasons for e in mt.exclusions}
        assert NettingRejectionReason.NETTING_ELIGIBILITY_DENIED in excl_map["CF-TAX"]
        assert NettingRejectionReason.LEGAL_ENTITY_INCOMPATIBLE in excl_map["CF-WRONG-LE"]

    def test_clearing_cross_currency_and_closeout_netting(self) -> None:
        # 1. CLEARING netting
        clr_cf1 = CashFlow(
            cashflow_id="CF-CLR-1",
            instrument_id="FUT-1",
            cashflow_type=CashFlowType.VARIATION_MARGIN,
            amount=KnownAmount(value=Decimal("75000"), currency="USD"),
            currency="USD",
            direction=CashFlowDirection.RECEIVE,
            payment_date=date(2026, 9, 10),
            payer=CCP,
            receiver=DESK,
            metadata=CashFlowMetadata(
                clearing_house_id="ICEU",
                settlement_method=SettlementMethod.CLEARING_HOUSE,
                netting_eligibility=NettingEligibility.MULTILATERAL_ONLY,
            ),
        )
        clr_cf2 = CashFlow(
            cashflow_id="CF-CLR-2",
            instrument_id="FUT-2",
            cashflow_type=CashFlowType.VARIATION_MARGIN,
            amount=KnownAmount(value=Decimal("25000"), currency="USD"),
            currency="USD",
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 9, 10),
            payer=DESK,
            receiver=CCP,
            metadata=CashFlowMetadata(
                clearing_house_id="ICEU",
                settlement_method=SettlementMethod.CLEARING_HOUSE,
                netting_eligibility=NettingEligibility.ELIGIBLE,
            ),
        )
        clr_rule = NettingAgreementRule(
            agreement_id="ICEU-RULES",
            netting_type=NettingType.CLEARING,
            clearing_house_id="ICEU",
            require_matching_agreement_reference=False,
        )
        clr_res = execute_netting((clr_cf1, clr_cf2), netting_type=NettingType.CLEARING, agreement_rule=clr_rule, perspective_party=DESK)
        assert clr_res.net_instructions[0].net_amount == Decimal("50000")

        # 2. CROSS_CURRENCY netting requires explicit FX conversion rule
        with pytest.raises(ValueError, match="cross_currency_rule"):
            execute_netting((clr_cf1,), netting_type=NettingType.CROSS_CURRENCY)

        ts = datetime(2026, 9, 10, 14, 15, tzinfo=timezone.utc)
        eur_usd = FXFixing(
            base="EUR",
            quote="USD",
            rate=Decimal("1.10"),
            source="ECB",
            timestamp=ts,
            tenor="spot",
            methodology="ref",
        )
        cc_meta = CashFlowMetadata(
            agreement_reference=AgreementReference(agreement_id="ISDA-CC"),
            settlement_method=SettlementMethod.CASH_WIRE,
            netting_eligibility=NettingEligibility.ELIGIBLE,
        )
        cc_usd = CashFlow(
            cashflow_id="CF-CC-USD",
            instrument_id="I1",
            cashflow_type=CashFlowType.SWAP_SETTLEMENT,
            amount=KnownAmount(value=Decimal("200000"), currency="USD"),
            currency="USD",
            direction=CashFlowDirection.RECEIVE,
            payment_date=date(2026, 9, 12),
            payer=BANK,
            receiver=DESK,
            metadata=cc_meta,
        )
        cc_eur = CashFlow(
            cashflow_id="CF-CC-EUR",
            instrument_id="I2",
            cashflow_type=CashFlowType.SWAP_SETTLEMENT,
            amount=KnownAmount(value=Decimal("100000"), currency="EUR"),
            currency="EUR",
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 9, 12),
            payer=DESK,
            receiver=BANK,
            metadata=cc_meta,
        )
        cc_rule = NettingAgreementRule(
            agreement_id="ISDA-CC",
            netting_type=NettingType.CROSS_CURRENCY,
            party_a=DESK,
            party_b=BANK,
            cross_currency_rule=CrossCurrencyNettingRule(
                target_currency="USD",
                conversion_date=date(2026, 9, 10),
                fx_fixings_by_source_currency={"EUR": eur_usd},
                required_source="ECB",
            ),
        )
        # +200,000 USD - (100,000 EUR * 1.10 = 110,000 USD) = +90,000 USD net
        cc_res = execute_netting((cc_usd, cc_eur), netting_type=NettingType.CROSS_CURRENCY, agreement_rule=cc_rule, perspective_party=DESK)
        assert cc_res.net_instructions[0].currency == "USD"
        assert cc_res.net_instructions[0].net_amount == Decimal("90000.00")
        assert len(cc_res.net_instructions[0].fx_conversions) == 1

        # 3. CLOSEOUT netting accepts CLOSEOUT_ONLY across differing original dates, rejects PAYMENT_ONLY
        co_1 = CashFlow(
            cashflow_id="CF-CO-1",
            instrument_id="I1",
            cashflow_type=CashFlowType.CLOSEOUT,
            amount=KnownAmount(value=Decimal("500000"), currency="USD"),
            currency="USD",
            direction=CashFlowDirection.RECEIVE,
            payment_date=date(2026, 10, 1),
            payer=BANK,
            receiver=DESK,
            metadata=CashFlowMetadata(
                agreement_reference=AgreementReference(agreement_id="ISDA-CO"),
                netting_eligibility=NettingEligibility.CLOSEOUT_ONLY,
            ),
        )
        co_2 = CashFlow(
            cashflow_id="CF-CO-2",
            instrument_id="I2",
            cashflow_type=CashFlowType.CLOSEOUT,
            amount=KnownAmount(value=Decimal("320000"), currency="USD"),
            currency="USD",
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 11, 15),
            payer=DESK,
            receiver=BANK,
            metadata=CashFlowMetadata(
                agreement_reference=AgreementReference(agreement_id="ISDA-CO"),
                netting_eligibility=NettingEligibility.ELIGIBLE,
            ),
        )
        co_pay_only = CashFlow(
            cashflow_id="CF-PAY-ONLY",
            instrument_id="I3",
            cashflow_type=CashFlowType.FEE,
            amount=KnownAmount(value=Decimal("10000"), currency="USD"),
            currency="USD",
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 10, 1),
            payer=DESK,
            receiver=BANK,
            metadata=CashFlowMetadata(
                agreement_reference=AgreementReference(agreement_id="ISDA-CO"),
                netting_eligibility=NettingEligibility.PAYMENT_ONLY,
            ),
        )
        co_rule = NettingAgreementRule(
            agreement_id="ISDA-CO",
            netting_type=NettingType.CLOSEOUT,
            party_a=DESK,
            party_b=BANK,
            closeout_date=date(2026, 9, 20),
        )
        co_res = execute_netting((co_1, co_2, co_pay_only), netting_type=NettingType.CLOSEOUT, agreement_rule=co_rule, perspective_party=DESK)
        assert len(co_res.net_instructions) == 1
        assert co_res.net_instructions[0].net_amount == Decimal("180000")
        assert co_res.net_instructions[0].payment_date == date(2026, 9, 20)
        assert len(co_res.exclusions) == 1
        assert co_res.exclusions[0].cashflow_id == "CF-PAY-ONLY"
