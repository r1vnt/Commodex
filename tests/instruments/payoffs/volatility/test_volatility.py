"""Synthetic volatility payoff tests."""
from __future__ import annotations
from datetime import date, datetime, timezone
from decimal import Decimal
import pytest
from commodex.instruments.observables.returns import PricePoint, ReturnType
from commodex.instruments.observables.volatility import (
    VolatilityModelConvention,
    VolatilityQuoteScale,
    create_implied_volatility,
)
from commodex.instruments.payoffs.enums import PayoffRight
from commodex.instruments.payoffs.variance import VarianceMethodology, VarianceQuotationBasis
from commodex.instruments.payoffs.volatility import (
    CappedVolatilitySwapPayoff,
    ImpliedVolatilityLinkedPayoff,
    VolatilityOptionPayoff,
    VolatilitySwapPayoff,
    compute_realised_volatility,
    validate_volatility_payoff,
)


UTC = timezone.utc


def _pts(prices: list[str], start_day: int = 1) -> tuple[PricePoint, ...]:
    return tuple(
        PricePoint(reference_date=date(2026, 1, start_day + i), value=Decimal(p), currency="USD", unit="USD/bbl")
        for i, p in enumerate(prices)
    )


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
