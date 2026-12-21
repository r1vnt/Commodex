"""Comprehensive unit tests for Section 7 — Linear Commodity Payoffs."""

from __future__ import annotations

import importlib
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.core.conventions.enums import RoundingMode
from commodex.instruments.payoffs.base import LinearPayoff
from commodex.instruments.payoffs.context import (
    PayoffParameters,
    create_realised_context,
)
from commodex.instruments.payoffs.enums import EvaluationStatus
from commodex.instruments.payoffs.linear import (
    AccretingLinearPayoff,
    AmortisingLinearPayoff,
    BasisSwapPayoff,
    CapFloorBounds,
    CrossCurrencyLinearPayoff,
    CrossCurrencyStage,
    DeliveryInterval,
    FixedFloatingSwapPayoff,
    FixedPayoff,
    FloatingFloatingSwapPayoff,
    FloatingLegBasis,
    FloatingPayoff,
    ForwardPayoff,
    FuturesPayoff,
    IndexComponentSpec,
    IndexedLinearPayoff,
    LinearDirection,
    LinearPeriodSpec,
    MultiPeriodLinearPayoff,
    PeriodicLinearPayoff,
    PriceDifferentialPayoff,
    QuantityTier,
    QuantityWeightedLinearPayoff,
    QuantityWeightedSlice,
    QuantoLinearPayoff,
    QuotationScale,
    RateBasedLinearPayoff,
    RoundingConfig,
    VariationSettlementPayoff,
    evaluate_fixed_payoff,
    evaluate_forward_payoff,
    evaluate_variation_series,
    evaluate_variation_settlement,
    validate_linear_payoff,
)

ALL_20_SUBMODULES = (
    "base",
    "fixed",
    "floating",
    "forward",
    "futures",
    "variation",
    "fixed_floating",
    "floating_floating",
    "basis",
    "differential",
    "indexed",
    "rate_based",
    "quantity_weighted",
    "periodic",
    "multi_period",
    "amortising",
    "accreting",
    "quanto",
    "cross_currency",
    "validation",
)


def test_all_21_linear_modules_importable() -> None:
    root = importlib.import_module("commodex.instruments.payoffs.linear")
    assert root is not None
    for name in ALL_20_SUBMODULES:
        mod = importlib.import_module(f"commodex.instruments.payoffs.linear.{name}")
        assert mod is not None


# ---------------------------------------------------------------------------
# 7.2 Fixed & 7.3 Linear price-difference / Forward & Floating
# ---------------------------------------------------------------------------


def test_fixed_payoff_and_direction_signed_gross_and_rounding() -> None:
    res = evaluate_fixed_payoff(
        Decimal("1250.456"),
        currency="USD",
        direction=LinearDirection.PAY,
        rounding=RoundingConfig(decimals=2, rounding_mode=RoundingMode.HALF_UP),
    )
    assert res.status is EvaluationStatus.COMPLETE
    assert res.value == Decimal("-1250.46")
    assert res.currency == "USD"
    assert "gross_value=1250.46" in res.diagnostics

    p = FixedPayoff(payoff_id="fee-1", amount_reference="fee", currency="EUR")
    assert isinstance(p, LinearPayoff)
    assert p.evaluate({}).status is EvaluationStatus.UNRESOLVED
    assert p.evaluate({"fee": Decimal("500")}).value == Decimal("500")


def test_forward_payoff_negative_prices_scaling_tiers_caps_and_multiplier_validation() -> None:
    # Negative commodity reference price (e.g. negative power or WTI settlement)
    res_neg = evaluate_forward_payoff(
        reference_price=Decimal("-37.63"),
        strike_price=Decimal("20.00"),
        quantity=Decimal("1000"),
        currency="USD",
    )
    assert res_neg.value == Decimal("-57630.00")

    # Quotation scaling (US cents/bushel -> USD/bushel via factor=0.01) + variable quantity + quantity tiers + cap
    fwd = ForwardPayoff(
        payoff_id="corn-fwd",
        reference_price_key="corn_usc",
        strike_price=Decimal("500"),  # 500 USc = 5.00 USD
        quantity_reference="delivered_bu",
        currency="USD",
        quotation_scale=QuotationScale(factor=Decimal("0.01")),
        quantity_tiers=(
            QuantityTier(min_quantity=Decimal("10000"), price_adjustment=Decimal("-0.10")),
        ),
        cap_floor=CapFloorBounds(cap=Decimal("6.50"), floor=Decimal("4.00"), apply_to="price"),
        rounding=RoundingConfig(decimals=2, rounding_mode=RoundingMode.HALF_EVEN),
    )
    # 700 USc -> 7.00 USD capped at 6.50 USD; strike 5.00 - 0.10 tier discount = 4.90 USD
    # (6.50 - 4.90) * 12000 = 19200.00 USD
    r = fwd.evaluate({"corn_usc": Decimal("700"), "delivered_bu": Decimal("12000")})
    assert r.value == Decimal("19200.00")

    # Contract multiplier validation rejects <= 0
    with pytest.raises(ValueError):
        ForwardPayoff(
            payoff_id="bad-mult",
            reference_price_key="S",
            strike_price=Decimal("50"),
            quantity=Decimal("10"),
            contract_multiplier=Decimal("0"),
            currency="USD",
        )

    # FloatingPayoff
    fl = FloatingPayoff(
        payoff_id="fl-1",
        reference_price_key="S",
        quantity=Decimal("100"),
        participation_factor=Decimal("0.8"),
        spread=Decimal("2"),
        currency="USD",
    )
    assert fl.evaluate({"S": Decimal("50")}).value == Decimal("4200")


# ---------------------------------------------------------------------------
# 7.4 Futures & Variation Settlement (no double discharge!)
# ---------------------------------------------------------------------------


def test_futures_and_variation_settlement_no_double_discharge() -> None:
    # Single step VM_t = n * Q * (F_t - F_{t-1})
    vm = evaluate_variation_settlement(
        f_t=Decimal("82.50"),
        f_prev=Decimal("80.00"),
        contract_count=Decimal("5"),
        contract_multiplier=Decimal("1000"),
        currency="USD",
    )
    assert vm.value == Decimal("12500.00")

    # Series telescopes cleanly: entry=75 -> [78, 76, 81] => sum VM == 5*1000*(81-75) = 30000
    series = evaluate_variation_series(
        entry_price=Decimal("75"),
        settlement_prices=[Decimal("78"), Decimal("76"), Decimal("81")],
        contract_count=Decimal("5"),
        contract_multiplier=Decimal("1000"),
        currency="USD",
    )
    assert series.value == Decimal("30000")
    assert [c.value for c in series.component_results] == [Decimal("15000"), Decimal("-10000"), Decimal("25000")]

    # FuturesPayoff with prior_variation_settled=True MUST use prior_settlement, NEVER entry_price!
    fut = FuturesPayoff(
        payoff_id="cl-dec",
        settlement_price_key="F_final",
        prior_settlement_key="F_prev",
        entry_price=Decimal("70"),  # must be ignored because prior variation already settled!
        contract_count=Decimal("2"),
        contract_multiplier=Decimal("1000"),
        prior_variation_settled=True,
        currency="USD",
    )
    # Final settlement is 2 * 1000 * (81 - 79) = 4000, NOT 2 * 1000 * (81 - 70) = 22000
    res = fut.evaluate({"F_final": Decimal("81"), "F_prev": Decimal("79")})
    assert res.value == Decimal("4000")

    # If F_prev is missing, MUST return UNRESOLVED — never fall back to entry_price!
    res_missing = fut.evaluate({"F_final": Decimal("81")})
    assert res_missing.status is EvaluationStatus.UNRESOLVED
    assert "F_prev" in res_missing.unresolved_requirements

    # Constructing cleared futures with prior_variation_settled=True without prior reference raises ValueError
    with pytest.raises(ValueError):
        FuturesPayoff(
            payoff_id="bad-fut",
            settlement_price_key="F_final",
            entry_price=Decimal("70"),
            contract_count=Decimal("1"),
            contract_multiplier=Decimal("1000"),
            prior_variation_settled=True,
            currency="USD",
        )

    # VariationSettlementPayoff class direct check
    vs = VariationSettlementPayoff(
        payoff_id="vm-1",
        current_settlement_key="F_t",
        previous_settlement_key="F_prev",
        contract_count=Decimal("3"),
        contract_multiplier=Decimal("1000"),
        direction=LinearDirection.SHORT,
        currency="USD",
    )
    assert vs.evaluate({"F_t": Decimal("80"), "F_prev": Decimal("78")}).value == Decimal("-6000")


# ---------------------------------------------------------------------------
# 7.5 Fixed-Floating & 7.6 Floating-Floating Swaps
# ---------------------------------------------------------------------------


def test_fixed_floating_swap_preserves_periods_and_partial_status() -> None:
    swap = FixedFloatingSwapPayoff(
        payoff_id="brent-swap-q1",
        currency="USD",
        periods=(
            LinearPeriodSpec(period_id="2026-01", quantity=Decimal("1000"), fixed_price=Decimal("80"), reference_key="jan_avg"),
            LinearPeriodSpec(period_id="2026-02", quantity=Decimal("1500"), fixed_price=Decimal("81"), reference_key="feb_avg"),
            LinearPeriodSpec(period_id="2026-03", quantity=Decimal("1000"), fixed_price=Decimal("82"), reference_key="mar_avg"),
        ),
    )

    # Partial evaluation: Jan & Feb settled, Mar still pending
    now = datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc)
    ctx_partial = create_realised_context(
        effective_at=now,
        knowledge_time=now,
        realised_observations={"jan_avg": Decimal("85"), "feb_avg": Decimal("79")},
    )
    part = swap.evaluate(ctx_partial)
    assert part.status is EvaluationStatus.PARTIAL
    assert part.value is None
    assert len(part.component_results) == 3
    assert part.component_results[0].value == Decimal("5000")
    assert part.component_results[1].value == Decimal("-3000")
    assert part.component_results[2].status is EvaluationStatus.UNRESOLVED

    # Full evaluation
    full = swap.evaluate({"jan_avg": Decimal("85"), "feb_avg": Decimal("79"), "mar_avg": Decimal("84")})
    assert full.status is EvaluationStatus.COMPLETE
    assert full.value == Decimal("4000")
    assert [c.value for c in full.component_results] == [Decimal("5000"), Decimal("-3000"), Decimal("2000")]


def test_floating_floating_swap_independent_currencies_and_scales() -> None:
    # Leg A: TTF gas in EUR/MWh converted to USD via EURUSD; Leg B: Henry Hub in USD/MMBtu scaled to MWh (factor=3.412)
    swap = FloatingFloatingSwapPayoff(
        payoff_id="ttf-hh-swap",
        currency="USD",
        leg_a_basis=FloatingLegBasis(
            currency="EUR",
            direction=LinearDirection.RECEIVE,
            fx_reference="EURUSD",
        ),
        leg_b_basis=FloatingLegBasis(
            currency="USD",
            direction=LinearDirection.PAY,
            quotation_scale=QuotationScale(factor=Decimal("3.412")),
        ),
        periods=(
            LinearPeriodSpec(
                period_id="M1",
                quantity=Decimal("1000"),
                reference_key="ttf_m1",
                secondary_reference_key="hh_m1",
                fixed_price=Decimal("5"),  # agreed spread K_i
            ),
        ),
    )
    # A_norm = 30 * 1.10 = 33.0 USD/MWh; B_norm = 3 * 3.412 = 10.236 USD/MWh; spread = 33.0 - 10.236 - 5 = 17.764
    res = swap.evaluate({"ttf_m1": Decimal("30"), "hh_m1": Decimal("3"), "EURUSD": Decimal("1.10")})
    assert res.status is EvaluationStatus.COMPLETE
    assert res.value == Decimal("17764.000")
    assert len(res.component_results) == 1


# ---------------------------------------------------------------------------
# 7.7 Rate-Based Linear Payoff (Constant & Shaped)
# ---------------------------------------------------------------------------


def test_rate_based_constant_and_shaped_power_payoffs() -> None:
    # Constant rate: (S - K) * R * H = (65 - 50) * 10 MW * 24 hours = 15 * 240 MWh = 3600 EUR
    const_power = RateBasedLinearPayoff.constant_rate(
        payoff_id="baseload-day",
        price_reference="da_power",
        fixed_price=Decimal("50"),
        rate=Decimal("10"),
        duration=Decimal("24"),
        currency="EUR",
    )
    r_const = const_power.evaluate({"da_power": Decimal("65")})
    assert r_const.status is EvaluationStatus.COMPLETE
    assert r_const.value == Decimal("3600")
    assert r_const.quantity == Decimal("240")

    # Shaped contract: peak (20 MW * 12h = 240 MWh @ 80 vs 60 = +4800) + off-peak (5000 kW * 12h = 60 MWh @ 30 vs 40 = -600)
    shaped = RateBasedLinearPayoff(
        payoff_id="shaped-power",
        currency="EUR",
        energy_unit="MWh",
        intervals=(
            DeliveryInterval(
                interval_id="peak",
                rate=Decimal("20"),
                rate_unit="MW",
                duration=Decimal("12"),
                duration_unit="hours",
                price_reference="p_peak",
                fixed_price=Decimal("60"),
            ),
            DeliveryInterval(
                interval_id="offpeak",
                rate=Decimal("5000"),
                rate_unit="kW",
                duration=Decimal("12"),
                duration_unit="hours",
                price_reference="p_offpeak",
                fixed_price=Decimal("40"),
            ),
        ),
    )
    r_shaped = shaped.evaluate({"p_peak": Decimal("80"), "p_offpeak": Decimal("30")})
    assert r_shaped.status is EvaluationStatus.COMPLETE
    assert r_shaped.value == Decimal("4200")
    assert r_shaped.quantity == Decimal("300")
    assert [c.value for c in r_shaped.component_results] == [Decimal("4800"), Decimal("-600")]


# ---------------------------------------------------------------------------
# Basis, Differential, Indexed, Quantity-Weighted, Schedules, FX/Quanto, Validation
# ---------------------------------------------------------------------------


def test_basis_differential_indexed_and_quantity_weighted_payoffs() -> None:
    basis = BasisSwapPayoff(
        payoff_id="waha-hh",
        local_reference_key="waha",
        benchmark_reference_key="hh",
        agreed_basis=Decimal("-0.50"),
        quantity=Decimal("10000"),
        currency="USD",
    )
    # local=-1.00, bench=2.50 -> diff = -3.50 - (-0.50) = -3.00 * 10000 = -30000
    assert basis.evaluate({"waha": Decimal("-1.00"), "hh": Decimal("2.50")}).value == Decimal("-30000.00")

    diff = PriceDifferentialPayoff(
        payoff_id="crude-diff",
        reference_price_key="brent",
        differential_reference="grade_diff",
        strike_price=Decimal("80"),
        quantity=Decimal("1000"),
        currency="USD",
    )
    assert diff.evaluate({"brent": Decimal("82"), "grade_diff": Decimal("1.50")}).value == Decimal("3500.00")

    indexed = IndexedLinearPayoff(
        payoff_id="lng-index",
        components=(
            IndexComponentSpec(index_key="brent", weight=Decimal("0.12")),
            IndexComponentSpec(index_key="jkm", weight=Decimal("0.50")),
        ),
        spread=Decimal("0.50"),
        strike_price=Decimal("15.00"),
        quantity=Decimal("1000"),
        currency="USD",
    )
    # 0.12*80 + 0.50*12 + 0.50 = 9.6 + 6.0 + 0.5 = 16.1 -> (16.1 - 15.0)*1000 = 1100
    assert indexed.evaluate({"brent": Decimal("80"), "jkm": Decimal("12")}).value == Decimal("1100.00")

    qw = QuantityWeightedLinearPayoff(
        payoff_id="ppa-vwap",
        slices=(
            QuantityWeightedSlice(slice_id="h1", price_reference="p1", quantity_reference="q1"),
            QuantityWeightedSlice(slice_id="h2", price_reference="p2", quantity_reference="q2"),
        ),
        strike_price=Decimal("50"),
        currency="EUR",
    )
    # VWAP = (10*40 + 30*80) / 40 = 2800/40 = 70; payoff = (70 - 50) * 40 = 800
    r_qw = qw.evaluate({"p1": Decimal("40"), "q1": Decimal("10"), "p2": Decimal("80"), "q2": Decimal("30")})
    assert r_qw.value == Decimal("800")
    assert r_qw.quantity == Decimal("40")


def test_periodic_multi_period_amortising_accreting_quanto_cross_currency_and_validation() -> None:
    p1 = PeriodicLinearPayoff(
        payoff_id="strip-m1",
        period_id="M1",
        currency="USD",
        start_date=date(2026, 1, 1),
        end_date=date(2026, 1, 31),
        underlying_payoff=ForwardPayoff(
            payoff_id="fwd-m1", reference_price_key="s1", strike_price=Decimal("80"), quantity=Decimal("100"), currency="USD"
        ),
    )
    p2 = PeriodicLinearPayoff(
        payoff_id="strip-m2",
        period_id="M2",
        currency="USD",
        start_date=date(2026, 2, 1),
        end_date=date(2026, 2, 28),
        underlying_payoff=ForwardPayoff(
            payoff_id="fwd-m2", reference_price_key="s2", strike_price=Decimal("82"), quantity=Decimal("100"), currency="USD"
        ),
    )
    strip = MultiPeriodLinearPayoff(payoff_id="strip-q1", currency="USD", periods=(p1, p2))
    r_strip = strip.evaluate({"s1": Decimal("85"), "s2": Decimal("80")})
    assert r_strip.value == Decimal("300")
    assert [c.value for c in r_strip.component_results] == [Decimal("500"), Decimal("-200")]
    assert validate_linear_payoff(strip).is_valid

    # Amortising & Accreting monotonicity checks
    amort = AmortisingLinearPayoff(
        payoff_id="amort-1",
        currency="USD",
        periods=(
            LinearPeriodSpec(period_id="P1", quantity=Decimal("300"), fixed_price=Decimal("50"), reference_key="s1"),
            LinearPeriodSpec(period_id="P2", quantity=Decimal("200"), fixed_price=Decimal("50"), reference_key="s2"),
            LinearPeriodSpec(period_id="P3", quantity=Decimal("100"), fixed_price=Decimal("50"), reference_key="s3"),
        ),
    )
    assert amort.evaluate({"s1": Decimal("60"), "s2": Decimal("60"), "s3": Decimal("60")}).value == Decimal("6000")
    with pytest.raises(ValueError):
        AmortisingLinearPayoff(
            payoff_id="bad-amort",
            currency="USD",
            periods=(
                LinearPeriodSpec(period_id="P1", quantity=Decimal("100"), fixed_price=Decimal("50"), reference_key="s1"),
                LinearPeriodSpec(period_id="P2", quantity=Decimal("200"), fixed_price=Decimal("50"), reference_key="s2"),
            ),
        )

    accret = AccretingLinearPayoff(
        payoff_id="accret-1",
        currency="USD",
        periods=(
            LinearPeriodSpec(period_id="P1", quantity=Decimal("100"), fixed_price=Decimal("50"), reference_key="s1"),
            LinearPeriodSpec(period_id="P2", quantity=Decimal("250"), fixed_price=Decimal("50"), reference_key="s2"),
        ),
    )
    assert accret.evaluate({"s1": Decimal("52"), "s2": Decimal("52")}).value == Decimal("700")
    with pytest.raises(ValueError):
        AccretingLinearPayoff(
            payoff_id="bad-accret",
            currency="USD",
            periods=(
                LinearPeriodSpec(period_id="P1", quantity=Decimal("200"), fixed_price=Decimal("50"), reference_key="s1"),
                LinearPeriodSpec(period_id="P2", quantity=Decimal("100"), fixed_price=Decimal("50"), reference_key="s2"),
            ),
        )

    # Quanto (fixed contractual FX) vs CrossCurrency (observed FX at PRICE vs PAYOFF stage)
    quanto = QuantoLinearPayoff(
        payoff_id="quanto-brent-eur",
        reference_price_key="brent_usd",
        strike_price=Decimal("80"),
        quantity=Decimal("1000"),
        currency="USD",
        settlement_currency="EUR",
        quanto_fx_rate=Decimal("0.90"),
    )
    r_q = quanto.evaluate({"brent_usd": Decimal("90")})
    assert r_q.value == Decimal("9000.00")
    assert r_q.currency == "EUR"

    ccy_payoff = CrossCurrencyLinearPayoff(
        payoff_id="ccy-payoff-stage",
        reference_price_key="brent_usd",
        strike_price=Decimal("80"),
        quantity=Decimal("1000"),
        currency="USD",
        settlement_currency="EUR",
        fx_reference="USDEUR",
        conversion_stage=CrossCurrencyStage.PAYOFF,
    )
    assert ccy_payoff.evaluate({"brent_usd": Decimal("90"), "USDEUR": Decimal("0.92")}).value == Decimal("9200.00")

    ccy_price = CrossCurrencyLinearPayoff(
        payoff_id="ccy-price-stage",
        reference_price_key="brent_usd",
        strike_price=Decimal("75"),  # strike in EUR!
        quantity=Decimal("1000"),
        currency="USD",
        settlement_currency="EUR",
        fx_reference="USDEUR",
        conversion_stage=CrossCurrencyStage.PRICE,
    )
    # 90 USD * 0.92 = 82.80 EUR -> (82.80 - 75) * 1000 = 7800.00 EUR
    assert ccy_price.evaluate({"brent_usd": Decimal("90"), "USDEUR": Decimal("0.92")}).value == Decimal("7800.00")
    assert validate_linear_payoff(ccy_price, raise_on_error=True).is_valid
    assert len(ccy_price.fingerprint()) == 64
