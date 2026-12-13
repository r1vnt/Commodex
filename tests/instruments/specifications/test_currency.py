"""Unit tests for commodex.instruments.specifications.currency."""

from __future__ import annotations

from decimal import Decimal

import pytest

from commodex.core.conventions.settlement import SettlementCurrencyRule
from commodex.instruments.specifications.currency import (
    ClearingCurrencySpecification,
    ConversionRegime,
    CurrencyRole,
    CurrencyRoleAssignment,
    CurrencySpecification,
    FxFallbackPolicy,
    FxFixingTiming,
    FxQuotationConvention,
    FxReferenceSpecification,
    PaymentCurrencySpecification,
    QuantoSpecification,
    QuotationCurrencySpecification,
    SettlementCurrencySpecification,
)


def test_same_currency_and_minor_unit_roles() -> None:
    # All 9 required currency roles exist
    assert {r.value for r in CurrencyRole} == {
        "quotation",
        "contract",
        "settlement",
        "invoice",
        "payment",
        "premium",
        "margin",
        "clearing",
        "fx_reference",
    }

    # Same-currency UK NBP gas quoted in GBp/therm, settled/cleared in GBP
    nbp = CurrencySpecification.same_currency(
        "gbp",
        minor_unit_code="GBp",
        minor_unit_factor=100,
        clearing_house_id="ICE_CLEAR_EUROPE",
        payment_calendar_id="UK_BANK",
    )
    assert nbp.quotation.currency == "GBP"
    assert nbp.quotation.is_minor_unit_quoted is True
    assert nbp.quotation.minor_unit_code == "GBp"
    assert nbp.quotation.minor_unit_factor == Decimal("100")
    assert nbp.conversion_regime is ConversionRegime.SAME_CURRENCY
    assert nbp.is_cross_currency is False
    assert nbp.role_currencies[CurrencyRole.QUOTATION] == "GBP"
    assert nbp.role_currencies[CurrencyRole.SETTLEMENT] == "GBP"
    assert nbp.role_currencies[CurrencyRole.CLEARING] == "GBP"
    assert nbp.role_currencies[CurrencyRole.MARGIN] == "GBP"
    assert nbp.referenced_calendars == ("UK_BANK",)

    assign = CurrencyRoleAssignment(
        role=CurrencyRole.QUOTATION,
        currency="USD",
        minor_unit_code="USc",
        minor_unit_factor=Decimal("100"),
    )
    assert assign.currency == "USD"
    assert assign.minor_unit_factor == Decimal("100")


def test_cross_currency_quanto_and_external_conversion_rules() -> None:
    # 1. Cross-currency via FX benchmark reference (USD quote -> EUR settle/invoice/clear, GBP payment)
    fx_eurusd = FxReferenceSpecification(
        base_currency="EUR",
        quote_currency="USD",
        fx_benchmark_id="WM_REUTERS_4PM_EURUSD",
        provider_id="WMR",
        quotation_convention=FxQuotationConvention.QUOTE_PER_BASE,
        fixing_timing=FxFixingTiming.PRICING_PERIOD_AVERAGE,
        fixing_calendar_id="TARGET2",
        rounding_decimals=5,
        fallback_policy=FxFallbackPolicy.SUBSTITUTE_FIXING,
        fallback_benchmark_id="ECB_EURUSD",
    )
    fx_eurgbp = FxReferenceSpecification(
        base_currency="EUR",
        quote_currency="GBP",
        fx_benchmark_id="ECB_EURGBP",
        fixing_calendar_id="TARGET2",
    )
    assert fx_eurusd.pair_code == "EUR/USD"
    assert fx_eurusd.covers_pair("USD", "EUR") is True  # inverse allowed

    cross = CurrencySpecification(
        quotation=QuotationCurrencySpecification(currency="USD"),
        settlement=SettlementCurrencySpecification(
            currency="EUR",
            premium_currency="EUR",
            fx_reference=fx_eurusd,
            settlement_currency_rule=SettlementCurrencyRule(
                settlement_currency="EUR",
                quote_currency="USD",
                fx_benchmark_id="WM_REUTERS_4PM_EURUSD",
            ),
        ),
        payment=PaymentCurrencySpecification(
            payment_currency="GBP",
            invoice_currency="EUR",
            permitted_payment_currencies=("GBP", "EUR"),
            fx_reference=fx_eurgbp,
            payment_calendar_id="UK_BANK",
        ),
        clearing=ClearingCurrencySpecification(
            clearing_currency="EUR",
            margin_currency="EUR",
            eligible_margin_currencies=("EUR", "USD", "GBP"),
            clearing_house_id="ECC",
        ),
    )
    assert cross.is_cross_currency is True
    assert cross.conversion_regime is ConversionRegime.CROSS_CURRENCY
    assert cross.role_currencies[CurrencyRole.QUOTATION] == "USD"
    assert cross.role_currencies[CurrencyRole.SETTLEMENT] == "EUR"
    assert cross.role_currencies[CurrencyRole.INVOICE] == "EUR"
    assert cross.role_currencies[CurrencyRole.PAYMENT] == "GBP"
    assert cross.role_currencies[CurrencyRole.PREMIUM] == "EUR"
    assert cross.role_currencies[CurrencyRole.CLEARING] == "EUR"
    assert cross.role_currencies[CurrencyRole.MARGIN] == "EUR"
    assert cross.referenced_fx_benchmarks == ("WM_REUTERS_4PM_EURUSD", "ECB_EURUSD", "ECB_EURGBP")
    assert cross.referenced_calendars == ("TARGET2", "UK_BANK")

    # 2. Quanto conversion (USD quoted, EUR settled at fixed rate 1.0)
    quanto_spec = CurrencySpecification(
        quotation=QuotationCurrencySpecification(currency="USD"),
        settlement=SettlementCurrencySpecification(
            currency="EUR",
            conversion_regime=ConversionRegime.QUANTO,
        ),
        quanto=QuantoSpecification(
            source_currency="USD",
            target_currency="EUR",
            fixed_fx_rate=Decimal("1"),
            convention_id="CUSTOM.QUANTO.1TO1",
        ),
    )
    assert quanto_spec.conversion_regime is ConversionRegime.QUANTO
    assert quanto_spec.is_cross_currency is True

    # 3. Externally specified conversion rule
    ext_spec = CurrencySpecification(
        quotation=QuotationCurrencySpecification(currency="USD"),
        settlement=SettlementCurrencySpecification(
            currency="JPY",
            conversion_regime=ConversionRegime.EXTERNAL_RULE,
            external_conversion_rule_id="BILATERAL.FX.ANNEX.4",
        ),
    )
    assert ext_spec.conversion_regime is ConversionRegime.EXTERNAL_RULE


def test_currency_validation_and_reporting_currency_exclusion() -> None:
    # Missing FX/quanto/external rule on cross-currency transition
    with pytest.raises(ValueError, match="Cross-currency role transition"):
        CurrencySpecification(
            quotation=QuotationCurrencySpecification(currency="USD"),
            settlement=SettlementCurrencySpecification(currency="EUR"),
        )

    # Reject reporting currency embedded in permanent product specification
    with pytest.raises(ValueError, match="Reporting currency belongs to the portfolio"):
        CurrencySpecification(
            quotation=QuotationCurrencySpecification(currency="USD"),
            settlement=SettlementCurrencySpecification(currency="USD"),
            metadata={"reporting_currency": "CHF"},
        )

    # Conflicting role currencies rejected
    with pytest.raises(ValueError, match="conflicts with settlement.invoice_currency"):
        CurrencySpecification(
            quotation=QuotationCurrencySpecification(currency="USD"),
            settlement=SettlementCurrencySpecification(currency="USD", invoice_currency="USD"),
            invoice_currency="EUR",
            external_conversion_rule_id="EXT.FX",
        )

    # Ineligible margin currency rejected
    with pytest.raises(ValueError, match="eligible_margin_currencies"):
        CurrencySpecification(
            quotation=QuotationCurrencySpecification(currency="USD"),
            settlement=SettlementCurrencySpecification(currency="USD"),
            clearing=ClearingCurrencySpecification(
                clearing_currency="USD",
                eligible_margin_currencies=("USD", "EUR"),
            ),
            margin_currency="JPY",
        )

    # Invalid ISO code, binary float quanto rate, and identical FX pair rejected
    with pytest.raises(ValueError, match="3-letter ISO"):
        QuotationCurrencySpecification(currency="US$")
    with pytest.raises(ValueError, match="two distinct currencies"):
        FxReferenceSpecification(base_currency="USD", quote_currency="USD", fx_benchmark_id="X")
    with pytest.raises(TypeError, match="exact Decimal"):
        QuantoSpecification(source_currency="USD", target_currency="EUR", fixed_fx_rate=1.05)  # type: ignore[arg-type]
