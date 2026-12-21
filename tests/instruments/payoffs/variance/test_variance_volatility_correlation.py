"""Synthetic variance payoff tests."""
from __future__ import annotations
import importlib
from datetime import date
from decimal import Decimal
import pytest
from commodex.instruments.observables.returns import PricePoint, ReturnType
from commodex.instruments.payoffs.enums import EvaluationStatus
from commodex.instruments.payoffs.variance import (
    AnnualisedVariancePayoff,
    CappedVarianceSwapPayoff,
    ConditionalVarianceSwapPayoff,
    CorridorVarianceSwapPayoff,
    EstimatorKind,
    ForwardStartingVarianceSwapPayoff,
    OvernightReturnTreatment,
    VarianceMethodology,
    VarianceOfSpreadPayoff,
    VarianceQuotationBasis,
    VarianceSwapPayoff,
    compute_realised_variance,
    validate_variance_payoff,
)


@pytest.mark.parametrize(
    "module_name",
    [
        "commodex.instruments.payoffs.variance",
        "commodex.instruments.payoffs.variance.base",
        "commodex.instruments.payoffs.variance.realised_variance",
        "commodex.instruments.payoffs.variance.annualised_variance",
        "commodex.instruments.payoffs.variance.variance_swap",
        "commodex.instruments.payoffs.variance.capped_variance",
        "commodex.instruments.payoffs.variance.corridor_variance",
        "commodex.instruments.payoffs.variance.conditional_variance",
        "commodex.instruments.payoffs.variance.variance_of_spread",
        "commodex.instruments.payoffs.variance.forward_starting_variance",
        "commodex.instruments.payoffs.variance.validation",
        "commodex.instruments.payoffs.volatility",
        "commodex.instruments.payoffs.volatility.realised_volatility",
        "commodex.instruments.payoffs.volatility.volatility_swap",
        "commodex.instruments.payoffs.volatility.capped_volatility",
        "commodex.instruments.payoffs.volatility.volatility_option",
        "commodex.instruments.payoffs.volatility.implied_volatility_linked",
        "commodex.instruments.payoffs.volatility.validation",
        "commodex.instruments.payoffs.correlation",
        "commodex.instruments.payoffs.correlation.realised_correlation",
        "commodex.instruments.payoffs.correlation.pairwise",
        "commodex.instruments.payoffs.correlation.basket_correlation",
        "commodex.instruments.payoffs.correlation.correlation_swap",
        "commodex.instruments.payoffs.correlation.covariance",
        "commodex.instruments.payoffs.correlation.covariance_swap",
        "commodex.instruments.payoffs.correlation.validation",
    ],
)
def test_all_26_section17_modules_importable(module_name: str) -> None:
    assert importlib.import_module(module_name) is not None


def _pts(prices: list[str], start_day: int = 1) -> tuple[PricePoint, ...]:
    return tuple(
        PricePoint(reference_date=date(2026, 1, start_day + i), value=Decimal(p), currency="USD", unit="USD/bbl")
        for i, p in enumerate(prices)
    )


def test_realised_variance_estimators_scales_exclusions_and_overnight() -> None:
    # Simple returns: 100 -> 110 (+0.10), 110 -> 99 (-0.10) => r^2 = 0.01 each => mean r^2 = 0.01
    # With A = 100, annualised RV = 1.00 (10,000 variance points)
    pts = _pts(["100", "110", "99"])
    meth_zero = VarianceMethodology(
        return_type=ReturnType.SIMPLE,
        annualisation_basis=Decimal("100"),
        estimator_kind=EstimatorKind.ZERO_MEAN,
    )
    rv_zero = compute_realised_variance("WTI", pts, meth_zero)
    assert rv_zero.is_complete
    assert rv_zero.period_variance == Decimal("0.01")
    assert rv_zero.annualised_variance == Decimal("1.00")

    # Sample mean-adjusted (n-1 = 1) vs population mean-adjusted (n = 2): mean r = 0, so ss = 0.02
    rv_samp = compute_realised_variance(
        "WTI",
        pts,
        VarianceMethodology(
            return_type=ReturnType.SIMPLE,
            annualisation_basis=Decimal("100"),
            estimator_kind=EstimatorKind.SAMPLE_MEAN_ADJUSTED,
        ),
    )
    assert rv_samp.period_variance == Decimal("0.02")

    rv_pop = compute_realised_variance(
        "WTI",
        pts,
        VarianceMethodology(
            return_type=ReturnType.SIMPLE,
            annualisation_basis=Decimal("100"),
            estimator_kind=EstimatorKind.POPULATION_MEAN_ADJUSTED,
        ),
    )
    assert rv_pop.period_variance == Decimal("0.01")

    # Overnight exclusion: exclude first return (index 0) -> only second return (-0.10) remains
    rv_no_ov = compute_realised_variance(
        "WTI",
        pts,
        VarianceMethodology(
            return_type=ReturnType.SIMPLE,
            annualisation_basis=Decimal("100"),
            overnight_treatment=OvernightReturnTreatment.EXCLUDE,
        ),
        overnight_flags=[True, False],
    )
    assert rv_no_ov.sample_count == 1 and rv_no_ov.excluded_count == 1

    # Explicit date exclusion
    rv_excl = compute_realised_variance(
        "WTI",
        pts,
        VarianceMethodology(
            return_type=ReturnType.SIMPLE,
            annualisation_basis=Decimal("100"),
            excluded_dates=frozenset({date(2026, 1, 2)}),
        ),
    )
    assert rv_excl.sample_count == 1 and rv_excl.excluded_count == 1

    # Variance swap in VARIANCE_POINT scale via from_vega_notional: K_vol = 80 pts => K_var = 6400 pts
    # RV = 10,000 variance points; N_var = 1600 / (2*80) = 10 => Pi = 10 * (10000 - 6400) = 36,000
    vswap = VarianceSwapPayoff.from_vega_notional(
        payoff_id="var.wti",
        series_key="WTI",
        currency="USD",
        vega_notional=Decimal("1600"),
        volatility_strike_points=Decimal("80"),
        methodology=meth_zero,
    )
    assert validate_variance_payoff(vswap, raise_on_error=True).is_valid
    assert vswap.evaluate({"WTI": pts}).value == Decimal("36000.00")

    # Quotation-scale isolation: variance swap MUST reject VOLATILITY_POINT
    with pytest.raises(ValueError, match="VARIANCE_UNIT, VARIANCE_POINT"):
        VarianceSwapPayoff(
            payoff_id="var.bad",
            series_key="WTI",
            currency="USD",
            quote_basis=VarianceQuotationBasis.VOLATILITY_POINT,
            variance_strike=Decimal("20"),
        )

    # Capped variance swap caps 1.00 -> 0.64: 1000 * (0.64 - 0.50) = 140
    cap_vs = CappedVarianceSwapPayoff(
        payoff_id="var.cap",
        series_key="WTI",
        currency="USD",
        methodology=meth_zero,
        variance_strike=Decimal("0.50"),
        variance_cap=Decimal("0.64"),
        notional=Decimal("1000"),
    )
    assert cap_vs.evaluate({"WTI": pts}).value == Decimal("140.00")

    # Pure annualised variance payoff
    ann_p = AnnualisedVariancePayoff(
        payoff_id="var.ann", series_key="WTI", currency="USD", methodology=meth_zero, notional=Decimal("500")
    )
    assert ann_p.evaluate({"WTI": pts}).value == Decimal("500.00")


def test_corridor_conditional_spread_and_forward_starting_variance() -> None:
    # Prices: 100 -> 110 (+0.10, start=100 in [95, 105]), 110 -> 99 (-0.10, start=110 OUT of [95, 105])
    pts = _pts(["100", "110", "99"])
    meth = VarianceMethodology(return_type=ReturnType.SIMPLE, annualisation_basis=Decimal("100"))

    # Corridor variance divides by total observations (2): 100 * (0.01 / 2) = 0.50
    corr = CorridorVarianceSwapPayoff(
        payoff_id="var.corr",
        series_key="WTI",
        currency="USD",
        methodology=meth,
        lower_bound=Decimal("95"),
        upper_bound=Decimal("105"),
        variance_strike=Decimal("0.30"),
        notional=Decimal("1000"),
    )
    assert corr.evaluate({"WTI": pts}).value == Decimal("200.00")

    # Conditional variance divides by eligible observations (1): 100 * (0.01 / 1) = 1.00
    cond = ConditionalVarianceSwapPayoff(
        payoff_id="var.cond",
        series_key="WTI",
        currency="USD",
        methodology=meth,
        lower_bound=Decimal("95"),
        upper_bound=Decimal("105"),
        variance_strike=Decimal("0.30"),
        notional=Decimal("1000"),
    )
    assert cond.evaluate({"WTI": pts}).value == Decimal("700.00")

    # Variance of spread handles negative/zero-crossing spread via PRICE_DIFFERENCE and aligns by date!
    p1 = (
        PricePoint(reference_date=date(2026, 1, 1), value=Decimal("10")),
        PricePoint(reference_date=date(2026, 1, 2), value=Decimal("11")),  # unmatched in p2
        PricePoint(reference_date=date(2026, 1, 3), value=Decimal("12")),
        PricePoint(reference_date=date(2026, 1, 4), value=Decimal("10")),
    )
    p2 = (
        PricePoint(reference_date=date(2026, 1, 1), value=Decimal("10")),  # spread = 0
        PricePoint(reference_date=date(2026, 1, 3), value=Decimal("10")),  # spread = +2, diff = +2
        PricePoint(reference_date=date(2026, 1, 4), value=Decimal("12")),  # spread = -2, diff = -4
    )
    # diffs = [+2, -4] => sq = [4, 16] => mean = 10 => with A=1 => RV = 10
    vspr = VarianceOfSpreadPayoff(
        payoff_id="var.spread",
        leg_1_key="L1",
        leg_2_key="L2",
        currency="USD",
        variance_strike=Decimal("6"),
        notional=Decimal("100"),
        methodology=VarianceMethodology(return_type=ReturnType.PRICE_DIFFERENCE, annualisation_basis=Decimal("1")),
    )
    assert vspr.evaluate({"L1": p1, "L2": p2}).value == Decimal("400")

    # Forward-starting variance excludes pre-window dates
    fsv = ForwardStartingVarianceSwapPayoff(
        payoff_id="var.fwd",
        series_key="WTI",
        currency="USD",
        window_start_date=date(2026, 1, 2),
        methodology=meth,
        variance_strike=Decimal("0.50"),
        notional=Decimal("1000"),
    )
    # Only Jan 2 (110) -> Jan 3 (99) inside window => r = -0.10 => RV = 100 * 0.01 = 1.00 => 500
    assert fsv.evaluate({"WTI": pts}).value == Decimal("500.00")
    # Pre-window only -> UNRESOLVED
    assert fsv.evaluate({"WTI": (pts[0],)}).status is EvaluationStatus.UNRESOLVED
