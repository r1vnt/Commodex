"""Unit tests for Section 17 — Variance, Volatility, and Correlation Payoffs."""

from __future__ import annotations

import importlib
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.returns import PricePoint, ReturnType
from commodex.instruments.observables.volatility import (
    AnnualisationBasis,
    VolatilityModelConvention,
    VolatilityQuoteScale,
    create_implied_volatility,
)
from commodex.instruments.payoffs.correlation import (
    BasketCorrelationMember,
    BasketCorrelationPayoff,
    CorrelationMethodology,
    CorrelationQuotationBasis,
    CorrelationSwapPayoff,
    CovarianceSwapPayoff,
    PairwiseCorrelationPayoff,
    ZeroVariancePolicy,
    compute_realised_correlation,
    validate_correlation_payoff,
)
from commodex.instruments.payoffs.enums import EvaluationStatus, PayoffRight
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
from commodex.instruments.payoffs.volatility import (
    CappedVolatilitySwapPayoff,
    ImpliedVolatilityLinkedPayoff,
    VolatilityOptionPayoff,
    VolatilitySwapPayoff,
    compute_realised_volatility,
    validate_volatility_payoff,
)

UTC = timezone.utc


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


# ---------------------------------------------------------------------------
# 17.1 & 17.2 Variance payoffs
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# 17.3 Volatility payoffs
# ---------------------------------------------------------------------------


def test_volatility_swap_capped_option_and_implied_vol_linked() -> None:
    # RV = 0.04 => sigma = 0.20 (20.0 vol points)
    pts = _pts(["100", "102", "99.96"])  # r1 = +0.02, r2 = -0.02 => period var = 0.0004; A=100 => RV = 0.04 => vol = 0.20
    meth = VarianceMethodology(return_type=ReturnType.SIMPLE, annualisation_basis=Decimal("100"))

    vol_res = compute_realised_volatility("OIL", pts, meth, quote_basis=VarianceQuotationBasis.VOLATILITY_POINT)
    assert vol_res.is_complete and vol_res.quoted_volatility == Decimal("20.00")

    # Volatility swap in VOLATILITY_POINT scale: 1000 * (20 - 18) = 2000
    vswap = VolatilitySwapPayoff(
        payoff_id="vol.swap",
        series_key="OIL",
        currency="USD",
        methodology=meth,
        quote_basis=VarianceQuotationBasis.VOLATILITY_POINT,
        volatility_strike=Decimal("18"),
        notional=Decimal("1000"),
    )
    assert validate_volatility_payoff(vswap, raise_on_error=True).is_valid
    assert vswap.evaluate({"OIL": pts}).value == Decimal("2000.00")

    # Quotation-scale isolation: volatility swap MUST reject VARIANCE_UNIT
    with pytest.raises(ValueError, match="VOLATILITY_UNIT, VOLATILITY_POINT"):
        VolatilitySwapPayoff(
            payoff_id="vol.bad",
            series_key="OIL",
            currency="USD",
            quote_basis=VarianceQuotationBasis.VARIANCE_UNIT,
            volatility_strike=Decimal("0.20"),
        )

    # Capped vol swap caps 20 -> 19 => 1000 * (19 - 18) = 1000
    cvol = CappedVolatilitySwapPayoff(
        payoff_id="vol.cap",
        series_key="OIL",
        currency="USD",
        methodology=meth,
        quote_basis=VarianceQuotationBasis.VOLATILITY_POINT,
        volatility_strike=Decimal("18"),
        volatility_cap=Decimal("19"),
        notional=Decimal("1000"),
    )
    assert cvol.evaluate({"OIL": pts}).value == Decimal("1000")

    # Volatility call option: 500 * max(20 - 15, 0) = 2500
    vopt = VolatilityOptionPayoff(
        payoff_id="vol.call",
        series_key="OIL",
        currency="USD",
        right=PayoffRight.CALL,
        methodology=meth,
        quote_basis=VarianceQuotationBasis.VOLATILITY_POINT,
        volatility_strike=Decimal("15"),
        notional=Decimal("500"),
    )
    assert vopt.evaluate({"OIL": pts}).value == Decimal("2500.00")

    # Implied-volatility-linked payoff with typed Observables VolatilityObservation
    iv_obs = create_implied_volatility(
        "OVX",
        underlying_reference="WTI",
        reference_date=date(2026, 6, 1),
        value=Decimal("0.32"),
        quote_scale=VolatilityQuoteScale.DECIMAL,
        model_convention=VolatilityModelConvention.LOGNORMAL,
        observed_at=datetime(2026, 6, 1, 16, 0, tzinfo=UTC),
        expiry=date(2026, 9, 1),
    )
    iv_p = ImpliedVolatilityLinkedPayoff(
        payoff_id="vol.iv",
        implied_vol_key="OVX",
        currency="USD",
        volatility_strike=Decimal("25"),
        quote_basis=VarianceQuotationBasis.VOLATILITY_POINT,
        expected_model_convention=VolatilityModelConvention.LOGNORMAL,
        notional=Decimal("1000"),
    )
    # 0.32 decimal -> 32.0 vol points => 1000 * max(32 - 25, 0) = 7000
    assert iv_p.evaluate({"OVX": iv_obs}).value == Decimal("7000.00")


# ---------------------------------------------------------------------------
# 17.4 & 17.5 Correlation and covariance payoffs
# ---------------------------------------------------------------------------


def test_correlation_bounds_zero_variance_alignment_basket_and_covariance() -> None:
    # Perfectly correlated series (r1 == r2 == [+1, -1, +2]) => rho = +1
    s1 = _pts(["10", "11", "10", "12"])
    s2 = _pts(["20", "21", "20", "22"])
    # Anti-correlated series (r3 == [-1, +1, -2]) => rho(s1, s3) = -1
    s3 = _pts(["30", "29", "30", "28"])
    # Constant series (zero variance!)
    s_const = _pts(["50", "50", "50", "50"])

    meth = CorrelationMethodology(
        return_type=ReturnType.PRICE_DIFFERENCE,
        estimator_kind=EstimatorKind.SAMPLE_MEAN_ADJUSTED,
        annualisation_basis=Decimal("1"),
    )

    # Zero-variance correlation MUST NOT coerce to 0!
    with pytest.raises(ValueError, match="undefined when variance is zero"):
        compute_realised_correlation("A", s1, "C", s_const, meth)

    meth_inv = CorrelationMethodology(
        return_type=ReturnType.PRICE_DIFFERENCE,
        zero_variance_policy=ZeroVariancePolicy.INVALID,
    )
    cswap_inv = CorrelationSwapPayoff.pairwise(
        payoff_id="corr.inv",
        series_1_key="A",
        series_2_key="C",
        correlation_strike=Decimal("0.50"),
        currency="USD",
        methodology=meth_inv,
        notional=Decimal("10000"),
    )
    res_inv = cswap_inv.evaluate({"A": s1, "C": s_const})
    assert res_inv.status is EvaluationStatus.INVALID and res_inv.value is None

    # Strike out of [-1, 1] rejected
    with pytest.raises(ValueError, match="must lie within"):
        CorrelationSwapPayoff.pairwise(
            payoff_id="corr.bad",
            series_1_key="A",
            series_2_key="B",
            correlation_strike=Decimal("1.5"),
            currency="USD",
        )

    # Pairwise correlation swap in PERCENTAGE_POINTS: rho = +100, K = 60, N = 500 => 20,000
    cswap = CorrelationSwapPayoff.pairwise(
        payoff_id="corr.ab",
        series_1_key="A",
        series_2_key="B",
        correlation_strike=Decimal("60"),
        currency="USD",
        methodology=meth,
        quote_basis=CorrelationQuotationBasis.PERCENTAGE_POINTS,
        notional=Decimal("500"),
    )
    assert validate_correlation_payoff(cswap, raise_on_error=True).is_valid
    assert cswap.evaluate({"A": s1, "B": s2}).value == Decimal("20000")

    # Pairwise payoff directly
    pw = PairwiseCorrelationPayoff(
        payoff_id="corr.pw", series_1_key="A", series_2_key="C", currency="USD", methodology=meth, notional=Decimal("100")
    )
    assert pw.evaluate({"A": s1, "C": s3}).value == Decimal("-100")

    # 3-asset equal-weighted basket equicorrelation: pairs (A,B)=+1, (A,C)=-1, (B,C)=-1 => avg = -1/3
    bcorr = BasketCorrelationPayoff(
        payoff_id="corr.basket",
        currency="USD",
        methodology=meth,
        members=(
            BasketCorrelationMember(asset_id="A", series_key="A"),
            BasketCorrelationMember(asset_id="B", series_key="B"),
            BasketCorrelationMember(asset_id="C", series_key="C"),
        ),
        notional=Decimal("300"),
    )
    assert abs(bcorr.evaluate({"A": s1, "B": s2, "C": s3}).value - Decimal("-100")) < Decimal("1e-24")

    # Covariance swap: r1 = r2 = [+1, -1, +2], mean = 2/3, sample cov = ((1/3)^2 + (-5/3)^2 + (4/3)^2)/2 = (42/9)/2 = 7/3
    cov_swap = CovarianceSwapPayoff(
        payoff_id="cov.ab",
        series_1_key="A",
        series_2_key="B",
        covariance_strike=Decimal("2"),
        currency="USD",
        methodology=meth,
        notional=Decimal("300"),
    )
    # 300 * (7/3 - 2) = 300 * (1/3) = 100
    assert abs(cov_swap.evaluate({"A": s1, "B": s2}).value - Decimal("100")) < Decimal("1e-24")
