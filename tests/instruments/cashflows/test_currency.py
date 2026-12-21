"""Comprehensive unit tests for currency/ — multi-currency roles, strict FX fixings, triangulation, splits, substitutions, and 7-level rounding."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.core.conventions.enums import RoundingMode
from commodex.core.units.currencies import CurrencySettlementRule, FXFixing, FXRateSet
from commodex.instruments.cashflows import (
    CashFlow,
    CashFlowDirection,
    CashFlowStatus,
    CashFlowType,
    KnownAmount,
    Money,
    PartyReference,
    UnresolvedAmount,
)
from commodex.instruments.cashflows.currency import (
    ContractualFixedFXRate,
    CurrencyRole,
    CurrencySplitLeg,
    CurrencySubstitutionRule,
    CurrencySubstitutionTrigger,
    FXFixingRequirement,
    FXRateBasis,
    LevelRoundingRule,
    MultiCurrencyProfile,
    RoundingLevel,
    RoundingSchedule,
    convert_cashflow_currency,
    resolve_fx_conversion,
    split_cashflow_payment_currencies,
    substitute_cashflow_currency,
)

BUYER = PartyReference(party_id="BUYER-1", role="buyer")
SELLER = PartyReference(party_id="SELLER-1", role="seller")


class TestCurrencyRolesAndStrictFX:
    def test_all_six_currency_roles_and_fractional_quotation(self) -> None:
        profile = MultiCurrencyProfile(
            quotation_currency="GBp",
            contract_currency="GBP",
            invoice_currency="USD",
            settlement_currency="EUR",
            collateral_currency="USD",
            reporting_currency="CHF",
            eligible_payment_currencies=("EUR", "USD"),
        )
        assert profile.currency_for(CurrencyRole.QUOTATION) == "GBp"
        assert profile.currency_for(CurrencyRole.CONTRACT) == "GBP"
        assert profile.currency_for(CurrencyRole.INVOICE) == "USD"
        assert profile.currency_for(CurrencyRole.SETTLEMENT) == "EUR"
        assert profile.currency_for(CurrencyRole.COLLATERAL) == "USD"
        assert profile.currency_for(CurrencyRole.REPORTING) == "CHF"
        assert profile.is_cross_currency is True

        # Fractional currency only permitted for quotation, not settlement
        with pytest.raises(ValueError, match="Fractional currency unit"):
            MultiCurrencyProfile(settlement_currency="GBp")

    def test_usd_quoted_settled_in_eur_inverse_fixing_retains_full_audit_and_rejects_wrong_date(self) -> None:
        # Prompt example: USD cashflow settled in EUR under a contractually specified USD-per-EUR fixing:
        # C_EUR = C_USD / X_{USD/EUR}
        # 1 EUR = 1.10 USD => FXFixing(base="EUR", quote="USD", rate=1.10)
        fixing_dt = datetime(2026, 7, 15, 14, 15, tzinfo=timezone.utc)
        ecb_fixing = FXFixing(
            base="EUR",
            quote="USD",
            rate=Decimal("1.10"),
            source="ECB",
            timestamp=fixing_dt,
            tenor="spot",
            methodology="reference_fixing",
        )
        cf_usd = CashFlow(
            cashflow_id="CF-OIL-USD",
            instrument_id="INST-OIL-1",
            cashflow_type=CashFlowType.DELIVERY_PAYMENT,
            amount=KnownAmount(value=Decimal("110000"), currency="USD"),
            currency="USD",
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 7, 17),
            payer=BUYER,
            receiver=SELLER,
        )
        req = FXFixingRequirement(
            source_currency="USD",
            target_currency="EUR",
            conversion_date=date(2026, 7, 15),
            source_role=CurrencyRole.QUOTATION,
            target_role=CurrencyRole.SETTLEMENT,
            required_source="ECB",
        )
        out = convert_cashflow_currency(
            cf_usd,
            req,
            new_cashflow_id="CF-OIL-EUR",
            fx_fixing=ecb_fixing,
        )
        assert out.conversion.resolved is True
        assert out.conversion.rate_basis is FXRateBasis.INVERSE
        assert out.conversion.original_money == Money(Decimal("110000"), "USD")
        assert out.conversion.unrounded_converted_amount == Decimal("100000")
        assert out.conversion.converted_money == Money(Decimal("100000"), "EUR")
        assert out.conversion.applied_fixings == (ecb_fixing,)
        assert out.cashflow.currency == "EUR"
        assert out.cashflow.amount.value == Decimal("100000")
        assert out.cashflow.metadata.attributes["original_amount"] == "110000"
        assert out.cashflow.metadata.attributes["original_currency"] == "USD"
        assert out.cashflow.metadata.attributes["fx_sources"] == ("ECB",)
        assert out.cashflow.metadata.attributes["fx_conversion_date"] == "2026-07-15"

        # NEVER silently convert using latest available rate when contract requires 2026-07-15
        latest_fixing = FXFixing(
            base="EUR",
            quote="USD",
            rate=Decimal("1.12"),
            source="ECB",
            timestamp=datetime(2026, 7, 16, 14, 15, tzinfo=timezone.utc),
            tenor="spot",
            methodology="reference_fixing",
        )
        with pytest.raises(ValueError, match="does not match required contractual conversion_date"):
            convert_cashflow_currency(cf_usd, req, fx_fixing=latest_fixing)

        # Wrong source also rejected
        wrong_source = FXFixing(
            base="EUR",
            quote="USD",
            rate=Decimal("1.10"),
            source="BFIX",
            timestamp=fixing_dt,
            tenor="spot",
            methodology="reference_fixing",
        )
        with pytest.raises(ValueError, match="does not match required contractual source"):
            convert_cashflow_currency(cf_usd, req, fx_fixing=wrong_source)

    def test_future_unresolved_fx_fixing_and_contractual_fixed_rate(self) -> None:
        cf_usd = CashFlow(
            cashflow_id="CF-FWD-USD",
            instrument_id="INST-FWD-1",
            cashflow_type=CashFlowType.FORWARD_SETTLEMENT,
            amount=KnownAmount(value=Decimal("50000"), currency="USD"),
            currency="USD",
            direction=CashFlowDirection.RECEIVE,
            payment_date=date(2026, 12, 20),
            payer=BUYER,
            receiver=SELLER,
        )
        req = FXFixingRequirement(
            source_currency="USD",
            target_currency="EUR",
            conversion_date=date(2026, 12, 18),
            required_source="WM/Refinitiv",
        )
        # No fixing supplied yet => UnresolvedAmount (never silent zero or fallback)
        pending = convert_cashflow_currency(cf_usd, req)
        assert pending.conversion.resolved is False
        assert isinstance(pending.cashflow.amount, UnresolvedAmount)
        assert pending.cashflow.status is CashFlowStatus.UNRESOLVED
        assert pending.cashflow.currency == "EUR"
        assert pending.cashflow.metadata.attributes["original_amount"] == "50000"

        # Contractually fixed rate (USD per EUR = 1.25 => 50,000 USD / 1.25 = 40,000 EUR)
        fixed = ContractualFixedFXRate.quote_per_base(
            quote_currency="USD",
            base_currency="EUR",
            rate=Decimal("1.25"),
            clause_reference="Annex-FX-4.2",
        )
        fixed_out = convert_cashflow_currency(cf_usd, req, fixed_rate=fixed)
        assert fixed_out.conversion.resolved is True
        assert fixed_out.conversion.rate_basis is FXRateBasis.CONTRACTUALLY_FIXED
        assert fixed_out.cashflow.amount.value == Decimal("40000")

    def test_fx_triangulation_via_coherent_rate_set(self) -> None:
        ts = datetime(2026, 8, 1, 16, 0, tzinfo=timezone.utc)
        gbp_usd = FXFixing(
            base="GBP",
            quote="USD",
            rate=Decimal("1.25"),
            source="WM",
            timestamp=ts,
            tenor="spot",
            methodology="4pm_london",
        )
        usd_jpy = FXFixing(
            base="USD",
            quote="JPY",
            rate=Decimal("150"),
            source="WM",
            timestamp=ts,
            tenor="spot",
            methodology="4pm_london",
        )
        rate_set = FXRateSet([gbp_usd, usd_jpy], as_of=ts)

        req = FXFixingRequirement(
            source_currency="GBP",
            target_currency="JPY",
            conversion_date=date(2026, 8, 1),
            required_source="WM",
            triangulation_pivot="USD",
        )
        # 1,000 GBP * 1.25 * 150 = 187,500 JPY
        res = resolve_fx_conversion(Money(Decimal("1000"), "GBP"), req, fx_rate_set=rate_set)
        assert res.resolved is True
        assert res.rate_basis is FXRateBasis.TRIANGULATED
        assert len(res.triangulation_legs) == 2
        assert res.triangulation_legs[0].to_currency == "USD"
        assert res.triangulation_legs[1].to_currency == "JPY"
        assert res.unrounded_converted_amount == Decimal("187500.00")
        assert res.converted_money == Money(Decimal("187500.00"), "JPY")


class TestSplitsSubstitutionAndSevenLevelRounding:
    def test_multi_currency_payment_split_and_contractual_substitution(self) -> None:
        ts = datetime(2026, 9, 10, 14, 15, tzinfo=timezone.utc)
        eur_usd = FXFixing(
            base="EUR",
            quote="USD",
            rate=Decimal("1.25"),
            source="ECB",
            timestamp=ts,
            tenor="spot",
            methodology="reference",
        )
        cf_usd = CashFlow(
            cashflow_id="CF-SPLIT-1",
            instrument_id="INST-LNG-1",
            cashflow_type=CashFlowType.DELIVERY_PAYMENT,
            amount=KnownAmount(value=Decimal("100000"), currency="USD"),
            currency="USD",
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 9, 12),
            payer=BUYER,
            receiver=SELLER,
        )

        # 60% in USD (60,000 USD) + 40% in EUR (40,000 USD / 1.25 = 32,000 EUR)
        split = split_cashflow_payment_currencies(
            cf_usd,
            (
                CurrencySplitLeg(payment_currency="USD", share=Decimal("0.60"), conversion_date=date(2026, 9, 10)),
                CurrencySplitLeg(
                    payment_currency="EUR",
                    share=Decimal("0.40"),
                    conversion_date=date(2026, 9, 10),
                    required_source="ECB",
                    fx_fixing=eur_usd,
                ),
            ),
        )
        assert len(split.cashflows) == 2
        assert split.cashflows[0].currency == "USD"
        assert split.cashflows[0].amount.value == Decimal("60000.00")
        assert split.cashflows[1].currency == "EUR"
        assert split.cashflows[1].amount.value == Decimal("32000")

        # Contractual currency substitution (USD -> EUR permitted on FX disruption with consent)
        sub_rule = CurrencySubstitutionRule(
            contracted_currency="USD",
            permitted_substitute_currencies=("EUR", "GBP"),
            allowed_triggers=(CurrencySubstitutionTrigger.FX_DISRUPTION,),
            clause_reference="Clause 14.3 Currency Fallback",
            requires_counterparty_consent=True,
        )
        # Reject unpermitted currency (JPY)
        with pytest.raises(ValueError, match="not contractually permitted"):
            substitute_cashflow_currency(
                cf_usd,
                rule=sub_rule,
                substitute_currency="JPY",
                trigger=CurrencySubstitutionTrigger.FX_DISRUPTION,
                conversion_date=date(2026, 9, 10),
                counterparty_consent_obtained=True,
                fx_fixing=eur_usd,
            )
        # Reject missing consent
        with pytest.raises(ValueError, match="requires counterparty consent"):
            substitute_cashflow_currency(
                cf_usd,
                rule=sub_rule,
                substitute_currency="EUR",
                trigger=CurrencySubstitutionTrigger.FX_DISRUPTION,
                conversion_date=date(2026, 9, 10),
                counterparty_consent_obtained=False,
                fx_fixing=eur_usd,
            )
        # Permitted substitution succeeds with full provenance
        sub_out = substitute_cashflow_currency(
            cf_usd,
            rule=sub_rule,
            substitute_currency="EUR",
            trigger=CurrencySubstitutionTrigger.FX_DISRUPTION,
            conversion_date=date(2026, 9, 10),
            counterparty_consent_obtained=True,
            fx_fixing=eur_usd,
        )
        assert sub_out.cashflow.currency == "EUR"
        assert sub_out.cashflow.amount.value == Decimal("80000")
        assert sub_out.cashflow.metadata.attributes["currency_substitution_applied"] is True
        assert sub_out.cashflow.metadata.attributes["original_contracted_currency"] == "USD"

    def test_all_seven_configurable_rounding_levels_preserving_unrounded_audit(self) -> None:
        chf_cash_rule = CurrencySettlementRule(
            currency="CHF",
            increment=Decimal("0.05"),
            method="cash",
        )
        schedule = RoundingSchedule.from_rules(
            LevelRoundingRule(level=RoundingLevel.QUANTITY, decimal_places=3, rounding_mode=RoundingMode.HALF_UP),
            LevelRoundingRule(level=RoundingLevel.UNIT_PRICE, decimal_places=4, rounding_mode=RoundingMode.HALF_EVEN),
            LevelRoundingRule(level=RoundingLevel.INDIVIDUAL_CASHFLOW, decimal_places=2, rounding_mode=RoundingMode.HALF_EVEN),
            LevelRoundingRule(level=RoundingLevel.INVOICE_LINE, decimal_places=2, rounding_mode=RoundingMode.HALF_UP),
            LevelRoundingRule(level=RoundingLevel.CONSOLIDATED_INVOICE, decimal_places=2, rounding_mode=RoundingMode.HALF_EVEN),
            LevelRoundingRule(level=RoundingLevel.FX_CONVERSION, decimal_places=2, rounding_mode=RoundingMode.HALF_UP),
            LevelRoundingRule(level=RoundingLevel.FINAL_PAYMENT, settlement_rule=chf_cash_rule),
        )

        # 1. QUANTITY + 2. UNIT_PRICE + 3. INDIVIDUAL_CASHFLOW
        cons = schedule.compute_consideration(
            Decimal("100.1236"),
            Decimal("50.12346"),
            currency="USD",
        )
        assert cons.quantity_audit.unrounded_value == Decimal("100.1236")
        assert cons.quantity_audit.rounded_value == Decimal("100.124")
        assert cons.unit_price_audit.rounded_value == Decimal("50.1235")
        # 100.124 * 50.1235 = 5018.565314 -> rounded to 2dp = 5018.57
        assert cons.unrounded_consideration == Decimal("5018.5653140")
        assert cons.final_amount == Decimal("5018.57")
        assert cons.consideration_audit.rounding_difference == Decimal("0.0046860")

        # 4. INVOICE_LINE + 5. CONSOLIDATED_INVOICE
        line_audits, consol_audit = schedule.round_consolidated_invoice(
            (Decimal("100.005"), Decimal("200.005")),
            currency="EUR",
        )
        assert line_audits[0].rounded_value == Decimal("100.01")
        assert line_audits[1].rounded_value == Decimal("200.01")
        assert consol_audit.rounded_value == Decimal("300.02")

        # 6. FX_CONVERSION rounding preserves exact unrounded converted value
        ts = datetime(2026, 10, 1, 12, 0, tzinfo=timezone.utc)
        fx = FXFixing(
            base="EUR",
            quote="USD",
            rate=Decimal("1.08"),
            source="ECB",
            timestamp=ts,
            tenor="spot",
            methodology="ref",
        )
        fx_res = resolve_fx_conversion(
            Money(Decimal("1000"), "USD"),
            FXFixingRequirement(source_currency="USD", target_currency="EUR", conversion_date=date(2026, 10, 1)),
            fx_fixing=fx,
            rounding_schedule=schedule,
        )
        assert fx_res.rounding_audit is not None
        assert fx_res.unrounded_converted_amount != fx_res.rounded_converted_amount
        assert fx_res.rounded_converted_amount == Decimal("925.93")  # 1000 / 1.08 = 925.925925...

        # 7. FINAL_PAYMENT rounding via core.units CurrencySettlementRule (CHF 0.05 cash increment)
        fp_audit = schedule.round_final_payment(Decimal("123.47"), currency="CHF")
        assert fp_audit.unrounded_value == Decimal("123.47")
        assert fp_audit.rounded_value == Decimal("123.45")
        assert fp_audit.rounding_difference == Decimal("-0.02")
