"""Synthetic correlation payoff tests."""
from __future__ import annotations
from datetime import date
from decimal import Decimal
import pytest
from commodex.instruments.observables.returns import PricePoint, ReturnType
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
from commodex.instruments.payoffs.enums import EvaluationStatus
from commodex.instruments.payoffs.variance import EstimatorKind


def _pts(prices: list[str], start_day: int = 1) -> tuple[PricePoint, ...]:
    return tuple(
        PricePoint(reference_date=date(2026, 1, start_day + i), value=Decimal(p), currency="USD", unit="USD/bbl")
        for i, p in enumerate(prices)
    )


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
