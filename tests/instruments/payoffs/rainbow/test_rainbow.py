"""Synthetic rainbow payoff tests."""
from __future__ import annotations
from decimal import Decimal
import pytest
from commodex.instruments.payoffs.basket import BasketConstituent, EqualWeightedBasketPayoff
from commodex.instruments.payoffs.digital.threshold import ThresholdDirection
from commodex.instruments.payoffs.enums import BoundaryTreatment, EvaluationStatus
from commodex.instruments.payoffs.rainbow import (
    BestOfPayoff,
    ConditionalBasketRainbowPayoff,
    MaximumRainbowPayoff,
    MinimumRainbowPayoff,
    NthBestPayoff,
    OutperformancePayoff,
    RainbowAssetSpec,
    RainbowComparisonBasis,
    RainbowConditionStatistic,
    RainbowDigitalMode,
    RainbowMultiAssetDigitalPayoff,
    RankedRainbowPayoff,
    WorstOfPayoff,
    validate_rainbow_payoff,
)
from commodex.instruments.payoffs.spread.base import SpreadPayoffMode
from commodex.instruments.payoffs.spread.normalisation import LegNormalisationSpec


def test_rainbow_comparability_enforcement() -> None:
    # Missing initial_price under NORMALISED_PERFORMANCE must raise
    with pytest.raises(ValueError, match="initial_price"):
        BestOfPayoff(
            payoff_id="rb.bad.perf",
            currency="USD",
            comparison_basis=RainbowComparisonBasis.NORMALISED_PERFORMANCE,
            assets=(
                RainbowAssetSpec(asset_id="oil", price_key="OIL"),
                RainbowAssetSpec(asset_id="gas", price_key="GAS", initial_price=Decimal("3")),
            ),
        )

    # Comparing incompatible raw commodity units under COMMON_UNIT_PRICE must raise
    with pytest.raises(ValueError, match="identical effective units"):
        BestOfPayoff(
            payoff_id="rb.bad.unit",
            currency="USD",
            comparison_basis=RainbowComparisonBasis.COMMON_UNIT_PRICE,
            assets=(
                RainbowAssetSpec(asset_id="oil", price_key="OIL", unit="USD/bbl"),
                RainbowAssetSpec(asset_id="power", price_key="PWR", unit="EUR/MWh"),
            ),
        )

    # Normalising EUR/MWh to USD/MWh via explicit FX conversion makes COMMON_UNIT_PRICE valid
    ok_rb = MaximumRainbowPayoff(
        payoff_id="rb.ok.unit",
        currency="USD",
        comparison_basis=RainbowComparisonBasis.COMMON_UNIT_PRICE,
        comparison_unit="USD/MWh",
        assets=(
            RainbowAssetSpec(asset_id="us_pwr", price_key="US_PWR", unit="USD/MWh"),
            RainbowAssetSpec(
                asset_id="eu_pwr",
                price_key="EU_PWR",
                unit="USD/MWh",
                normalisation=LegNormalisationSpec(
                    source_currency="EUR",
                    target_currency="USD",
                    fx_reference="EURUSD",
                ),
            ),
        ),
    )
    assert validate_rainbow_payoff(ok_rb, raise_on_error=True).is_valid
    # US_PWR=65 USD/MWh, EU_PWR=60 EUR/MWh * 1.10 = 66 USD/MWh => max = 66
    res = ok_rb.evaluate({"US_PWR": Decimal("65"), "EU_PWR": Decimal("60"), "EURUSD": Decimal("1.10")})
    assert res.value == Decimal("66.00")


def test_best_worst_outperformance_ranked_nth_best_and_conditional_basket() -> None:
    assets = (
        RainbowAssetSpec(asset_id="oil", price_key="OIL", initial_price=Decimal("80")),
        RainbowAssetSpec(asset_id="gas", price_key="GAS", initial_price=Decimal("4")),
        RainbowAssetSpec(asset_id="cu", price_key="CU", initial_price=Decimal("10000")),
    )
    # Normalised performances: oil = 96/80 = 1.20, gas = 3.6/4 = 0.90, cu = 11000/10000 = 1.10
    ctx = {"OIL": Decimal("96"), "GAS": Decimal("3.6"), "CU": Decimal("11000")}

    best = BestOfPayoff(
        payoff_id="rb.best",
        currency="USD",
        assets=assets,
        strike=Decimal("1.05"),
        quantity=Decimal("1000"),
    )
    assert best.evaluate(ctx).value == Decimal("150.00")  # 1000 * (1.20 - 1.05)

    worst_put = WorstOfPayoff(
        payoff_id="rb.worst.put",
        currency="USD",
        assets=assets,
        mode=SpreadPayoffMode.PUT,
        strike=Decimal("1.00"),
        quantity=Decimal("1000"),
    )
    assert worst_put.evaluate(ctx).value == Decimal("100.00")  # 1000 * (1.00 - 0.90)

    min_lin = MinimumRainbowPayoff(payoff_id="rb.min", currency="USD", assets=assets)
    assert min_lin.evaluate(ctx).value == Decimal("0.9")

    # Outperformance: oil (1.20) - gas (0.90) = 0.30, strike = 0.10 => 0.20 * 100 = 20
    outp = OutperformancePayoff(
        payoff_id="rb.outp",
        currency="USD",
        assets=(assets[0], assets[1]),
        strike=Decimal("0.10"),
        quantity=Decimal("100"),
    )
    assert outp.evaluate(ctx).value == Decimal("20.00")

    # Ranked: sorted = [1.20 (oil), 1.10 (cu), 0.90 (gas)], weights = (0.5, 0.3, 0.2)
    # 0.5*1.20 + 0.3*1.10 + 0.2*0.90 = 0.60 + 0.33 + 0.18 = 1.11
    ranked = RankedRainbowPayoff(
        payoff_id="rb.ranked",
        currency="USD",
        assets=assets,
        rank_weights=(Decimal("0.5"), Decimal("0.3"), Decimal("0.2")),
        mode=SpreadPayoffMode.LINEAR,
    )
    assert ranked.evaluate(ctx).value == Decimal("1.11")

    # Nth-best (2nd best = cu = 1.10)
    second = NthBestPayoff(
        payoff_id="rb.2nd",
        currency="USD",
        assets=assets,
        rank=2,
        mode=SpreadPayoffMode.CALL,
        strike=Decimal("1.00"),
        quantity=Decimal("100"),
    )
    res_2nd = second.evaluate(ctx)
    assert res_2nd.value == Decimal("10.00")
    assert "selected_asset=cu" in res_2nd.diagnostics

    # Multi-asset digital (AT_LEAST_M = 2 >= 1.05): oil (1.20) and cu (1.10) trigger -> 500
    dig = RainbowMultiAssetDigitalPayoff(
        payoff_id="rb.dig",
        currency="USD",
        assets=assets,
        payout_amount=Decimal("500"),
        threshold=Decimal("1.05"),
        direction=ThresholdDirection.ABOVE,
        boundary=BoundaryTreatment.INCLUSIVE,
        digital_mode=RainbowDigitalMode.AT_LEAST_M,
        min_required=2,
    )
    assert dig.evaluate(ctx).value == Decimal("500")
    # 3-valued unconfirmed semantics: only oil=1.20 and gas=0.90 observed, cu missing -> 1 triggered + 1 unconfirmed => PARTIAL (never coerces to 0!)
    res_unconf = dig.evaluate({"OIL": Decimal("96"), "GAS": Decimal("3.6")})
    assert res_unconf.status is EvaluationStatus.PARTIAL
    assert res_unconf.value is None
    # Short-circuit when oil & cu already triggered even if gas missing -> COMPLETE 500
    res_short = dig.evaluate({"OIL": Decimal("96"), "CU": Decimal("11000")})
    assert res_short.status is EvaluationStatus.COMPLETE
    assert res_short.value == Decimal("500")

    # Conditional basket: pays basket call if worst-of >= 0.95, else fallback=0
    inner_basket = EqualWeightedBasketPayoff(
        payoff_id="rb.inner",
        currency="USD",
        constituents=(
            BasketConstituent(constituent_id="oil", price_key="OIL"),
            BasketConstituent(constituent_id="cu", price_key="CU"),
        ),
        mode=SpreadPayoffMode.LINEAR,
    )
    cond_b = ConditionalBasketRainbowPayoff(
        payoff_id="rb.cond.basket",
        currency="USD",
        assets=assets,
        basket_payoff=inner_basket,
        condition_statistic=RainbowConditionStatistic.WORST_OF,
        condition_threshold=Decimal("0.95"),
        fallback_amount=Decimal("25"),
    )
    # Worst-of is 0.90 < 0.95 => fallback 25
    assert cond_b.evaluate(ctx).value == Decimal("25")
    # Raise gas to 4.0 (1.00) => worst-of is 1.00 >= 0.95 => basket = (96 + 11000)/2 = 5548
    assert cond_b.evaluate({"OIL": Decimal("96"), "GAS": Decimal("4.0"), "CU": Decimal("11000")}).value == Decimal("5548")
