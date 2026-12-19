"""Comprehensive tests for Section 29: Option & Commodity Hedging Strategies (payoffs/strategies/)."""

from __future__ import annotations

import importlib
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.payoffs.context import ExerciseDecision, PayoffContext
from commodex.instruments.payoffs.enums import (
    EvaluationMode,
    EvaluationStatus,
    ExerciseTreatment,
    PayoffRight,
)
from commodex.instruments.payoffs.strategies import (
    BaseStrategyPayoff,
    ButterflyPayoff,
    CallSpreadPayoff,
    CollarPayoff,
    CollarPerspective,
    CondorPayoff,
    CoveredOptionPayoff,
    CustomStrategyPayoff,
    FencePayoff,
    IronButterflyPayoff,
    IronCondorPayoff,
    MultiPeriodStrategyPayoff,
    ParticipatingForwardPayoff,
    ProtectiveOptionPayoff,
    PutSpreadPayoff,
    RatioSpreadPayoff,
    RiskReversalPayoff,
    SeagullPayoff,
    StraddlePayoff,
    StranglePayoff,
    StrategyLeg,
    StrategyPeriodLeg,
    StrategySide,
    SyntheticForwardPayoff,
    ThreeWayCollarPayoff,
    VerticalSpreadPayoff,
    make_call_leg,
    make_put_leg,
    validate_strategy_payoff,
)
from commodex.instruments.payoffs.vanilla.base import OptionPositionSide
from commodex.instruments.payoffs.vanilla.call import CallPayoff
from commodex.instruments.payoffs.vanilla.put import PutPayoff

_UTC = timezone.utc
_NOW = datetime(2026, 6, 15, 16, 0, tzinfo=_UTC)


def _ctx(
    obs: dict[str, Decimal],
    *,
    decisions: tuple[ExerciseDecision, ...] = (),
) -> PayoffContext:
    return PayoffContext(
        evaluation_mode=EvaluationMode.SCENARIO,
        effective_at=_NOW,
        knowledge_time=_NOW,
        hypothetical_observations=obs,
        exercise_decisions=decisions,
    )


# ---------------------------------------------------------------------------
# 1. All 24 modules importable
# ---------------------------------------------------------------------------
_STRATEGY_MODULES = (
    "__init__",
    "base",
    "vertical_spread",
    "call_spread",
    "put_spread",
    "straddle",
    "strangle",
    "butterfly",
    "condor",
    "iron_butterfly",
    "iron_condor",
    "ratio_spread",
    "risk_reversal",
    "collar",
    "three_way_collar",
    "fence",
    "seagull",
    "participating_forward",
    "synthetic_forward",
    "protective_option",
    "covered_option",
    "multi_period",
    "custom",
    "validation",
)


@pytest.mark.parametrize("mod_name", _STRATEGY_MODULES)
def test_all_strategy_modules_importable(mod_name: str) -> None:
    fq = (
        "commodex.instruments.payoffs.strategies"
        if mod_name == "__init__"
        else f"commodex.instruments.payoffs.strategies.{mod_name}"
    )
    mod = importlib.import_module(fq)
    assert mod is not None


# ---------------------------------------------------------------------------
# 2. Option Spreads & Volatility Strategies
# ---------------------------------------------------------------------------
def test_vertical_spread_and_call_put_spreads() -> None:
    vs = VerticalSpreadPayoff(
        payoff_id="vs_call",
        currency="USD",
        right=PayoffRight.CALL,
        reference_price_key="WTI",
        long_strike=Decimal("70"),
        short_strike=Decimal("80"),
        quantity=Decimal("100"),
    )
    assert len(vs.get_legs()) == 2
    assert isinstance(vs.get_leg("long_leg").payoff, CallPayoff)
    assert isinstance(vs.get_leg("short_leg").payoff, CallPayoff)
    assert vs.evaluate(_ctx({"WTI": Decimal("65")})).value == Decimal("0")
    assert vs.evaluate(_ctx({"WTI": Decimal("75")})).value == Decimal("500")
    assert vs.evaluate(_ctx({"WTI": Decimal("95")})).value == Decimal("1000")

    bull_call = CallSpreadPayoff(
        payoff_id="bull_call",
        currency="USD",
        reference_price_key="WTI",
        lower_strike=Decimal("70"),
        upper_strike=Decimal("80"),
        quantity=Decimal("10"),
    )
    bear_call = CallSpreadPayoff(
        payoff_id="bear_call",
        currency="USD",
        reference_price_key="WTI",
        lower_strike=Decimal("70"),
        upper_strike=Decimal("80"),
        quantity=Decimal("10"),
        strategy_side=StrategySide.SHORT,
    )
    assert bull_call.evaluate(_ctx({"WTI": Decimal("85")})).value == Decimal("100")
    assert bear_call.evaluate(_ctx({"WTI": Decimal("85")})).value == Decimal("-100")

    put_spread = PutSpreadPayoff(
        payoff_id="bear_put",
        currency="USD",
        reference_price_key="WTI",
        lower_strike=Decimal("60"),
        upper_strike=Decimal("70"),
        quantity=Decimal("10"),
    )
    assert put_spread.evaluate(_ctx({"WTI": Decimal("55")})).value == Decimal("100")
    assert put_spread.evaluate(_ctx({"WTI": Decimal("64")})).value == Decimal("60")
    assert put_spread.evaluate(_ctx({"WTI": Decimal("75")})).value == Decimal("0")


def test_straddle_and_strangle() -> None:
    straddle = StraddlePayoff(
        payoff_id="straddle",
        currency="USD",
        reference_price_key="BRENT",
        strike=Decimal("80"),
        quantity=Decimal("50"),
    )
    assert len(straddle.get_legs()) == 2
    assert straddle.evaluate(_ctx({"BRENT": Decimal("80")})).value == Decimal("0")
    assert straddle.evaluate(_ctx({"BRENT": Decimal("92")})).value == Decimal("600")
    assert straddle.evaluate(_ctx({"BRENT": Decimal("68")})).value == Decimal("600")

    short_straddle = StraddlePayoff(
        payoff_id="short_straddle",
        currency="USD",
        reference_price_key="BRENT",
        strike=Decimal("80"),
        quantity=Decimal("50"),
        strategy_side=StrategySide.SHORT,
    )
    assert short_straddle.evaluate(_ctx({"BRENT": Decimal("92")})).value == Decimal("-600")

    strangle = StranglePayoff(
        payoff_id="strangle",
        currency="USD",
        reference_price_key="BRENT",
        put_strike=Decimal("70"),
        call_strike=Decimal("90"),
        quantity=Decimal("10"),
    )
    assert strangle.evaluate(_ctx({"BRENT": Decimal("80")})).value == Decimal("0")
    assert strangle.evaluate(_ctx({"BRENT": Decimal("62")})).value == Decimal("80")
    assert strangle.evaluate(_ctx({"BRENT": Decimal("97")})).value == Decimal("70")


def test_butterfly_condor_iron_butterfly_iron_condor() -> None:
    bfly = ButterflyPayoff(
        payoff_id="bfly",
        currency="USD",
        reference_price_key="HH",
        lower_strike=Decimal("3"),
        middle_strike=Decimal("4"),
        upper_strike=Decimal("5"),
        quantity=Decimal("100"),
    )
    assert len(bfly.get_legs()) == 3
    assert bfly.evaluate(_ctx({"HH": Decimal("2")})).value == Decimal("0")
    assert bfly.evaluate(_ctx({"HH": Decimal("4")})).value == Decimal("100")
    assert bfly.evaluate(_ctx({"HH": Decimal("4.5")})).value == Decimal("50")
    assert bfly.evaluate(_ctx({"HH": Decimal("6")})).value == Decimal("0")

    condor = CondorPayoff(
        payoff_id="condor",
        currency="USD",
        reference_price_key="HH",
        strike_1=Decimal("3"),
        strike_2=Decimal("4"),
        strike_3=Decimal("5"),
        strike_4=Decimal("6"),
        quantity=Decimal("10"),
    )
    assert len(condor.get_legs()) == 4
    assert condor.evaluate(_ctx({"HH": Decimal("2.5")})).value == Decimal("0")
    assert condor.evaluate(_ctx({"HH": Decimal("4.5")})).value == Decimal("10")
    assert condor.evaluate(_ctx({"HH": Decimal("5.5")})).value == Decimal("5")
    assert condor.evaluate(_ctx({"HH": Decimal("7")})).value == Decimal("0")

    iron_bfly = IronButterflyPayoff(
        payoff_id="iron_bfly",
        currency="USD",
        reference_price_key="WTI",
        lower_strike=Decimal("70"),
        middle_strike=Decimal("80"),
        upper_strike=Decimal("90"),
        quantity=Decimal("10"),
    )
    assert len(iron_bfly.get_legs()) == 4
    # At S=80 all 4 legs expire 0 -> net 0; at wings S<=70 or S>=90 net loss = -100
    assert iron_bfly.evaluate(_ctx({"WTI": Decimal("80")})).value == Decimal("0")
    assert iron_bfly.evaluate(_ctx({"WTI": Decimal("75")})).value == Decimal("-50")
    assert iron_bfly.evaluate(_ctx({"WTI": Decimal("60")})).value == Decimal("-100")
    assert iron_bfly.evaluate(_ctx({"WTI": Decimal("100")})).value == Decimal("-100")

    iron_condor = IronCondorPayoff(
        payoff_id="iron_condor",
        currency="USD",
        reference_price_key="WTI",
        put_wing_strike=Decimal("65"),
        put_short_strike=Decimal("70"),
        call_short_strike=Decimal("85"),
        call_wing_strike=Decimal("90"),
        quantity=Decimal("10"),
    )
    assert len(iron_condor.get_legs()) == 4
    assert iron_condor.evaluate(_ctx({"WTI": Decimal("78")})).value == Decimal("0")
    assert iron_condor.evaluate(_ctx({"WTI": Decimal("60")})).value == Decimal("-50")
    assert iron_condor.evaluate(_ctx({"WTI": Decimal("95")})).value == Decimal("-50")


def test_ratio_spread_and_risk_reversal() -> None:
    ratio = RatioSpreadPayoff(
        payoff_id="ratio_call",
        currency="USD",
        right=PayoffRight.CALL,
        reference_price_key="WTI",
        long_strike=Decimal("70"),
        short_strike=Decimal("80"),
        long_ratio=Decimal("1"),
        short_ratio=Decimal("2"),
        quantity=Decimal("10"),
    )
    assert ratio.evaluate(_ctx({"WTI": Decimal("80")})).value == Decimal("100")
    # At S=90: long 10*(90-70)=200, short 20*(90-80)=-200 -> 0
    assert ratio.evaluate(_ctx({"WTI": Decimal("90")})).value == Decimal("0")
    # At S=100: 300 - 400 = -100
    assert ratio.evaluate(_ctx({"WTI": Decimal("100")})).value == Decimal("-100")

    rr = RiskReversalPayoff(
        payoff_id="rr",
        currency="USD",
        reference_price_key="WTI",
        put_strike=Decimal("65"),
        call_strike=Decimal("85"),
        quantity=Decimal("10"),
    )
    assert rr.evaluate(_ctx({"WTI": Decimal("75")})).value == Decimal("0")
    assert rr.evaluate(_ctx({"WTI": Decimal("95")})).value == Decimal("100")
    assert rr.evaluate(_ctx({"WTI": Decimal("55")})).value == Decimal("-100")


# ---------------------------------------------------------------------------
# 3. Section 29.1 Producer Price Collar (Hedge-Only + Combined with Underlying)
# ---------------------------------------------------------------------------
def test_section_29_1_producer_price_collar_example() -> None:
    """Section 29.1: H(S) = Q[max(K_f - S, 0) - max(S - K_c, 0)], V(S) = Q*S + H(S)."""
    q = Decimal("100")
    kf = Decimal("60")
    kc = Decimal("90")

    hedge_only = CollarPayoff(
        payoff_id="prod_collar_hedge",
        currency="USD",
        reference_price_key="CRUDE",
        floor_strike=kf,
        cap_strike=kc,
        quantity=q,
        perspective=CollarPerspective.PRODUCER,
        include_underlying_exposure=False,
    )
    assert [leg.leg_id for leg in hedge_only.get_legs()] == ["floor_put", "cap_call"]
    assert isinstance(hedge_only.get_leg("floor_put").payoff, PutPayoff)
    assert isinstance(hedge_only.get_leg("cap_call").payoff, CallPayoff)

    assert hedge_only.evaluate(_ctx({"CRUDE": Decimal("50")})).value == Decimal("1000")
    assert hedge_only.evaluate(_ctx({"CRUDE": Decimal("75")})).value == Decimal("0")
    assert hedge_only.evaluate(_ctx({"CRUDE": Decimal("110")})).value == Decimal("-2000")

    combined = CollarPayoff(
        payoff_id="prod_collar_combined",
        currency="USD",
        reference_price_key="CRUDE",
        floor_strike=kf,
        cap_strike=kc,
        quantity=q,
        perspective=CollarPerspective.PRODUCER,
        include_underlying_exposure=True,
    )
    # Preserves all 3 constituent legs rather than collapsing to a piecewise formula
    assert [leg.leg_id for leg in combined.get_legs()] == ["underlying_sale", "floor_put", "cap_call"]

    for spot, expected_eff_price in (
        (Decimal("40"), Decimal("60")),
        (Decimal("50"), Decimal("60")),
        (Decimal("60"), Decimal("60")),
        (Decimal("75"), Decimal("75")),
        (Decimal("90"), Decimal("90")),
        (Decimal("110"), Decimal("90")),
    ):
        res = combined.evaluate(_ctx({"CRUDE": spot}))
        assert res.status is EvaluationStatus.COMPLETE
        assert res.value == q * expected_eff_price
        assert len(res.component_results) == 3

    # Negative commodity price still respected cleanly (effective price floored at K_f)
    neg_res = combined.evaluate(_ctx({"CRUDE": Decimal("-10")}))
    assert neg_res.value == q * kf


def test_consumer_collar_and_fence() -> None:
    consumer_collar = CollarPayoff(
        payoff_id="cons_collar",
        currency="USD",
        reference_price_key="JET",
        floor_strike=Decimal("70"),
        cap_strike=Decimal("95"),
        quantity=Decimal("100"),
        perspective=CollarPerspective.CONSUMER,
        include_underlying_exposure=True,
    )
    # Consumer pays effective price bounded in [70, 95] -> net cashflow in [-9500, -7000]
    assert consumer_collar.evaluate(_ctx({"JET": Decimal("50")})).value == Decimal("-7000")
    assert consumer_collar.evaluate(_ctx({"JET": Decimal("82")})).value == Decimal("-8200")
    assert consumer_collar.evaluate(_ctx({"JET": Decimal("120")})).value == Decimal("-9500")

    fence = FencePayoff(
        payoff_id="fence",
        currency="USD",
        reference_price_key="CRUDE",
        floor_strike=Decimal("60"),
        cap_strike=Decimal("90"),
        quantity=Decimal("10"),
    )
    assert fence.evaluate(_ctx({"CRUDE": Decimal("50")})).value == Decimal("100")
    assert fence.evaluate(_ctx({"CRUDE": Decimal("100")})).value == Decimal("-100")


def test_three_way_collar_and_seagull() -> None:
    # Producer 3-way collar: short put(50) + long put(65) + short call(85) + underlying sale
    twc = ThreeWayCollarPayoff(
        payoff_id="twc_prod",
        currency="USD",
        reference_price_key="WTI",
        strike_1=Decimal("50"),
        strike_2=Decimal("65"),
        strike_3=Decimal("85"),
        quantity=Decimal("10"),
        perspective=CollarPerspective.PRODUCER,
        include_underlying_exposure=True,
    )
    assert len(twc.get_legs()) == 4
    # S=40: sale 400 + long put(65) +250 + short put(50) -100 = 550 (effective 55 = S + 15)
    assert twc.evaluate(_ctx({"WTI": Decimal("40")})).value == Decimal("550")
    # S=60: floored at 65 -> 650
    assert twc.evaluate(_ctx({"WTI": Decimal("60")})).value == Decimal("650")
    # S=75: unhedged -> 750
    assert twc.evaluate(_ctx({"WTI": Decimal("75")})).value == Decimal("750")
    # S=100: capped at 85 -> 850
    assert twc.evaluate(_ctx({"WTI": Decimal("100")})).value == Decimal("850")

    seagull = SeagullPayoff(
        payoff_id="seagull_cons",
        currency="USD",
        reference_price_key="WTI",
        strike_1=Decimal("60"),
        strike_2=Decimal("75"),
        strike_3=Decimal("90"),
        quantity=Decimal("10"),
        perspective=CollarPerspective.CONSUMER,
    )
    assert len(seagull.get_legs()) == 3
    # Consumer seagull hedge-only: short put(60) + long call(75) + short call(90)
    assert seagull.evaluate(_ctx({"WTI": Decimal("50")})).value == Decimal("-100")
    assert seagull.evaluate(_ctx({"WTI": Decimal("70")})).value == Decimal("0")
    assert seagull.evaluate(_ctx({"WTI": Decimal("82")})).value == Decimal("70")
    assert seagull.evaluate(_ctx({"WTI": Decimal("105")})).value == Decimal("150")


# ---------------------------------------------------------------------------
# 4. Participating Forward, Synthetic Forward, Protective & Covered Options
# ---------------------------------------------------------------------------
def test_participating_forward_and_synthetic_forward() -> None:
    pf = ParticipatingForwardPayoff(
        payoff_id="pf_prod",
        currency="USD",
        reference_price_key="GAS",
        strike=Decimal("4.00"),
        quantity=Decimal("100"),
        participation_fraction=Decimal("0.5"),
        perspective=CollarPerspective.PRODUCER,
        include_underlying_exposure=True,
    )
    assert len(pf.get_legs()) == 3
    # Below strike: 100% protected at 4.00 -> 400
    assert pf.evaluate(_ctx({"GAS": Decimal("3.00")})).value == Decimal("400")
    # Above strike: S=6.00 -> sale 600 - short 50*call(4)=100 -> 500 (effective 5.00 = 4 + 50% of 2)
    assert pf.evaluate(_ctx({"GAS": Decimal("6.00")})).value == Decimal("500")

    sf = SyntheticForwardPayoff(
        payoff_id="syn_fwd",
        currency="USD",
        reference_price_key="COPPER",
        strike=Decimal("9000"),
        quantity=Decimal("25"),
    )
    assert len(sf.get_legs()) == 2
    for spot in (Decimal("8200"), Decimal("9000"), Decimal("9850"), Decimal("-50")):
        assert sf.evaluate(_ctx({"COPPER": spot})).value == Decimal("25") * (spot - Decimal("9000"))


def test_protective_and_covered_options() -> None:
    prot_put = ProtectiveOptionPayoff(
        payoff_id="prot_put",
        currency="USD",
        reference_price_key="WTI",
        strike_price=Decimal("70"),
        quantity=Decimal("100"),
        perspective=CollarPerspective.PRODUCER,
    )
    assert len(prot_put.get_legs()) == 2
    assert prot_put.evaluate(_ctx({"WTI": Decimal("55")})).value == Decimal("7000")
    assert prot_put.evaluate(_ctx({"WTI": Decimal("85")})).value == Decimal("8500")

    prot_call = ProtectiveOptionPayoff(
        payoff_id="prot_call",
        currency="USD",
        reference_price_key="WTI",
        strike_price=Decimal("80"),
        quantity=Decimal("100"),
        perspective=CollarPerspective.CONSUMER,
    )
    assert prot_call.evaluate(_ctx({"WTI": Decimal("65")})).value == Decimal("-6500")
    assert prot_call.evaluate(_ctx({"WTI": Decimal("95")})).value == Decimal("-8000")

    cov_call = CoveredOptionPayoff(
        payoff_id="cov_call",
        currency="USD",
        reference_price_key="WTI",
        strike_price=Decimal("85"),
        quantity=Decimal("100"),
        perspective=CollarPerspective.PRODUCER,
    )
    assert cov_call.evaluate(_ctx({"WTI": Decimal("70")})).value == Decimal("7000")
    assert cov_call.evaluate(_ctx({"WTI": Decimal("100")})).value == Decimal("8500")

    cov_put = CoveredOptionPayoff(
        payoff_id="cov_put",
        currency="USD",
        reference_price_key="WTI",
        strike_price=Decimal("65"),
        quantity=Decimal("100"),
        perspective=CollarPerspective.CONSUMER,
    )
    assert cov_put.evaluate(_ctx({"WTI": Decimal("50")})).value == Decimal("-6500")
    assert cov_put.evaluate(_ctx({"WTI": Decimal("80")})).value == Decimal("-8000")


# ---------------------------------------------------------------------------
# 5. Multi-Period Strip, Custom Strategy with Explicit Leg Lifecycle, Validation
# ---------------------------------------------------------------------------
def test_multi_period_strategy_strip() -> None:
    jan = CollarPayoff(
        payoff_id="collar_jan",
        currency="USD",
        reference_price_key="WTI_JAN",
        floor_strike=Decimal("60"),
        cap_strike=Decimal("90"),
        quantity=Decimal("100"),
    )
    feb = CollarPayoff(
        payoff_id="collar_feb",
        currency="USD",
        reference_price_key="WTI_FEB",
        floor_strike=Decimal("62"),
        cap_strike=Decimal("92"),
        quantity=Decimal("100"),
    )
    strip = MultiPeriodStrategyPayoff(
        payoff_id="q1_collar_strip",
        currency="USD",
        periods=(
            StrategyPeriodLeg(period_id="2026-01", strategy=jan, lifecycle_reference="LC_JAN"),
            StrategyPeriodLeg(period_id="2026-02", strategy=feb, lifecycle_reference="LC_FEB"),
        ),
    )
    assert len(strip.get_legs()) == 2
    assert len(strip.get_flattened_legs()) == 4
    assert set(strip.get_underlying_references()) == {"WTI_JAN", "WTI_FEB"}

    # Jan S=55 -> +500; Feb S=97 -> -500; net = 0
    res = strip.evaluate(_ctx({"WTI_JAN": Decimal("55"), "WTI_FEB": Decimal("97")}))
    assert res.status is EvaluationStatus.COMPLETE
    assert res.value == Decimal("0")
    assert len(res.component_results) == 2

    # Partial observation: only Jan available -> PARTIAL
    partial = strip.evaluate(_ctx({"WTI_JAN": Decimal("55")}))
    assert partial.status is EvaluationStatus.PARTIAL
    assert "WTI_FEB" in partial.unresolved_requirements


def test_custom_strategy_preserves_explicit_leg_lifecycle_and_net_premium() -> None:
    explicit_call = make_call_leg(
        payoff_id="custom_strat",
        leg_id="manual_call",
        role="explicit_exercise_call",
        currency="USD",
        reference_price_key="GOLD",
        strike_price=Decimal("2400"),
        quantity=Decimal("10"),
        position_side=OptionPositionSide.HOLDER,
        exercise_treatment=ExerciseTreatment.EXPLICIT,
    )
    auto_put = make_put_leg(
        payoff_id="custom_strat",
        leg_id="auto_put",
        role="auto_hedge_put",
        currency="USD",
        reference_price_key="GOLD",
        strike_price=Decimal("2200"),
        quantity=Decimal("10"),
        position_side=OptionPositionSide.WRITER,
        exercise_treatment=ExerciseTreatment.AUTOMATIC,
    )
    strat = CustomStrategyPayoff(
        payoff_id="custom_strat",
        currency="USD",
        legs=(explicit_call, auto_put),
        net_premium=Decimal("-150"),  # paid 150 premium
        description="Asymmetric gold call + short put with explicit call exercise",
    )
    assert [leg.leg_id for leg in strat.get_legs()] == ["manual_call", "auto_put", "net_premium"]

    # Without an exercise decision for manual_call, that leg stays unresolved -> PARTIAL
    no_dec = strat.evaluate(_ctx({"GOLD": Decimal("2500")}))
    assert no_dec.status is EvaluationStatus.PARTIAL

    # Supply explicit exercise decision for manual_call -> 10*(2500-2400) - 0 - 150 = 850
    dec = ExerciseDecision(
        decision_id="DEC_1",
        decision_time=_NOW,
        exercised=True,
        exercise_quantity=Decimal("10"),
    )
    with_dec = strat.evaluate(_ctx({"GOLD": Decimal("2500")}, decisions=(dec,)))
    assert with_dec.status is EvaluationStatus.COMPLETE
    assert with_dec.value == Decimal("850")


def test_validate_strategy_payoff() -> None:
    collar = CollarPayoff(
        payoff_id="val_collar",
        currency="USD",
        reference_price_key="WTI",
        floor_strike=Decimal("60"),
        cap_strike=Decimal("90"),
        quantity=Decimal("10"),
        include_underlying_exposure=True,
    )
    report = validate_strategy_payoff(collar)
    assert report.is_valid
    assert report.leg_count == 3
    assert report.issues == ()

    # Currency mismatch detected cleanly
    bad = CustomStrategyPayoff(
        payoff_id="bad_ccy",
        currency="USD",
        legs=(
            StrategyLeg(
                leg_id="eur_call",
                role="mismatched_ccy",
                payoff=CallPayoff(
                    payoff_id="eur_call_inner",
                    currency="EUR",
                    reference_price_key="TTF",
                    strike_price=Decimal("35"),
                    quantity=Decimal("10"),
                ),
            ),
        ),
    )
    bad_report = validate_strategy_payoff(bad)
    assert not bad_report.is_valid
    assert any(i.code == "currency_mismatch" for i in bad_report.issues)

    # Non-strategy object fails cleanly
    not_strat = validate_strategy_payoff(object())
    assert not not_strat.is_valid
    assert not_strat.issues[0].code == "not_a_strategy_payoff"
