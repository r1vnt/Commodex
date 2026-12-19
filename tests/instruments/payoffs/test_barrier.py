"""Comprehensive unit tests for Section 11 — Barrier Commodity Payoffs."""

from __future__ import annotations

import importlib
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.payoffs.barrier import (
    BarrierAction,
    BarrierDirection,
    BarrierObservation,
    BarrierStep,
    BarrierTriggerRule,
    BarrierTriggerStatus,
    CumulativeParisianBarrierPayoff,
    DoubleBarrierPayoff,
    DownAndInPayoff,
    DownAndOutPayoff,
    ExternalBarrierEvent,
    MultiAssetBarrierCombinator,
    MultiAssetBarrierPayoff,
    ParisianBarrierPayoff,
    RebateSpec,
    RebateTiming,
    SoftBarrierPayoff,
    StepBarrierPayoff,
    UpAndInPayoff,
    UpAndOutPayoff,
    WindowBarrierPayoff,
    validate_barrier_payoff,
)
from commodex.instruments.payoffs.context import create_realised_context
from commodex.instruments.payoffs.enums import (
    BoundaryTreatment,
    EvaluationStatus,
    ObservationTreatment,
)
from commodex.instruments.payoffs.types import PayoffState
from commodex.instruments.payoffs.vanilla import CallPayoff, PutPayoff

ALL_19_SUBMODULES = (
    "base",
    "knock_in",
    "knock_out",
    "up_and_in",
    "up_and_out",
    "down_and_in",
    "down_and_out",
    "double_barrier",
    "window_barrier",
    "step_barrier",
    "discrete",
    "continuous",
    "parisian",
    "cumulative_parisian",
    "soft_barrier",
    "multi_asset",
    "rebates",
    "trigger_state",
    "validation",
)


def test_all_20_barrier_modules_importable() -> None:
    root = importlib.import_module("commodex.instruments.payoffs.barrier")
    assert root is not None
    for name in ALL_19_SUBMODULES:
        mod = importlib.import_module(f"commodex.instruments.payoffs.barrier.{name}")
        assert mod is not None


def _sample_call() -> CallPayoff:
    return CallPayoff(
        payoff_id="wti-call-75",
        reference_price_key="S_T",
        strike_price=Decimal("75"),
        quantity=Decimal("1000"),
        currency="USD",
    )


# ---------------------------------------------------------------------------
# 11.2 Worked Example, Inclusive/Exclusive Crossings, Down Barriers & Rebates
# ---------------------------------------------------------------------------


def test_section_11_2_worked_example_rebates_and_boundary_semantics() -> None:
    call = _sample_call()

    # Up-and-out call: K=75, B=90, S_T=89, Q=1000 -> gross vanilla = $14,000
    uao = UpAndOutPayoff(
        payoff_id="uao-90",
        underlying_payoff=call,
        currency="USD",
        path_key="path",
        barrier_level=Decimal("90"),
        boundary=BoundaryTreatment.INCLUSIVE,
    )
    # Crossed (hits 90 inclusively) -> $0
    r_ko = uao.evaluate({"S_T": Decimal("89"), "path": [Decimal("82"), Decimal("90"), Decimal("89")]})
    assert r_ko.status is EvaluationStatus.COMPLETE and r_ko.value == Decimal("0")
    assert r_ko.resulting_state is not None and r_ko.resulting_state.barrier_triggered is True

    # Not crossed -> $14,000
    r_ok = uao.evaluate({"S_T": Decimal("89"), "path": [Decimal("82"), Decimal("88"), Decimal("89")]})
    assert r_ok.status is EvaluationStatus.COMPLETE and r_ok.value == Decimal("14000")

    # Exclusive (STRICT) boundary at exact 90 does NOT trigger!
    uao_strict = UpAndOutPayoff(
        payoff_id="uao-90-strict",
        underlying_payoff=call,
        currency="USD",
        path_key="path",
        barrier_level=Decimal("90"),
        boundary=BoundaryTreatment.STRICT,
    )
    assert uao_strict.evaluate({"S_T": Decimal("89"), "path": [Decimal("82"), Decimal("90"), Decimal("89")]}).value == Decimal("14000")

    # Up-and-in with rebate payable at expiry if never knocked in
    uai = UpAndInPayoff(
        payoff_id="uai-90",
        underlying_payoff=call,
        currency="USD",
        path_key="path",
        barrier_level=Decimal("90"),
        rebate=RebateSpec(amount=Decimal("2500"), currency="USD", timing=RebateTiming.AT_EXPIRY),
    )
    assert uai.evaluate({"S_T": Decimal("89"), "path": [Decimal("82"), Decimal("91"), Decimal("89")]}).value == Decimal("14000")
    assert uai.evaluate({"S_T": Decimal("89"), "path": [Decimal("82"), Decimal("88"), Decimal("89")]}).value == Decimal("2500")

    # Down-and-out with AT_HIT rebate & Down-and-in
    put = PutPayoff(payoff_id="put-80", reference_price_key="S_T", strike_price=Decimal("80"), quantity=Decimal("100"), currency="USD")
    dao = DownAndOutPayoff(
        payoff_id="dao-65",
        underlying_payoff=put,
        currency="USD",
        path_key="path",
        barrier_level=Decimal("65"),
        rebate=RebateSpec(amount=Decimal("500"), currency="USD", timing=RebateTiming.AT_HIT),
    )
    r_dao = dao.evaluate({"S_T": Decimal("70"), "path": [Decimal("75"), Decimal("64"), Decimal("70")]})
    assert r_dao.value == Decimal("500")
    assert "rebate_timing=at_hit" in r_dao.diagnostics

    dai = DownAndInPayoff(
        payoff_id="dai-65",
        underlying_payoff=put,
        currency="USD",
        path_key="path",
        barrier_level=Decimal("65"),
    )
    assert dai.evaluate({"S_T": Decimal("70"), "path": [Decimal("75"), Decimal("64"), Decimal("70")]}).value == Decimal("1000")


# ---------------------------------------------------------------------------
# 11.3 Continuous Monitoring Indeterminacy, Prior State, External Events & Partial Paths
# ---------------------------------------------------------------------------


def test_section_11_3_continuous_indeterminacy_prior_state_external_event_and_partial_path() -> None:
    call = _sample_call()
    cont_uao = UpAndOutPayoff(
        payoff_id="uao-cont",
        underlying_payoff=call,
        currency="USD",
        path_key="path",
        barrier_level=Decimal("90"),
        monitoring=ObservationTreatment.CONTINUOUS,
        external_event_key="barrier_evt",
    )

    # Sparse observations WITHOUT breach and WITHOUT continuous coverage attestation -> MUST be UNRESOLVED (INDETERMINATE)!
    sparse_res = cont_uao.evaluate({"S_T": Decimal("89"), "path": [Decimal("82"), Decimal("88"), Decimal("89")]})
    assert sparse_res.status is EvaluationStatus.UNRESOLVED
    assert sparse_res.value is None
    assert cont_uao.evaluate_trigger({"path": [Decimal("82"), Decimal("88"), Decimal("89")]}).status is BarrierTriggerStatus.INDETERMINATE

    # Observed breach in path proves trigger even under continuous monitoring -> knocks out to $0
    assert cont_uao.evaluate({"S_T": Decimal("89"), "path": [Decimal("82"), Decimal("92"), Decimal("89")]}).value == Decimal("0")

    # Confirmed external barrier event (not triggered) resolves cleanly to $14,000!
    now = datetime(2026, 12, 18, 16, 0, tzinfo=timezone.utc)
    evt_ok = ExternalBarrierEvent(event_id="ev-1", barrier_id="uao-cont", triggered=False, is_confirmed=True)
    assert cont_uao.evaluate({"S_T": Decimal("89"), "barrier_evt": evt_ok}).value == Decimal("14000")

    # Previously triggered barrier state in PayoffContext locks barrier to TRIGGERED!
    ctx_prior = create_realised_context(
        effective_at=now,
        knowledge_time=now,
        realised_observations={"S_T": Decimal("89"), "path": [Decimal("82"), Decimal("85")]},
        contractual_state=PayoffState(state_id="st-1", as_of=now, barrier_triggered=True),
    )
    assert cont_uao.evaluate(ctx_prior).value == Decimal("0")

    # Discrete partial path (monitoring_complete=False): unbreached -> UNRESOLVED; breached -> $0 immediately
    disc_uao = UpAndOutPayoff(
        payoff_id="uao-disc",
        underlying_payoff=call,
        currency="USD",
        path_key="path",
        barrier_level=Decimal("90"),
    )
    assert disc_uao.evaluate({"S_T": Decimal("89"), "path": [Decimal("82"), Decimal("88")], "monitoring_complete": False}).status is EvaluationStatus.UNRESOLVED
    assert disc_uao.evaluate({"S_T": Decimal("89"), "path": [Decimal("82"), Decimal("91")], "monitoring_complete": False}).value == Decimal("0")


# ---------------------------------------------------------------------------
# 11.1 Double, Window, Step, Parisian, Cumulative Parisian, Soft, Multi-Asset & Validation
# ---------------------------------------------------------------------------


def test_double_window_step_parisian_soft_multi_asset_and_validation() -> None:
    call = _sample_call()

    # Double barrier knock-out [70, 95]
    dbl = DoubleBarrierPayoff(
        payoff_id="dbl-ko",
        underlying_payoff=call,
        currency="USD",
        action=BarrierAction.KNOCK_OUT,
        path_key="path",
        lower_barrier=Decimal("70"),
        upper_barrier=Decimal("95"),
    )
    assert dbl.evaluate({"S_T": Decimal("89"), "path": [Decimal("80"), Decimal("69"), Decimal("89")]}).value == Decimal("0")
    assert dbl.evaluate({"S_T": Decimal("89"), "path": [Decimal("80"), Decimal("92"), Decimal("89")]}).value == Decimal("14000")

    # Window barrier: breach on Jun 1 is BEFORE [Jun 10, Jun 20] window -> ignored!
    win = WindowBarrierPayoff(
        payoff_id="win-ko",
        underlying_payoff=call,
        currency="USD",
        action=BarrierAction.KNOCK_OUT,
        path_key="path",
        barrier_level=Decimal("90"),
        window_start=date(2026, 6, 10),
        window_end=date(2026, 6, 20),
    )
    path_outside = [
        BarrierObservation(value=Decimal("95"), observation_date=date(2026, 6, 1)),
        BarrierObservation(value=Decimal("88"), observation_date=date(2026, 6, 15)),
    ]
    assert win.evaluate({"S_T": Decimal("89"), "path": path_outside}).value == Decimal("14000")
    path_inside = [
        BarrierObservation(value=Decimal("85"), observation_date=date(2026, 6, 1)),
        BarrierObservation(value=Decimal("92"), observation_date=date(2026, 6, 15)),
    ]
    assert win.evaluate({"S_T": Decimal("89"), "path": path_inside}).value == Decimal("0")

    # Step barrier: level 95 in June, drops to 90 in July
    step = StepBarrierPayoff(
        payoff_id="step-ko",
        underlying_payoff=call,
        currency="USD",
        action=BarrierAction.KNOCK_OUT,
        path_key="path",
        steps=(
            BarrierStep(effective_from=date(2026, 6, 1), effective_to=date(2026, 6, 30), barrier_level=Decimal("95")),
            BarrierStep(effective_from=date(2026, 7, 1), effective_to=date(2026, 7, 31), barrier_level=Decimal("90")),
        ),
    )
    # 92 in June survives (< 95); 92 in July knocks out (>= 90)
    assert step.evaluate({"S_T": Decimal("89"), "path": [BarrierObservation(Decimal("92"), observation_date=date(2026, 6, 15))]}).value == Decimal("14000")
    assert step.evaluate({"S_T": Decimal("89"), "path": [BarrierObservation(Decimal("92"), observation_date=date(2026, 7, 15))]}).value == Decimal("0")

    # Parisian (consecutive 72h = 3 days) vs Cumulative Parisian (total 72h = 3 days)
    # Path: 2 days above 90, 1 day below, 2 days above -> max consecutive = 48h, cumulative = 96h
    excursion_path = [Decimal("91"), Decimal("92"), Decimal("85"), Decimal("91"), Decimal("93")]
    par = ParisianBarrierPayoff(
        payoff_id="par-ko",
        underlying_payoff=call,
        currency="USD",
        action=BarrierAction.KNOCK_OUT,
        path_key="path",
        barrier_level=Decimal("90"),
        required_duration_hours=Decimal("72"),
        default_step_hours=Decimal("24"),
    )
    cum_par = CumulativeParisianBarrierPayoff(
        payoff_id="cum-par-ko",
        underlying_payoff=call,
        currency="USD",
        action=BarrierAction.KNOCK_OUT,
        path_key="path",
        barrier_level=Decimal("90"),
        required_duration_hours=Decimal("72"),
        default_step_hours=Decimal("24"),
    )
    assert par.evaluate({"S_T": Decimal("89"), "path": excursion_path}).value == Decimal("14000")  # NOT knocked out!
    assert cum_par.evaluate({"S_T": Decimal("89"), "path": excursion_path}).value == Decimal("0")  # Knocked out!

    # Soft barrier up-and-out over [90, 100] with $2000 rebate
    soft = SoftBarrierPayoff(
        payoff_id="soft-uao",
        underlying_payoff=call,
        currency="USD",
        action=BarrierAction.KNOCK_OUT,
        path_key="path",
        barrier_low=Decimal("90"),
        barrier_high=Decimal("100"),
        rebate=RebateSpec(amount=Decimal("2000"), currency="USD"),
    )
    # max=95 -> 50% breached -> 0.5 * 14000 + 0.5 * 2000 = 8000 USD
    assert soft.evaluate({"S_T": Decimal("89"), "path": [Decimal("85"), Decimal("95"), Decimal("89")]}).value == Decimal("8000")
    assert soft.evaluate({"S_T": Decimal("89"), "path": [Decimal("85"), Decimal("88"), Decimal("89")]}).value == Decimal("14000")
    assert soft.evaluate({"S_T": Decimal("89"), "path": [Decimal("85"), Decimal("102"), Decimal("89")]}).value == Decimal("2000")

    # Multi-asset barrier (ANY rule triggers knock-out)
    multi = MultiAssetBarrierPayoff(
        payoff_id="multi-ko",
        underlying_payoff=call,
        currency="USD",
        action=BarrierAction.KNOCK_OUT,
        combinator=MultiAssetBarrierCombinator.ANY,
        rules=(
            BarrierTriggerRule(rule_id="brent", path_key="brent_path", barrier_level=Decimal("100"), direction=BarrierDirection.UP),
            BarrierTriggerRule(rule_id="ttf", path_key="ttf_path", barrier_level=Decimal("50"), direction=BarrierDirection.UP),
        ),
    )
    assert multi.evaluate({"S_T": Decimal("89"), "brent_path": [Decimal("85")], "ttf_path": [Decimal("55")]}).value == Decimal("0")
    assert multi.evaluate({"S_T": Decimal("89"), "brent_path": [Decimal("85")], "ttf_path": [Decimal("40")]}).value == Decimal("14000")

    # Validation check (passes valid, catches rebate currency mismatch)
    assert validate_barrier_payoff(soft, raise_on_error=True).is_valid
    bad_reb = UpAndOutPayoff(
        payoff_id="bad-reb-ccy",
        underlying_payoff=call,
        currency="USD",
        path_key="path",
        barrier_level=Decimal("90"),
        rebate=RebateSpec(amount=Decimal("1000"), currency="EUR"),
    )
    rep = validate_barrier_payoff(bad_reb)
    assert not rep.is_valid and rep.issues[0].code == "REBATE_CURRENCY_MISMATCH"
