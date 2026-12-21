"""Unit tests for Section 15 — Commodity Ratio Payoffs (payoffs/ratio/)."""

from __future__ import annotations

import importlib
from decimal import Decimal

import pytest

from commodex.instruments.payoffs.enums import EvaluationStatus
from commodex.instruments.payoffs.ratio import (
    BaseRatioPayoff,
    ConversionRatioPayoff,
    DenominatorPolicy,
    NegativeDenominatorAction,
    PriceRatioPayoff,
    QuantityRatioPayoff,
    RatioCallPayoff,
    RatioLegSpec,
    RatioPutPayoff,
    RelativePerformancePayoff,
    ZeroDenominatorAction,
    evaluate_ratio_call,
    evaluate_ratio_put,
    evaluate_ratio_quotient,
    validate_ratio_payoff,
)
from commodex.instruments.payoffs.spread.base import SpreadPayoffMode
from commodex.instruments.payoffs.spread.normalisation import LegNormalisationSpec


@pytest.mark.parametrize(
    "module_name",
    [
        "commodex.instruments.payoffs.ratio",
        "commodex.instruments.payoffs.ratio.base",
        "commodex.instruments.payoffs.ratio.price_ratio",
        "commodex.instruments.payoffs.ratio.quantity_ratio",
        "commodex.instruments.payoffs.ratio.relative_performance",
        "commodex.instruments.payoffs.ratio.conversion_ratio",
        "commodex.instruments.payoffs.ratio.ratio_call",
        "commodex.instruments.payoffs.ratio.ratio_put",
        "commodex.instruments.payoffs.ratio.denominator_policy",
        "commodex.instruments.payoffs.ratio.validation",
    ],
)
def test_all_10_ratio_modules_importable(module_name: str) -> None:
    mod = importlib.import_module(module_name)
    assert mod is not None


def test_denominator_policies_zero_near_zero_negative_and_no_abs_transform() -> None:
    # Default policy rejects zero and negative denominators
    with pytest.raises(ZeroDivisionError):
        evaluate_ratio_quotient(Decimal("100"), Decimal("0"))
    with pytest.raises(ValueError, match="Negative ratio denominator"):
        evaluate_ratio_quotient(Decimal("100"), Decimal("-5"))

    # ALLOW_SIGNED computes exact signed ratio with NO automatic abs() transformation
    signed_pol = DenominatorPolicy(
        negative_action=NegativeDenominatorAction.ALLOW_SIGNED,
        near_zero_threshold=Decimal("0.5"),
    )
    de_neg = evaluate_ratio_quotient(Decimal("100"), Decimal("-5"), policy=signed_pol)
    assert de_neg.is_valid is True
    assert de_neg.ratio_value == Decimal("-20")  # Strictly -20, NEVER abs(-5) -> +20!
    assert "negative_denominator=allow_signed" in de_neg.diagnostics

    # Near-zero denominator triggers diagnostic warning
    de_nz = evaluate_ratio_quotient(Decimal("10"), Decimal("0.25"), policy=signed_pol)
    assert de_nz.is_valid is True
    assert de_nz.ratio_value == Decimal("40")
    assert de_nz.near_zero_warning is True

    # Zero-denominator INVALID, UNRESOLVED, and FALLBACK_VALUE policies
    de_inv = evaluate_ratio_quotient(
        Decimal("50"), Decimal("0"), policy=DenominatorPolicy(zero_action=ZeroDenominatorAction.INVALID)
    )
    assert de_inv.is_valid is False and de_inv.is_unresolved is False and de_inv.ratio_value is None

    de_unres = evaluate_ratio_quotient(
        Decimal("50"), Decimal("0"), policy=DenominatorPolicy(zero_action=ZeroDenominatorAction.UNRESOLVED)
    )
    assert de_unres.is_valid is False and de_unres.is_unresolved is True and de_unres.ratio_value is None

    de_fb = evaluate_ratio_quotient(
        Decimal("50"),
        Decimal("0"),
        policy=DenominatorPolicy(zero_action=ZeroDenominatorAction.FALLBACK_VALUE, zero_fallback_value=Decimal("999")),
    )
    assert de_fb.is_valid is True and de_fb.ratio_value == Decimal("999")

    # Optional positive-domain restrictions & conflict guard
    with pytest.raises(ValueError, match="Conflicting DenominatorPolicy"):
        DenominatorPolicy(
            require_positive_denominator=True,
            negative_action=NegativeDenominatorAction.ALLOW_SIGNED,
        )

    pos_num_pol = DenominatorPolicy(require_positive_numerator=True)
    with pytest.raises(ValueError, match="Positive numerator domain restriction"):
        evaluate_ratio_quotient(Decimal("-10"), Decimal("5"), policy=pos_num_pol)


def test_ratio_call_put_multiplier_and_currency_unit_rules() -> None:
    # Gold / Silver ratio call: R = (1 * 2400) / (1 * 30) = 80; K = 75; M = 1000 USD => 5000 USD
    gold = RatioLegSpec(leg_id="gold", observable_key="XAU", unit="USD/troy_oz", currency="USD")
    silver = RatioLegSpec(leg_id="silver", observable_key="XAG", unit="USD/troy_oz", currency="USD")

    call = RatioCallPayoff(
        payoff_id="ratio.xau_xag.call",
        currency="USD",
        numerator=gold,
        denominator=silver,
        strike=Decimal("75"),
        monetary_multiplier=Decimal("1000"),
    )
    assert call.ratio_unit == "1"
    assert validate_ratio_payoff(call, raise_on_error=True).is_valid
    res_call = call.evaluate({"XAU": Decimal("2400"), "XAG": Decimal("30")})
    assert res_call.status is EvaluationStatus.COMPLETE
    assert res_call.value == Decimal("5000")
    assert evaluate_ratio_call(Decimal("2400"), Decimal("30"), Decimal("75"), Decimal("1000")) == Decimal("5000")

    # Ratio put with coefficients a=2, b=1: R = (2*80)/(1*4) = 40; K = 45; M = 500 => 2500
    put = RatioPutPayoff(
        payoff_id="ratio.oil_gas.put",
        currency="USD",
        numerator=RatioLegSpec(leg_id="wti", observable_key="WTI", unit="USD/bbl", coefficient=Decimal("2"), currency="USD"),
        denominator=RatioLegSpec(leg_id="hh", observable_key="HH", unit="USD/MMBtu", coefficient=Decimal("1"), currency="USD"),
        strike=Decimal("45"),
        monetary_multiplier=None,
        monetary_multiplier_reference="CONTRACT_MULT",
    )
    assert put.ratio_unit == "(USD/bbl)/(USD/MMBtu)"
    res_put = put.evaluate({"WTI": Decimal("80"), "HH": Decimal("4"), "CONTRACT_MULT": Decimal("500")})
    assert res_put.status is EvaluationStatus.COMPLETE
    assert res_put.value == Decimal("2500")
    assert (
        evaluate_ratio_put(
            Decimal("80"),
            Decimal("4"),
            Decimal("45"),
            Decimal("500"),
            numerator_coeff=Decimal("2"),
        )
        == Decimal("2500")
    )

    # Incompatible leg currencies without FX normalisation MUST raise
    eur_leg = RatioLegSpec(leg_id="eu_gas", observable_key="TTF", unit="EUR/MWh", currency="EUR")
    with pytest.raises(ValueError, match="Incompatible ratio leg currencies"):
        PriceRatioPayoff(
            payoff_id="ratio.bad.ccy",
            currency="USD",
            numerator=gold,
            denominator=eur_leg,
        )

    # With explicit FX normalisation on denominator leg -> valid!
    eur_norm = RatioLegSpec(
        leg_id="eu_gas",
        observable_key="TTF",
        unit="EUR/MWh",
        currency="EUR",
        normalisation=LegNormalisationSpec(
            source_currency="EUR",
            target_currency="USD",
            fx_reference="EURUSD",
        ),
    )
    pr = PriceRatioPayoff(
        payoff_id="ratio.oil_ttf",
        currency="USD",
        numerator=RatioLegSpec(leg_id="brent", observable_key="BRENT", unit="USD/bbl", currency="USD"),
        denominator=eur_norm,
        mode=SpreadPayoffMode.LINEAR,
        monetary_multiplier=Decimal("100"),
    )
    # BRENT=88 USD/bbl, TTF=40 EUR/MWh * 1.10 = 44 USD/MWh => R = 2, Pi = 100 * 2 = 200
    res_pr = pr.evaluate({"BRENT": Decimal("88"), "TTF": Decimal("40"), "EURUSD": Decimal("1.10")})
    assert res_pr.status is EvaluationStatus.COMPLETE
    assert res_pr.value == Decimal("200")


def test_quantity_conversion_and_relative_performance_ratios() -> None:
    # Quantity ratio (defaults to positive denominator)
    qr = QuantityRatioPayoff(
        payoff_id="ratio.load_factor",
        currency="EUR",
        numerator=RatioLegSpec(leg_id="metered", observable_key="METERED_MWH", unit="MWh"),
        denominator=RatioLegSpec(leg_id="capacity", observable_key="MAX_MWH", unit="MWh"),
        mode=SpreadPayoffMode.CALL,
        strike=Decimal("0.80"),
        monetary_multiplier=Decimal("10000"),
    )
    assert qr.evaluate({"METERED_MWH": Decimal("850"), "MAX_MWH": Decimal("1000")}).value == Decimal("500.00")
    with pytest.raises(ValueError, match="Negative ratio denominator"):
        qr.evaluate({"METERED_MWH": Decimal("850"), "MAX_MWH": Decimal("-100")})

    # Conversion ratio: market implied heat rate Power (EUR/MWh) / Gas (EUR/MWh)
    hr = ConversionRatioPayoff(
        payoff_id="ratio.heat_rate",
        currency="EUR",
        conversion_name="implied_market_heat_rate",
        numerator=RatioLegSpec(leg_id="power", observable_key="PWR", unit="EUR/MWh", currency="EUR"),
        denominator=RatioLegSpec(leg_id="gas", observable_key="GAS", unit="EUR/MWh", currency="EUR"),
        mode=SpreadPayoffMode.CALL,
        strike=Decimal("2.0"),
        monetary_multiplier=Decimal("5000"),
        denominator_policy=DenominatorPolicy(
            zero_action=ZeroDenominatorAction.INVALID,
            negative_action=NegativeDenominatorAction.ALLOW_SIGNED,
        ),
    )
    # Power=90, Gas=36 => R = 2.5 => 5000 * (2.5 - 2.0) = 2500
    assert hr.evaluate({"PWR": Decimal("90"), "GAS": Decimal("36")}).value == Decimal("2500.0")
    # Zero gas -> INVALID (no silent 0 or inf)
    res_zero = hr.evaluate({"PWR": Decimal("90"), "GAS": Decimal("0")})
    assert res_zero.status is EvaluationStatus.INVALID
    assert res_zero.value is None
    # Negative gas with ALLOW_SIGNED -> R = 90 / -30 = -3 => call intrinsic max(-3 - 2, 0) = 0 (NOT abs(-30) -> +3!)
    res_neg = hr.evaluate({"PWR": Decimal("90"), "GAS": Decimal("-30")})
    assert res_neg.status is EvaluationStatus.COMPLETE
    assert res_neg.value == Decimal("0")
    assert "ratio_value=-3" in res_neg.diagnostics

    # Relative performance ratio: (96/80) / (3.6/4.0) = 1.2 / 0.9 = 4/3
    rp = RelativePerformancePayoff(
        payoff_id="ratio.rel_perf",
        currency="USD",
        numerator=RatioLegSpec(leg_id="oil", observable_key="OIL", unit="USD/bbl", currency="USD"),
        denominator=RatioLegSpec(leg_id="gas", observable_key="GAS", unit="USD/MMBtu", currency="USD"),
        numerator_initial_price=Decimal("80"),
        denominator_initial_price=Decimal("4"),
        mode=SpreadPayoffMode.CALL,
        strike=Decimal("1.0"),
        monetary_multiplier=Decimal("3000"),
    )
    res_rp = rp.evaluate({"OIL": Decimal("96"), "GAS": Decimal("3.6")})
    assert res_rp.status is EvaluationStatus.COMPLETE
    assert abs(res_rp.value - Decimal("1000")) < Decimal("1e-23")
    assert rp.ratio_unit == "1"

    # Partial observation returns PARTIAL status with value=None
    res_part = rp.evaluate({"OIL": Decimal("96")})
    assert res_part.status is EvaluationStatus.PARTIAL
    assert res_part.value is None
    assert "GAS" in res_part.unresolved_requirements
