"""Tests for Section 12 interest-rate observables (`commodex.instruments.observables.rates`)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import importlib

import pytest

from commodex.core.conventions.collateral.enums import NegativeRatePolicy, RemunerationCompounding
from commodex.core.conventions.collateral.remuneration import CashCollateralRemunerationRule
from commodex.core.conventions.types import EffectivePeriod
from commodex.instruments.observables.rates import (
    CompoundingConvention,
    DiscountFactorObservation,
    ForwardRateObservation,
    RateCategory,
    RateDefinition,
    RateDefinitionRegistry,
    RatePublicationBasis,
    RateQuotingUnit,
    apply_collateral_remuneration_rule,
    compounded_accrual_factor,
    create_borrowing_rate,
    create_collateral_rate,
    create_deposit_rate,
    create_discount_factor,
    create_financing_rate,
    create_forward_rate,
    create_inflation_rate,
    create_lease_rate,
    create_overnight_rate,
    create_rate_basis_spread,
    create_reference_rate,
    create_repo_rate,
    create_term_rate,
    derive_rate_basis_spread,
    rate_year_fraction,
    simple_accrual_factor,
    to_basis_points,
    to_decimal_rate,
    to_percent_rate,
    validate_discount_factor,
    validate_forward_rate,
    validate_rate_observation,
)

RATE_MODULES = (
    "__init__",
    "base",
    "types",
    "overnight",
    "term",
    "reference_rate",
    "financing_rate",
    "lease_rate",
    "repo_rate",
    "borrowing_rate",
    "deposit_rate",
    "collateral_rate",
    "discount_factor",
    "forward_rate",
    "inflation_rate",
    "basis",
    "compounding",
    "validation",
)


def test_all_eighteen_rate_modules_importable() -> None:
    for mod in RATE_MODULES:
        target = (
            "commodex.instruments.observables.rates"
            if mod == "__init__"
            else f"commodex.instruments.observables.rates.{mod}"
        )
        assert importlib.import_module(target) is not None


def test_all_section_12_1_rate_observables_retain_required_conventions() -> None:
    d = date(2027, 6, 1)
    pub = datetime(2027, 6, 1, 12, 0, tzinfo=timezone.utc)

    on = create_overnight_rate(
        "RATE.ON.USD",
        reference_date=d,
        value=Decimal("4.80"),
        quoting_unit=RateQuotingUnit.PERCENT,
        currency="USD",
        day_count_convention="ACT/360",
        published_at=pub,
    )
    assert on.category is RateCategory.OVERNIGHT
    assert on.tenor == "ON"
    assert on.compounding is CompoundingConvention.DAILY_COMPOUNDED
    assert on.day_count_convention == "ACT/360"
    assert on.currency == "USD"
    assert on.publication_basis is RatePublicationBasis.CENTRAL_BANK
    assert on.as_decimal_rate == Decimal("0.048")

    term = create_term_rate(
        "RATE.TERM.USD.3M",
        reference_date=d,
        value=Decimal("0.0505"),
        currency="USD",
        tenor="3M",
        day_count_convention="ACT/360",
    )
    ref = create_reference_rate(
        "RATE.REF.EUR.6M",
        reference_date=d,
        value=Decimal("0.0320"),
        currency="EUR",
        tenor="6M",
        day_count_convention="ACT/360",
    )
    fin = create_financing_rate(
        "RATE.FIN.TRADE.USD.3M",
        reference_date=d,
        value=Decimal("0.0625"),
        currency="USD",
        tenor="3M",
        reference_rate_id="RATE.TERM.USD.3M",
        margin_bps=Decimal("120"),
    )
    lease = create_lease_rate(
        "RATE.LEASE.GOLD.3M",
        commodity="gold",
        reference_date=d,
        value=Decimal("0.0085"),
        currency="USD",
        tenor="3M",
    )
    repo = create_repo_rate(
        "RATE.REPO.COPPER.1M",
        reference_date=d,
        value=Decimal("0.0510"),
        currency="USD",
        tenor="1M",
        collateral_commodity="copper",
        haircut_reference="HC.METAL.01",
    )
    borrow = create_borrowing_rate(
        "RATE.BORROW.INV.USD.3M",
        reference_date=d,
        value=Decimal("0.0590"),
        currency="USD",
        tenor="3M",
        facility_reference="FAC-01",
    )
    dep = create_deposit_rate(
        "RATE.DEP.USD.1M",
        reference_date=d,
        value=Decimal("0.0470"),
        currency="USD",
        tenor="1M",
    )
    coll = create_collateral_rate(
        "RATE.COLL.USD.ON",
        reference_date=d,
        value=Decimal("0.0465"),
        currency="USD",
    )
    infl = create_inflation_rate(
        "RATE.INFL.US.1Y",
        reference_date=d,
        value=Decimal("0.024"),
        currency="USD",
        reference_index_id="IDX.CPI.US",
    )
    df = create_discount_factor(
        "DF.USD.2027_12_01",
        valuation_date=d,
        maturity_date=date(2027, 12, 1),
        value=Decimal("0.9756"),
        currency="USD",
        curve_reference="CURVE.USD.OIS",
    )
    fwd = create_forward_rate(
        "FWD.USD.3M_6M",
        valuation_date=d,
        accrual_start=date(2027, 9, 1),
        accrual_end=date(2027, 12, 1),
        value=Decimal("0.0495"),
        currency="USD",
        tenor="3M",
        curve_reference="CURVE.USD.TERM",
    )

    assert term.category is RateCategory.TERM
    assert ref.category is RateCategory.REFERENCE
    assert fin.metadata["margin_bps"] == "120"
    assert lease.category is RateCategory.LEASE and lease.commodity == "gold"
    assert repo.category is RateCategory.REPO and repo.commodity == "copper"
    assert borrow.category is RateCategory.BORROWING
    assert dep.category is RateCategory.DEPOSIT
    assert coll.category is RateCategory.COLLATERAL
    assert infl.category is RateCategory.INFLATION
    assert isinstance(df, DiscountFactorObservation) and df.publication_basis is RatePublicationBasis.EXTERNALLY_SUPPLIED
    assert isinstance(fwd, ForwardRateObservation) and fwd.as_decimal_rate == Decimal("0.0495")


def test_compounding_day_count_collateral_remuneration_and_basis_spread() -> None:
    d0 = date(2027, 6, 1)
    d1 = date(2027, 6, 2)
    d2 = date(2027, 6, 3)

    # Quoting unit helpers
    assert to_decimal_rate(Decimal("25"), RateQuotingUnit.BASIS_POINTS) == Decimal("0.0025")
    assert to_percent_rate(Decimal("0.045")) == Decimal("4.5")
    assert to_basis_points(Decimal("0.0035")) == Decimal("35")

    # Core day-count integration (ACT/360 over 90 days = 0.25)
    assert rate_year_fraction(date(2027, 1, 1), date(2027, 4, 1), "ACT/360") == Decimal("0.25")

    term = create_term_rate(
        "RATE.TERM.USD.3M",
        reference_date=date(2027, 1, 1),
        value=Decimal("0.04"),
        currency="USD",
        tenor="3M",
        day_count_convention="ACT/360",
    )
    assert simple_accrual_factor(term, start_date=date(2027, 1, 1), end_date=date(2027, 4, 1)) == Decimal("1.01")

    # Daily compounded overnight accrual
    on1 = create_overnight_rate("RATE.ON.USD", reference_date=d0, value=Decimal("0.036"), currency="USD")
    on2 = create_overnight_rate("RATE.ON.USD", reference_date=d1, value=Decimal("0.036"), currency="USD")
    daily_factor = compounded_accrual_factor(on1, start_date=d0, end_date=d2, daily_observations=(on1, on2))
    expected_daily = (Decimal("1") + Decimal("0.0001")) * (Decimal("1") + Decimal("0.0001"))
    assert daily_factor == expected_daily

    # Core CashCollateralRemunerationRule integration with zero floor
    neg_on = create_overnight_rate("RATE.ON.EUR", reference_date=d0, value=Decimal("-0.0020"), currency="EUR")
    rule = CashCollateralRemunerationRule(
        currency="EUR",
        reference_rate_id="RATE.ON.EUR",
        spread_bps=Decimal("-10"),
        day_count_convention="ACT/360",
        compounding=RemunerationCompounding.DAILY_COMPOUNDED,
        negative_rate_policy=NegativeRatePolicy.FLOOR_AT_ZERO,
    )
    remun_obs = apply_collateral_remuneration_rule(neg_on, rule)
    assert remun_obs.value == Decimal("0")
    assert remun_obs.category is RateCategory.COLLATERAL
    assert remun_obs.compounding is CompoundingConvention.DAILY_COMPOUNDED

    # Basis spread derivation and convention mismatch guard
    fin = create_financing_rate(
        "RATE.FIN.USD.3M",
        reference_date=date(2027, 1, 1),
        value=Decimal("0.0525"),
        currency="USD",
        tenor="3M",
        day_count_convention="ACT/360",
    )
    basis = derive_rate_basis_spread(fin, term, spread_id="BASIS.FIN_TERM")
    assert basis.spread_decimal == Decimal("0.0125")
    assert basis.spread_bps == Decimal("125")

    obs_basis = create_rate_basis_spread(
        "BASIS.QUOTED",
        reference_date=date(2027, 1, 1),
        value=Decimal("125"),
        currency="USD",
        long_rate_id="RATE.FIN.USD.3M",
        short_rate_id="RATE.TERM.USD.3M",
        tenor="3M",
    )
    assert obs_basis.spread_decimal == Decimal("0.0125")

    eur_term = create_term_rate(
        "RATE.TERM.EUR.3M",
        reference_date=date(2027, 1, 1),
        value=Decimal("0.03"),
        currency="EUR",
        tenor="3M",
        day_count_convention="ACT/360",
    )
    with pytest.raises(ValueError, match="Currency mismatch"):
        derive_rate_basis_spread(fin, eur_term, spread_id="BASIS.BAD")


def test_rate_registry_socket_and_validation() -> None:
    d = date(2027, 6, 1)
    reg = RateDefinitionRegistry()
    assert reg.list_definitions() == ()

    defn = RateDefinition(
        rate_id="RATE.TERM.USD.3M",
        category=RateCategory.TERM,
        currency="USD",
        tenor="3M",
        day_count_convention="ACT/360",
        compounding=CompoundingConvention.SIMPLE,
        effective_period=EffectivePeriod(start=date(2027, 1, 1), end=date(2027, 12, 31)),
    )
    reg.register(defn)
    assert reg.get("RATE.TERM.USD.3M", as_of_date=d) == defn
    assert reg.get("RATE.TERM.USD.3M", as_of_date=date(2026, 1, 1)) is None

    obs_ok = create_term_rate(
        "RATE.TERM.USD.3M",
        reference_date=d,
        value=Decimal("0.05"),
        currency="USD",
        tenor="3M",
        day_count_convention="ACT/360",
    )
    assert validate_rate_observation(obs_ok, definition=defn, require_registered_day_count=True).is_valid is True

    obs_bad = create_term_rate(
        "RATE.TERM.USD.3M",
        reference_date=d,
        value=Decimal("-0.01"),
        currency="USD",
        tenor="6M",
        day_count_convention="ACT/365F",
    )
    res_bad = validate_rate_observation(obs_bad, definition=defn, allow_negative_rates=False)
    assert res_bad.is_valid is False
    assert set(res_bad.error_codes) == {"NEGATIVE_RATE_NOT_ALLOWED", "TENOR_MISMATCH", "DAY_COUNT_MISMATCH"}

    # Discount factor validation
    df_bad = create_discount_factor(
        "DF.ZERO_TENOR",
        valuation_date=d,
        maturity_date=d,
        value=Decimal("0.99"),
        currency="USD",
    )
    df_res = validate_discount_factor(df_bad, require_registered_day_count=True)
    assert df_res.is_valid is False
    assert "ZERO_TENOR_DF_NOT_UNITY" in df_res.error_codes

    # Forward rate validation
    fwd_past = create_forward_rate(
        "FWD.PAST",
        valuation_date=d,
        accrual_start=date(2027, 5, 1),
        accrual_end=date(2027, 8, 1),
        value=Decimal("0.04"),
        currency="USD",
        tenor="3M",
    )
    fwd_res = validate_forward_rate(fwd_past, require_registered_day_count=True)
    assert fwd_res.is_valid is True
    assert "FORWARD_ACCRUAL_PRECEDES_VALUATION" in fwd_res.warning_codes
