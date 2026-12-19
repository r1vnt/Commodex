"""Tests for Section 14 volatility and correlation observables (`commodex.instruments.observables.volatility`)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
import importlib

import pytest

from commodex.instruments.observables.volatility import (
    ATMConvention,
    AnnualisationBasis,
    CorrelationMeasureType,
    DeltaType,
    OptionWing,
    ReturnBasis,
    VolatilityModelConvention,
    VolatilityObservationRegistry,
    VolatilityQuotationConvention,
    VolatilityQuoteCoordinate,
    VolatilityQuoteScale,
    VolatilityTermStructurePoint,
    VolatilityType,
    annualise_volatility,
    covariance_from_correlation_and_vols,
    create_atm_volatility,
    create_butterfly,
    create_correlation_observation,
    create_covariance_observation,
    create_delta_quoted_volatility,
    create_historical_volatility,
    create_implied_volatility,
    create_lognormal_volatility,
    create_normal_volatility,
    create_realised_volatility,
    create_risk_reversal,
    create_shifted_lognormal_volatility,
    create_strike_quoted_volatility,
    create_variance_observation,
    create_volatility_term_structure,
    deannualise_volatility,
    derive_butterfly_from_wings,
    derive_risk_reversal_from_wings,
    ensure_compatible_volatility_conventions,
    square_root_of_time_factor,
    term_structure_from_observations,
    validate_correlation_observation,
    validate_volatility_observation,
    validate_volatility_term_structure,
    variance_from_volatility,
    volatility_from_variance,
)

VOLATILITY_MODULES = (
    "__init__",
    "base",
    "types",
    "enums",
    "implied",
    "realised",
    "historical",
    "normal",
    "lognormal",
    "shifted_lognormal",
    "atm",
    "strike_quoted",
    "delta_quoted",
    "risk_reversal",
    "butterfly",
    "term_structure",
    "correlation",
    "covariance",
    "variance",
    "annualisation",
    "quotation_conventions",
    "validation",
)


def test_all_twenty_two_volatility_modules_importable() -> None:
    for mod in VOLATILITY_MODULES:
        target = (
            "commodex.instruments.observables.volatility"
            if mod == "__init__"
            else f"commodex.instruments.observables.volatility.{mod}"
        )
        assert importlib.import_module(target) is not None


def test_normal_lognormal_and_shifted_lognormal_dimensional_isolation() -> None:
    d = date(2027, 6, 1)
    exp = date(2027, 11, 15)

    # Normal (Bachelier) volatility in USD/bbl per sqrt(year)
    norm = create_normal_volatility(
        "VOL.CRUDE.NORM.2027Z",
        underlying_reference="FUTURE.CRUDE.2027Z",
        reference_date=d,
        value=Decimal("22.50"),
        currency="USD",
        price_unit="bbl",
        expiry=exp,
        underlying_maturity="2027-12",
    )
    assert norm.model_convention is VolatilityModelConvention.NORMAL
    assert norm.quote_scale is VolatilityQuoteScale.PRICE_UNIT_VOLATILITY
    assert norm.currency == "USD" and norm.price_unit == "bbl"
    assert validate_volatility_observation(norm, require_expiry=True).is_valid is True

    # Must refuse treating normal price-unit volatility as a relative dimensionless decimal
    with pytest.raises(ValueError, match="dimensionally distinct"):
        _ = norm.as_decimal_relative_volatility

    # Lognormal relative volatility (in percent -> decimal)
    logn = create_lognormal_volatility(
        "VOL.CRUDE.LOGN.2027Z",
        underlying_reference="FUTURE.CRUDE.2027Z",
        reference_date=d,
        value=Decimal("32.5"),
        quote_scale=VolatilityQuoteScale.PERCENT,
        expiry=exp,
        underlying_maturity="2027-12",
        currency="USD",
    )
    assert logn.as_decimal_relative_volatility == Decimal("0.325")
    assert validate_volatility_observation(logn, require_expiry=True).is_valid is True

    # Shifted lognormal requires explicit shift displacement
    sh1 = create_shifted_lognormal_volatility(
        "VOL.POWER.SHIFT.A",
        underlying_reference="FUTURE.POWER.2027Q4",
        reference_date=d,
        value=Decimal("0.45"),
        shift=Decimal("50"),
        expiry=exp,
        currency="EUR",
    )
    sh2 = create_shifted_lognormal_volatility(
        "VOL.POWER.SHIFT.B",
        underlying_reference="FUTURE.POWER.2027Q4",
        reference_date=d,
        value=Decimal("0.45"),
        shift=Decimal("75"),
        expiry=exp,
        currency="EUR",
    )
    assert sh1.shift == Decimal("50")
    assert VolatilityQuotationConvention(
        model_convention=VolatilityModelConvention.SHIFTED_LOGNORMAL,
        quote_scale=VolatilityQuoteScale.DECIMAL,
        shift=Decimal("50"),
    ).shift == Decimal("50")

    # Never silently mix normal vs lognormal or different shifts
    with pytest.raises(ValueError, match="pricing model"):
        ensure_compatible_volatility_conventions(norm, logn)
    with pytest.raises(ValueError, match="displacements"):
        ensure_compatible_volatility_conventions(sh1, sh2)


def test_implied_realised_historical_coordinates_skew_and_term_structure() -> None:
    d = date(2027, 6, 1)
    exp1 = date(2027, 9, 15)
    exp2 = date(2027, 12, 15)

    imp = create_implied_volatility(
        "VOL.IMP.1", underlying_reference="FUTURE.CRUDE.M1", reference_date=d, value=Decimal("0.30"), expiry=exp1
    )
    real = create_realised_volatility(
        "VOL.REAL.1",
        underlying_reference="FUTURE.CRUDE.M1",
        reference_date=d,
        value=Decimal("0.28"),
        window_start=date(2027, 5, 1),
        window_end=d,
        observation_count=22,
        return_basis=ReturnBasis.LOG_RETURN,
    )
    hist = create_historical_volatility(
        "VOL.HIST.1",
        underlying_reference="FUTURE.CRUDE.M1",
        reference_date=d,
        value=Decimal("0.29"),
        lookback_days=60,
    )
    assert imp.volatility_type is VolatilityType.IMPLIED
    assert real.volatility_type is VolatilityType.REALISED and real.metadata["observation_count"] == 22
    assert hist.volatility_type is VolatilityType.HISTORICAL and hist.metadata["lookback_days"] == 60

    atm1 = create_atm_volatility(
        "VOL.ATM.SEP",
        underlying_reference="FUTURE.CRUDE",
        reference_date=d,
        value=Decimal("0.30"),
        expiry=exp1,
        atm_convention=ATMConvention.ATMF,
    )
    atm2 = create_atm_volatility(
        "VOL.ATM.DEC",
        underlying_reference="FUTURE.CRUDE",
        reference_date=d,
        value=Decimal("0.27"),
        expiry=exp2,
        atm_convention=ATMConvention.ATMF,
    )
    strike_v = create_strike_quoted_volatility(
        "VOL.K85",
        underlying_reference="FUTURE.CRUDE",
        reference_date=d,
        value=Decimal("0.31"),
        strike=Decimal("85"),
        expiry=exp1,
        option_wing=OptionWing.CALL,
    )
    assert strike_v.quote_coordinate is VolatilityQuoteCoordinate.STRIKE and strike_v.coordinate_value == Decimal("85")

    c25 = create_delta_quoted_volatility(
        "VOL.25C",
        underlying_reference="FUTURE.CRUDE",
        reference_date=d,
        value=Decimal("0.29"),
        delta=Decimal("0.25"),
        expiry=exp1,
        option_wing=OptionWing.CALL,
        delta_type=DeltaType.FUTURES_DELTA,
    )
    p25 = create_delta_quoted_volatility(
        "VOL.25P",
        underlying_reference="FUTURE.CRUDE",
        reference_date=d,
        value=Decimal("0.35"),
        delta=Decimal("-0.25"),
        expiry=exp1,
        option_wing=OptionWing.PUT,
        delta_type=DeltaType.FUTURES_DELTA,
    )

    rr = derive_risk_reversal_from_wings(c25, p25, volatility_id="RR.25D.SEP")
    assert rr.value == Decimal("-0.06")
    assert rr.delta == Decimal("0.25")

    bf = derive_butterfly_from_wings(c25, p25, atm1, volatility_id="BF.25D.SEP")
    assert bf.value == Decimal("0.02")  # (0.29 + 0.35)/2 - 0.30 = 0.02

    obs_rr = create_risk_reversal(
        "RR.OBS", underlying_reference="FUTURE.CRUDE", reference_date=d, value=Decimal("-0.06"), delta=Decimal("0.25"), expiry=exp1
    )
    obs_bf = create_butterfly(
        "BF.OBS", underlying_reference="FUTURE.CRUDE", reference_date=d, value=Decimal("0.02"), delta=Decimal("0.25"), expiry=exp1
    )
    assert obs_rr.value == Decimal("-0.06") and obs_bf.value == Decimal("0.02")

    # Supplied term structure without fitting/interpolation
    ts = term_structure_from_observations((atm1, atm2), term_structure_id="TS.CRUDE.ATM")
    assert len(ts.points) == 2
    assert validate_volatility_term_structure(ts).is_valid is True

    dup_ts = create_volatility_term_structure(
        "TS.DUP",
        underlying_reference="FUTURE.CRUDE",
        reference_date=d,
        points=(
            VolatilityTermStructurePoint(expiry=exp1, value=Decimal("0.30")),
            VolatilityTermStructurePoint(expiry=exp1, value=Decimal("0.31")),
        ),
    )
    assert "DUPLICATE_TERM_STRUCTURE_EXPIRY" in validate_volatility_term_structure(dup_ts).error_codes


def test_variance_correlation_covariance_annualisation_and_registry() -> None:
    d = date(2027, 6, 1)

    vol_a = create_lognormal_volatility(
        "VOL.CRUDE", underlying_reference="CRUDE", reference_date=d, value=Decimal("0.30"), currency="USD"
    )
    vol_b = create_lognormal_volatility(
        "VOL.GAS", underlying_reference="GAS", reference_date=d, value=Decimal("0.40"), currency="USD"
    )

    var_a = variance_from_volatility(vol_a, variance_id="VAR.CRUDE")
    assert var_a.value == Decimal("0.0900")
    rec_vol_a = volatility_from_variance(var_a, volatility_id="VOL.CRUDE.REC")
    assert rec_vol_a.value == Decimal("0.30")

    direct_var = create_variance_observation("VAR.DIRECT", underlying_reference="CRUDE", reference_date=d, value=Decimal("0.09"))
    assert direct_var.value == Decimal("0.09")

    # Correlation bounded in [-1, 1] and distinct observables
    corr = create_correlation_observation(
        "CORR.CRUDE_GAS",
        observable_a="CRUDE",
        observable_b="GAS",
        reference_date=d,
        value=Decimal("0.50"),
        measure_type=CorrelationMeasureType.PEARSON,
        window_days=90,
    )
    assert validate_correlation_observation(corr).is_valid is True
    with pytest.raises(ValueError, match=r"\[-1, 1\]"):
        create_correlation_observation("CORR.BAD", observable_a="A", observable_b="B", reference_date=d, value=Decimal("1.2"))
    with pytest.raises(ValueError, match="distinct observables"):
        create_correlation_observation("CORR.SELF", observable_a="A", observable_b="A", reference_date=d, value=Decimal("1"))

    # Pairwise covariance rho * sigma_a * sigma_b = 0.5 * 0.3 * 0.4 = 0.06
    cov = covariance_from_correlation_and_vols(corr, vol_a, vol_b, covariance_id="COV.CRUDE_GAS")
    assert cov.value == Decimal("0.060000")
    direct_cov = create_covariance_observation("COV.DIRECT", observable_a="CRUDE", observable_b="GAS", reference_date=d, value=Decimal("0.06"))
    assert direct_cov.value == Decimal("0.06")

    # Core annualisation delegation (opt-in sqrt(N) scaling)
    ann = annualise_volatility(Decimal("0.02"), AnnualisationBasis.TRADING_252, scaling=square_root_of_time_factor)
    deann = deannualise_volatility(ann, AnnualisationBasis.TRADING_252)
    assert abs(deann - Decimal("0.02")) < Decimal("1e-25")

    # External registry socket
    reg = VolatilityObservationRegistry()
    reg.add_volatility(vol_a)
    reg.add_correlation(corr)
    assert len(reg.list_volatilities(underlying_reference="CRUDE", reference_date=d)) == 1
    assert reg.get_correlation("GAS", "CRUDE", reference_date=d) == corr
