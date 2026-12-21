"""Unit tests for core-integrated Money, fractional quotations, FX conversion, precision, and MoneyBasket."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from commodex.core.conventions.enums import RoundingMode
from commodex.core.units.registry import ureg
from commodex.instruments.cashflows import (
    CurrencyBasket,
    CurrencyCode,
    CurrencyConversion,
    CurrencySettlementRule,
    FXFixing,
    FXRateSet,
    Money,
    MoneyBasket,
    MoneyPrecisionBasis,
    convert_money,
    sum_money,
)


class TestCoreCurrencyIntegrationAndFractionalUnits:
    def test_currency_specific_precision_from_core_catalog(self) -> None:
        usd = Money(Decimal("100.125"), "USD")
        jpy = Money(Decimal("1500.6"), "JPY")
        kwd = Money(Decimal("12.3456"), "KWD")

        assert usd.minor_digits == 2
        assert jpy.minor_digits == 0
        assert kwd.minor_digits == 3
        assert usd.currency_definition.code == "USD"
        assert jpy.to_cash_precision() == Money(Decimal("1501"), "JPY")
        assert kwd.to_cash_precision() == Money(Decimal("12.346"), "KWD")

    def test_unknown_and_non_currency_units_rejected(self) -> None:
        with pytest.raises(ValueError, match="Unknown currency"):
            Money(Decimal("10"), "ZZZ")
        with pytest.raises(ValueError, match="pure currency"):
            Money(Decimal("10"), "bbl")
        with pytest.raises(ValueError, match="mixed-case"):
            Money(Decimal("10"), "UsD")

    def test_fractional_currency_quotations_gbp_pence_and_cents(self) -> None:
        pence = Money(Decimal("275.5"), "GBp")
        assert pence.currency == "GBp"
        assert pence.major_currency == CurrencyCode("GBP")
        assert pence.is_fractional is True
        assert pence.scale_to_major == Decimal("0.01")

        pounds = pence.to_major()
        assert pounds == Money(Decimal("2.755"), "GBP")
        assert pounds.is_fractional is False
        assert pounds.to_unit("GBp") == pence
        assert pence.is_economically_equal(pounds) is True

        # Exact pint Quantity round-trip (Pint canonicalises 'GBp' to 'GBP_penny')
        qty = pence.to_quantity()
        assert qty == ureg.Quantity(Decimal("275.5"), "GBp")
        assert Money.from_quantity(qty).is_economically_equal(pence) is True
        assert Money.from_quantity(qty, currency_label="GBp") == pence
        assert Money(Decimal("275.5"), "GBp").round_settlement() == Money(Decimal("276"), "GBp")

        # USD_cent fractional unit
        cents = Money(Decimal("450"), "USD_cent")
        assert cents.major_currency == CurrencyCode("USD")
        assert cents.to_major() == Money(Decimal("4.50"), "USD")

        # Cannot silently add GBp and GBP without explicit unit conversion
        with pytest.raises(ValueError, match="different denominations"):
            _ = pence + pounds
        # Cannot convert unit across different major currencies without FX
        with pytest.raises(ValueError, match="explicit FX conversion"):
            pence.to_unit("USD")


class TestMoneyArithmeticComparisonAndNegatives:
    def test_negative_values_and_arithmetic(self) -> None:
        a = Money(Decimal("-250.50"), "EUR")
        b = Money(Decimal("100.25"), "EUR")

        assert a.is_negative is True
        assert a.is_positive is False
        assert (-a) == Money(Decimal("250.50"), "EUR")
        assert abs(a) == Money(Decimal("250.50"), "EUR")
        assert (+a) == a
        assert a + b == Money(Decimal("-150.25"), "EUR")
        assert b - a == Money(Decimal("350.75"), "EUR")
        assert a * Decimal("2") == Money(Decimal("-501.00"), "EUR")
        assert 2 * b == Money(Decimal("200.50"), "EUR")
        assert (b / Decimal("2")) == Money(Decimal("50.125"), "EUR")
        assert (Money(Decimal("300"), "EUR") / Money(Decimal("150"), "EUR")) == Decimal("2")

        assert sum_money([a, b]) == Money(Decimal("-150.25"), "EUR")
        assert sum_money([], currency="EUR") == Money(Decimal("0"), "EUR")

    def test_equality_hashing_and_ordering(self) -> None:
        m1 = Money(Decimal("10.0"), "USD")
        m2 = Money(Decimal("10.00"), "USD")
        m3 = Money(Decimal("20.00"), "USD")
        eur = Money(Decimal("10.00"), "EUR")

        assert m1 == m2
        assert hash(m1) == hash(m2)
        assert m1 != eur
        assert m1 < m3
        assert m1 <= m2
        assert m3 > m2
        assert m3 >= m3

        # Cross-currency comparison and arithmetic rejected
        with pytest.raises(ValueError, match="different currencies"):
            _ = m1 + eur
        with pytest.raises(ValueError, match="different currencies"):
            _ = m1 < eur
        with pytest.raises(ValueError, match="different currencies"):
            _ = m1 / eur
        with pytest.raises(TypeError, match="float"):
            _ = m1 * 1.5  # type: ignore[operator]
        with pytest.raises(ZeroDivisionError):
            _ = m1 / 0


class TestExplicitCurrencyConversion:
    def test_convert_via_rate_pair_and_currency_conversion(self) -> None:
        eur = Money(Decimal("1000"), "EUR")
        usd = eur.convert("USD", fx_rate=Decimal("1.10"), rate_pair="EUR/USD")
        assert usd == Money(Decimal("1100.00"), "USD")

        # Inverse rate_pair direction
        back_eur = usd.convert("EUR", fx_rate=Decimal("1.10"), rate_pair="EUR/USD", decimal_places=2)
        assert back_eur == Money(Decimal("1000.00"), "EUR")

        conv = CurrencyConversion(
            source_currency=CurrencyCode("EUR"),
            target_currency=CurrencyCode("USD"),
            rate=Decimal("1.10"),
            source_reference="ECB_REF",
        )
        assert convert_money(eur, "USD", conversion=conv) == Money(Decimal("1100.00"), "USD")
        assert convert_money(Money(Decimal("1100"), "USD"), "EUR", conversion=conv) == Money(Decimal("1000"), "EUR")

    def test_convert_via_core_fx_fixing_and_triangulated_fx_rate_set(self) -> None:
        ts = datetime(2026, 2, 1, 16, 0, tzinfo=timezone.utc)
        eur_usd = FXFixing(
            base="EUR",
            quote="USD",
            rate=Decimal("1.20"),
            source="SYNTHETIC_FIX",
            timestamp=ts,
            tenor="SPOT",
            methodology="WMR_4PM",
        )
        gbp_usd = FXFixing(
            base="GBP",
            quote="USD",
            rate=Decimal("1.50"),
            source="SYNTHETIC_FIX",
            timestamp=ts,
            tenor="SPOT",
            methodology="WMR_4PM",
        )
        rate_set = FXRateSet([eur_usd, gbp_usd], as_of=ts)

        # Direct FXFixing
        assert Money(Decimal("500"), "EUR").convert("USD", fx_fixing=eur_usd) == Money(Decimal("600"), "USD")
        # Triangulated EUR -> GBP (1.20 / 1.50 = 0.80)
        assert Money(Decimal("100"), "EUR").convert("GBP", fx_rate_set=rate_set) == Money(Decimal("80"), "GBP")
        # Fractional GBp -> USD via FXFixing (200 GBp = 2 GBP * 1.50 = 3 USD)
        assert Money(Decimal("200"), "GBp").convert("USD", fx_fixing=gbp_usd) == Money(Decimal("3.00"), "USD")

        # Missing FX mechanism rejected
        with pytest.raises(ValueError, match="exactly one explicit FX input"):
            Money(Decimal("100"), "USD").convert("EUR")


class TestRoundingCashVsAccountingPrecision:
    def test_cash_vs_accounting_and_contractual_rounding(self) -> None:
        exact = Money(Decimal("10.02678"), "USD")
        assert exact.precision_basis is MoneyPrecisionBasis.EXACT

        cash = exact.to_cash_precision(rounding_mode=RoundingMode.HALF_UP)
        acct = exact.to_accounting_precision(decimal_places=4, rounding_mode=RoundingMode.HALF_EVEN)
        contractual = exact.round_contractual(increment=Decimal("0.05"), rounding_mode=RoundingMode.HALF_UP)

        assert cash == Money(Decimal("10.03"), "USD")
        assert cash.precision_basis is MoneyPrecisionBasis.CASH
        assert acct == Money(Decimal("10.0268"), "USD")
        assert acct.precision_basis is MoneyPrecisionBasis.ACCOUNTING
        assert contractual == Money(Decimal("10.05"), "USD")
        assert contractual.precision_basis is MoneyPrecisionBasis.CONTRACTUAL

        # CHF 0.05 cash settlement rule via core.units.currencies.CurrencySettlementRule
        chf_rule = CurrencySettlementRule(currency="CHF", increment=Decimal("0.05"), method="cash")
        chf_cash = Money(Decimal("10.03"), "CHF").to_cash_precision(rule=chf_rule)
        assert chf_cash == Money(Decimal("10.05"), "CHF")
        assert chf_cash.precision_basis is MoneyPrecisionBasis.CASH


class TestMoneyBasket:
    def test_basket_keeps_separate_currencies_and_converts_explicitly(self) -> None:
        basket = CurrencyBasket.from_iterable(
            [
                Money(Decimal("1000"), "USD"),
                Money(Decimal("250"), "USD"),
                Money(Decimal("500"), "EUR"),
                Money(Decimal("200"), "GBp"),
            ]
        )
        assert isinstance(basket, MoneyBasket)
        assert basket.currencies == ("EUR", "GBp", "USD")
        assert basket.get("USD") == Money(Decimal("1250"), "USD")
        assert basket.get("EUR") == Money(Decimal("500"), "EUR")
        assert basket.get("GBp") == Money(Decimal("200"), "GBp")
        assert "EUR" in basket
        assert basket.is_single_currency is False

        # Normalise fractional GBp -> GBP while still keeping EUR, GBP, USD separate
        norm = basket.normalize_fractional()
        assert norm.currencies == ("EUR", "GBP", "USD")
        assert norm.get("GBP") == Money(Decimal("2.00"), "GBP")

        # Basket arithmetic
        combined = basket + Money(Decimal("-100"), "EUR")
        assert combined.get("EUR") == Money(Decimal("400"), "EUR")
        assert combined.get("USD") == Money(Decimal("1250"), "USD")

        # Single-currency collapse requires explicit FX for every foreign currency
        with pytest.raises(ValueError, match="No explicit FX conversion"):
            basket.to_single_currency("USD")

        ts = datetime(2026, 2, 1, 16, 0, tzinfo=timezone.utc)
        rate_set = FXRateSet(
            [
                FXFixing(
                    base="EUR",
                    quote="USD",
                    rate=Decimal("1.10"),
                    source="SYNTH",
                    timestamp=ts,
                    tenor="SPOT",
                    methodology="FIX",
                ),
                FXFixing(
                    base="GBP",
                    quote="USD",
                    rate=Decimal("1.25"),
                    source="SYNTH",
                    timestamp=ts,
                    tenor="SPOT",
                    methodology="FIX",
                ),
            ],
            as_of=ts,
        )
        # 1250 USD + (500 * 1.10 = 550 USD) + (200 GBp = 2 GBP * 1.25 = 2.50 USD) = 1802.50 USD
        total_usd = basket.to_single_currency("USD", fx_rate_set=rate_set, decimal_places=2)
        assert total_usd == Money(Decimal("1802.50"), "USD")
