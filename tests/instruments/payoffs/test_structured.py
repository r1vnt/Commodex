"""Unit tests for Section 28 — Structured Payoffs (payoffs/structured/)."""

from __future__ import annotations

import importlib
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.payoffs.context import ExerciseDecision, PayoffContext
from commodex.instruments.payoffs.enums import EvaluationMode, EvaluationStatus, PayoffOutcomeType
from commodex.instruments.payoffs.linear import FixedPayoff, ForwardPayoff
from commodex.instruments.payoffs.structured import (
    AccumulatorFixingSpec,
    AccumulatorPayoff,
    AutocallablePayoff,
    AutocallCouponPolicy,
    AutocallObservationSpec,
    CallableStructuredPayoff,
    CancellableStructuredPayoff,
    CappedStructuredPayoff,
    CollaredStructuredPayoff,
    CommodityLinkedNotePayoff,
    ContingentCouponPayoff,
    ContingentCouponPeriod,
    DecumulatorPayoff,
    DualCurrencyPayoff,
    ExtendibleStructuredPayoff,
    FlooredStructuredPayoff,
    LeveragedStructuredPayoff,
    MemoryCouponPayoff,
    MultiAssetLegSpec,
    MultiAssetSelectionMode,
    MultiAssetStructuredPayoff,
    ParticipatingStructuredPayoff,
    PrincipalAtRiskPayoff,
    PrincipalProtectedPayoff,
    PuttableStructuredPayoff,
    RatchetPayoff,
    ReverseConvertiblePayoff,
    StepDownPayoff,
    StepPeriodSpec,
    StepUpPayoff,
    StructuredComponent,
    StructuredCompositePayoff,
    StructuredRangeAccrualPayoff,
    StructuredSupplyPayoff,
    TargetFinalObservationTreatment,
    TargetPeriodSpec,
    TargetRedemptionPayoff,
    TargetRedemptionState,
    TerminationReason,
    TerminationState,
    validate_structured_payoff,
)

UTC = timezone.utc


def _ctx(values: dict[str, object], *, decisions: tuple[ExerciseDecision, ...] = ()) -> PayoffContext:
    return PayoffContext(
        evaluation_mode=EvaluationMode.SCENARIO,
        effective_at=datetime(2026, 12, 15, 12, 0, tzinfo=UTC),
        knowledge_time=datetime(2026, 12, 15, 12, 0, tzinfo=UTC),
        hypothetical_observations=values,
        exercise_decisions=decisions,
    )


@pytest.mark.parametrize(
    "module_name",
    [
        "commodex.instruments.payoffs.structured",
        "commodex.instruments.payoffs.structured.base",
        "commodex.instruments.payoffs.structured.components",
        "commodex.instruments.payoffs.structured.capped",
        "commodex.instruments.payoffs.structured.floored",
        "commodex.instruments.payoffs.structured.collared",
        "commodex.instruments.payoffs.structured.leveraged",
        "commodex.instruments.payoffs.structured.participating",
        "commodex.instruments.payoffs.structured.callable",
        "commodex.instruments.payoffs.structured.puttable",
        "commodex.instruments.payoffs.structured.cancellable",
        "commodex.instruments.payoffs.structured.extendible",
        "commodex.instruments.payoffs.structured.accumulator",
        "commodex.instruments.payoffs.structured.decumulator",
        "commodex.instruments.payoffs.structured.target_redemption",
        "commodex.instruments.payoffs.structured.autocallable",
        "commodex.instruments.payoffs.structured.range_accrual",
        "commodex.instruments.payoffs.structured.contingent_coupon",
        "commodex.instruments.payoffs.structured.memory_coupon",
        "commodex.instruments.payoffs.structured.principal_protected",
        "commodex.instruments.payoffs.structured.principal_at_risk",
        "commodex.instruments.payoffs.structured.commodity_linked_note",
        "commodex.instruments.payoffs.structured.dual_currency",
        "commodex.instruments.payoffs.structured.multi_asset",
        "commodex.instruments.payoffs.structured.reverse_convertible",
        "commodex.instruments.payoffs.structured.step_up",
        "commodex.instruments.payoffs.structured.step_down",
        "commodex.instruments.payoffs.structured.ratchet",
        "commodex.instruments.payoffs.structured.structured_supply",
        "commodex.instruments.payoffs.structured.termination",
        "commodex.instruments.payoffs.structured.validation",
    ],
)
def test_all_31_structured_modules_importable(module_name: str) -> None:
    assert importlib.import_module(module_name) is not None


def test_modifiers_components_and_embedded_optionality() -> None:
    fwd = ForwardPayoff(
        payoff_id="fwd.oil",
        currency="USD",
        reference_price_key="S",
        strike_price=Decimal("80"),
        quantity=Decimal("100"),
    )
    # Cap, Floor, Collar, Asymmetric Leverage
    cap = CappedStructuredPayoff(payoff_id="st.cap", currency="USD", underlying_payoff=fwd, cap_amount=Decimal("1500"))
    flr = FlooredStructuredPayoff(payoff_id="st.flr", currency="USD", underlying_payoff=fwd, floor_amount=Decimal("-500"))
    col = CollaredStructuredPayoff(
        payoff_id="st.col", currency="USD", underlying_payoff=fwd, floor_level=Decimal("-500"), cap_level=Decimal("1500")
    )
    lev = LeveragedStructuredPayoff(
        payoff_id="st.lev",
        currency="USD",
        underlying_payoff=fwd,
        leverage_factor=Decimal("1.5"),
        downside_leverage_factor=Decimal("2"),
    )
    assert cap.evaluate(_ctx({"S": Decimal("100")})).value == Decimal("1500")
    assert flr.evaluate(_ctx({"S": Decimal("60")})).value == Decimal("-500")
    assert col.evaluate(_ctx({"S": Decimal("90")})).value == Decimal("1000")
    assert lev.evaluate(_ctx({"S": Decimal("90")})).value == Decimal("1500.0")
    assert lev.evaluate(_ctx({"S": Decimal("75")})).value == Decimal("-1000")

    # Participating note: notional 1000, S0=100, S=120 => perf=0.20 * 1.5 participation = 0.30 => 1300
    part = ParticipatingStructuredPayoff(
        payoff_id="st.part",
        currency="USD",
        notional=Decimal("1000"),
        underlying_key="S",
        initial_level=Decimal("100"),
        upside_participation=Decimal("1.5"),
        base_return=Decimal("1"),
    )
    assert part.evaluate(_ctx({"S": Decimal("120")})).value == Decimal("1300.0")

    # Composite combining fixed leg + participating leg
    comp = StructuredCompositePayoff(
        payoff_id="st.comp",
        currency="USD",
        components=(
            StructuredComponent(component_id="coupon", payoff=FixedPayoff(payoff_id="c", currency="USD", amount=Decimal("50"))),
            StructuredComponent(component_id="note", payoff=part),
        ),
    )
    assert comp.evaluate(_ctx({"S": Decimal("120")})).value == Decimal("1350.0")

    # Embedded optionality: Callable, Puttable, Cancellable, Extendible (all require explicit election)
    cont = FixedPayoff(payoff_id="cont", currency="USD", amount=Decimal("1000"))
    call_p = CallableStructuredPayoff(
        payoff_id="st.callable",
        currency="USD",
        continuation_payoff=cont,
        call_redemption_amount=Decimal("1020"),
        accrued_obligation_amount=Decimal("30"),
    )
    assert call_p.evaluate(_ctx({})).status is EvaluationStatus.UNRESOLVED
    r_called = call_p.evaluate(_ctx({"issuer_called": True}))
    assert r_called.value == Decimal("1050")
    assert TerminationState.from_payoff_state(r_called.resulting_state).reason is TerminationReason.ISSUER_CALL

    put_p = PuttableStructuredPayoff(
        payoff_id="st.puttable", currency="USD", continuation_payoff=cont, put_redemption_amount=Decimal("980")
    )
    assert put_p.evaluate(_ctx({"holder_put": True})).value == Decimal("980")

    canc_p = CancellableStructuredPayoff(
        payoff_id="st.cancel",
        currency="USD",
        remaining_payoff=cont,
        cancellation_fee=Decimal("-25"),
        accrued_obligation_amount=Decimal("100"),
    )
    assert canc_p.evaluate(_ctx({"cancelled": True})).value == Decimal("75")  # Preserves 100 accrued minus 25 break fee

    ext_p = ExtendibleStructuredPayoff(
        payoff_id="st.extend",
        currency="USD",
        base_payoff=cont,
        extension_payoff=FixedPayoff(payoff_id="ext", currency="USD", amount=Decimal("400")),
        extension_fee=Decimal("-10"),
    )
    assert ext_p.evaluate(_ctx({"extended": False})).value == Decimal("1000")
    assert ext_p.evaluate(_ctx({"extended": True})).value == Decimal("1390")


def test_accumulator_decumulator_tarf_and_autocallable() -> None:
    # 28.2 Accumulator: K=100, q=10, 2x below K, upward KO at 115
    # F1 (guaranteed): S1=95 (<100) => q=20, C1 = 20*(95-100) = -100
    # F2: S2=105 (>=100) => q=10, C2 = 10*(105-100) = +50
    # F3: S3=120 (>=115 KO!) => knocks out, F3 & F4 cancelled; prior accumulations preserved: qty=30, cash=-50
    acc = AccumulatorPayoff(
        payoff_id="st.acc",
        currency="USD",
        strike=Decimal("100"),
        base_quantity=Decimal("10"),
        below_strike_multiplier=Decimal("2"),
        knock_out_barrier=Decimal("115"),
        fixings=(
            AccumulatorFixingSpec(period_id="F1", price_key="S1", is_guaranteed=True),
            AccumulatorFixingSpec(period_id="F2", price_key="S2"),
            AccumulatorFixingSpec(period_id="F3", price_key="S3"),
            AccumulatorFixingSpec(period_id="F4", price_key="S4"),
        ),
    )
    r_acc = acc.evaluate(_ctx({"S1": Decimal("95"), "S2": Decimal("105"), "S3": Decimal("120"), "S4": Decimal("80")}))
    assert r_acc.status is EvaluationStatus.COMPLETE
    assert r_acc.quantity == Decimal("30")
    assert r_acc.value == Decimal("-50")
    ts_acc = TerminationState.from_payoff_state(r_acc.resulting_state)
    assert ts_acc.is_terminated and ts_acc.terminated_at_period == "F3"
    assert ts_acc.cancelled_period_ids == ("F3", "F4")

    # Decumulator: K=100, q=10, 2x above K, downward KO at 85
    # F1: S1=105 (>100) => q=20, C1 = 20*(100-105) = -100
    # F2: S2=95 (<=100) => q=10, C2 = 10*(100-95) = +50
    # F3: S3=80 (<=85 KO!) => terminates
    dec = DecumulatorPayoff(
        payoff_id="st.dec",
        currency="USD",
        strike=Decimal("100"),
        base_quantity=Decimal("10"),
        above_strike_multiplier=Decimal("2"),
        knock_out_barrier=Decimal("85"),
        fixings=(
            AccumulatorFixingSpec(period_id="F1", price_key="S1"),
            AccumulatorFixingSpec(period_id="F2", price_key="S2"),
            AccumulatorFixingSpec(period_id="F3", price_key="S3"),
        ),
    )
    r_dec = dec.evaluate(_ctx({"S1": Decimal("105"), "S2": Decimal("95"), "S3": Decimal("80")}))
    assert r_dec.quantity == Decimal("30")
    assert r_dec.value == Decimal("-50")

    # 28.3 Target Redemption (TARF): target=200, K=100, q=10, downside_leverage=2
    # P1: S1=95 => loss = 10*(-5)*2 = -100 (does NOT affect positive target)
    # P2: S2=115 => gain = +150 (cum=150, rem=50)
    # P3: S3=110 => raw gain = +100 -> reaches target 200!
    #   CLIP_TO_TARGET: clipped to remaining 50 => total = -100 + 150 + 50 = +100; P4 cancelled
    #   FULL_PAYMENT:   paid full 100           => total = -100 + 150 + 100 = +150; P4 cancelled
    periods = (
        TargetPeriodSpec(period_id="P1", price_key="S1"),
        TargetPeriodSpec(period_id="P2", price_key="S2"),
        TargetPeriodSpec(period_id="P3", price_key="S3"),
        TargetPeriodSpec(period_id="P4", price_key="S4"),
    )
    tarf_clip = TargetRedemptionPayoff(
        payoff_id="st.tarf.clip",
        currency="USD",
        periods=periods,
        target_amount=Decimal("200"),
        strike=Decimal("100"),
        quantity=Decimal("10"),
        downside_leverage=Decimal("2"),
        final_observation_treatment=TargetFinalObservationTreatment.CLIP_TO_TARGET,
    )
    tarf_full = TargetRedemptionPayoff(
        payoff_id="st.tarf.full",
        currency="USD",
        periods=periods,
        target_amount=Decimal("200"),
        strike=Decimal("100"),
        quantity=Decimal("10"),
        downside_leverage=Decimal("2"),
        final_observation_treatment=TargetFinalObservationTreatment.FULL_PAYMENT,
    )
    ctx_t = _ctx({"S1": Decimal("95"), "S2": Decimal("115"), "S3": Decimal("110"), "S4": Decimal("50")})
    r_clip = tarf_clip.evaluate(ctx_t)
    assert r_clip.value == Decimal("100")
    st_clip = TargetRedemptionState.from_payoff_state(r_clip.resulting_state)
    assert st_clip.is_terminated and st_clip.remaining_target == Decimal("0") and st_clip.cancelled_period_ids == ("P4",)
    assert tarf_full.evaluate(ctx_t).value == Decimal("150")

    # 28.4 Autocallable with MEMORY coupons & preserved prior accrued:
    # Notional 1000, coupon 5% (50), coupon barrier 80, autocall barrier 100, prior_accrued_unpaid=25
    # Obs 1: S1=75 (<80) => 50 stored in memory
    # Obs 2: S2=105 (>=100 autocall & >=80 coupon) => pays 1000 redemption + 50 current + 50 memory + 25 prior = 1125; Obs 3 cancelled!
    ac = AutocallablePayoff(
        payoff_id="st.autocall",
        currency="USD",
        notional=Decimal("1000"),
        initial_level=Decimal("100"),
        coupon_policy=AutocallCouponPolicy.MEMORY,
        maturity_protection_barrier=Decimal("70"),
        prior_accrued_unpaid=Decimal("25"),
        observations=(
            AutocallObservationSpec(period_id="O1", observation_key="S1", autocall_barrier=Decimal("100"), coupon_barrier=Decimal("80"), coupon_rate=Decimal("0.05")),
            AutocallObservationSpec(period_id="O2", observation_key="S2", autocall_barrier=Decimal("100"), coupon_barrier=Decimal("80"), coupon_rate=Decimal("0.05")),
            AutocallObservationSpec(period_id="O3", observation_key="S3", autocall_barrier=Decimal("100"), coupon_barrier=Decimal("80"), coupon_rate=Decimal("0.05")),
        ),
    )
    r_ac = ac.evaluate(_ctx({"S1": Decimal("75"), "S2": Decimal("105"), "S3": Decimal("40")}))
    assert r_ac.value == Decimal("1125.00")
    ts_ac = TerminationState.from_payoff_state(r_ac.resulting_state)
    assert ts_ac.reason is TerminationReason.AUTOCALL and ts_ac.cancelled_period_ids == ("O3",)
    assert ts_ac.preserved_accrued_amount == Decimal("125.00")

    # Never autocalled & maturity barrier breached (S3=60 < 70): redemption 600 + 25 prior = 625
    r_mat = ac.evaluate(_ctx({"S1": Decimal("75"), "S2": Decimal("75"), "S3": Decimal("60")}))
    assert r_mat.value == Decimal("625.0")


def test_coupons_notes_dual_currency_multi_asset_reverse_conv_steps_ratchet_and_supply() -> None:
    # Range accrual: 3 of 4 days in [70, 90] => 0.75 * 1000 * 0.08 = 60
    ra = StructuredRangeAccrualPayoff(
        payoff_id="st.ra",
        currency="USD",
        notional=Decimal("1000"),
        observation_keys=("D1", "D2", "D3", "D4"),
        lower_bound=Decimal("70"),
        upper_bound=Decimal("90"),
        coupon_rate=Decimal("0.08"),
    )
    assert ra.evaluate(_ctx({"D1": Decimal("75"), "D2": Decimal("80"), "D3": Decimal("95"), "D4": Decimal("90")})).value == Decimal("60.00")

    # Contingent & Memory coupons
    c_periods = (
        ContingentCouponPeriod(period_id="C1", observation_key="S1", coupon_barrier=Decimal("80"), coupon_rate=Decimal("0.05")),
        ContingentCouponPeriod(period_id="C2", observation_key="S2", coupon_barrier=Decimal("80"), coupon_rate=Decimal("0.05")),
    )
    cc = ContingentCouponPayoff(payoff_id="st.cc", currency="USD", notional=Decimal("1000"), periods=c_periods)
    mc = MemoryCouponPayoff(payoff_id="st.mc", currency="USD", notional=Decimal("1000"), periods=c_periods)
    assert cc.evaluate(_ctx({"S1": Decimal("70"), "S2": Decimal("85")})).value == Decimal("50.00")
    assert mc.evaluate(_ctx({"S1": Decimal("70"), "S2": Decimal("85")})).value == Decimal("100.00")

    # Principal Protected & Principal At Risk & Commodity Linked Note
    pp = PrincipalProtectedPayoff(
        payoff_id="st.pp",
        currency="USD",
        notional=Decimal("1000"),
        underlying_key="S",
        initial_level=Decimal("100"),
        protection_floor=Decimal("1"),
        participation_rate=Decimal("0.80"),
        upside_cap_return=Decimal("0.20"),
    )
    assert pp.evaluate(_ctx({"S": Decimal("70")})).value == Decimal("1000")
    assert pp.evaluate(_ctx({"S": Decimal("150")})).value == Decimal("1200.00")

    par = PrincipalAtRiskPayoff(
        payoff_id="st.par",
        currency="USD",
        notional=Decimal("1000"),
        underlying_key="S",
        initial_level=Decimal("100"),
        protection_barrier=Decimal("80"),
        buffer_style=True,
        fixed_coupon_rate=Decimal("0.05"),
    )
    # S=70 -> buffer loss = (80-70)/100 = 0.10 => red 0.90 + 0.05 coupon = 950
    assert par.evaluate(_ctx({"S": Decimal("70")})).value == Decimal("950.00")

    cln = CommodityLinkedNotePayoff(payoff_id="st.cln", currency="USD", redemption_payoff=pp, coupon_payoff=mc)
    assert cln.evaluate(_ctx({"S": Decimal("150"), "S1": Decimal("70"), "S2": Decimal("85")})).value == Decimal("1300.00")

    # Dual Currency: base USD 100,000 + 2% coupon = 102,000 USD; if EURUSD < 1.10 convert to EUR at 1.10 (divide)
    dc = DualCurrencyPayoff(
        payoff_id="st.dc",
        currency="USD",
        alternate_currency="EUR",
        notional=Decimal("100000"),
        fx_rate_key="EURUSD",
        conversion_strike=Decimal("1.10"),
        coupon_rate=Decimal("0.02"),
        convert_when_below=True,
        multiply_on_conversion=False,
    )
    r_usd = dc.evaluate(_ctx({"EURUSD": Decimal("1.15")}))
    assert r_usd.currency == "USD" and r_usd.value == Decimal("102000.00")
    r_eur = dc.evaluate(_ctx({"EURUSD": Decimal("1.05")}))
    assert r_eur.currency == "EUR" and r_eur.value == Decimal("102000") / Decimal("1.10")

    # Multi-asset worst-of: Asset A=1.10, Asset B=0.60 (< 0.70 barrier) => 0.60 + 0.08 coupon = 680
    ma = MultiAssetStructuredPayoff(
        payoff_id="st.ma",
        currency="USD",
        notional=Decimal("1000"),
        selection_mode=MultiAssetSelectionMode.WORST_OF,
        protection_barrier_ratio=Decimal("0.70"),
        coupon_rate=Decimal("0.08"),
        assets=(
            MultiAssetLegSpec(asset_id="OIL", price_key="P_OIL", initial_level=Decimal("100")),
            MultiAssetLegSpec(asset_id="GAS", price_key="P_GAS", initial_level=Decimal("10")),
        ),
    )
    assert ma.evaluate(_ctx({"P_OIL": Decimal("110"), "P_GAS": Decimal("6")})).value == Decimal("680.00")

    # Reverse Convertible (cash & physical conversion)
    rc_phys = ReverseConvertiblePayoff(
        payoff_id="st.rc",
        currency="USD",
        notional=Decimal("10000"),
        underlying_key="S",
        strike_price=Decimal("100"),
        coupon_rate=Decimal("0.10"),
        physical_conversion=True,
    )
    r_rc = rc_phys.evaluate(_ctx({"S": Decimal("80")}))
    assert r_rc.outcome_type is PayoffOutcomeType.COMPOSITE
    assert r_rc.value == Decimal("1000.00")  # Coupon cash
    assert r_rc.quantity == Decimal("100")  # 10,000 / 100 units delivered

    # Step-Up & Step-Down monotonicity validation
    su = StepUpPayoff(
        payoff_id="st.su",
        currency="USD",
        notional=Decimal("1000"),
        periods=(StepPeriodSpec(period_id="Y1", level=Decimal("0.03")), StepPeriodSpec(period_id="Y2", level=Decimal("0.05"))),
    )
    assert su.evaluate(_ctx({})).value == Decimal("80.00")
    with pytest.raises(ValueError, match="non-decreasing"):
        StepUpPayoff(
            payoff_id="st.su.bad",
            currency="USD",
            periods=(StepPeriodSpec(period_id="Y1", level=Decimal("0.05")), StepPeriodSpec(period_id="Y2", level=Decimal("0.03"))),
        )
    sd = StepDownPayoff(
        payoff_id="st.sd",
        currency="USD",
        notional=Decimal("1000"),
        periods=(StepPeriodSpec(period_id="Y1", level=Decimal("0.05")), StepPeriodSpec(period_id="Y2", level=Decimal("0.03"))),
    )
    assert sd.evaluate(_ctx({})).value == Decimal("80.00")

    # Ratchet high-water-mark lock-in: S1=125 (+25% -> locks 20% milestone), S2=90 (-10%) => floor stays 20% -> 1200
    rat = RatchetPayoff(
        payoff_id="st.ratchet",
        currency="USD",
        notional=Decimal("1000"),
        observation_keys=("S1", "S2"),
        initial_level=Decimal("100"),
        lock_in_steps=(Decimal("0.10"), Decimal("0.20"), Decimal("0.30")),
    )
    assert rat.evaluate(_ctx({"S1": Decimal("125"), "S2": Decimal("90")})).value == Decimal("1200.00")

    # Structured Physical Supply: collar [70, 90] with 50% upside sharing above 90
    # Bench = 110 => eff_px = 90 + (110-90)*0.50 = 100 * 500 t = 50,000 USD
    sup = StructuredSupplyPayoff(
        payoff_id="st.supply",
        currency="USD",
        commodity_unit="t",
        delivered_quantity_key="Q",
        benchmark_price_key="P",
        price_floor=Decimal("70"),
        price_cap=Decimal("90"),
        upside_sharing_fraction=Decimal("0.50"),
    )
    assert sup.evaluate(_ctx({"Q": Decimal("500"), "P": Decimal("110")})).value == Decimal("50000.00")
    assert validate_structured_payoff(sup).is_valid
