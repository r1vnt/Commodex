"""Synthetic path dependent payoff tests."""
from __future__ import annotations
import importlib
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
import pytest
from commodex.instruments.payoffs.conditional.comparison import ComparisonOperator
from commodex.instruments.payoffs.context import PayoffContext
from commodex.instruments.payoffs.enums import EvaluationMode, EvaluationStatus
from commodex.instruments.payoffs.path_dependent import (
    CrossingDirection,
    CrossingPayoff,
    CumulativePathPayoff,
    ExtremaKind,
    OccupationTimePayoff,
    PathCompletenessPolicy,
    PathObservationRequirement,
    ResettingPathPayoff,
    RollingAveragePayoff,
    RunningAveragePayoff,
    RunningExtremaPayoff,
    SequencePathPayoff,
    SequenceStepPredicate,
    check_path_requirements,
    compute_occupation,
    compute_running_average,
    compute_running_extrema,
    continue_path_from_history,
    detect_threshold_crossings,
    evaluate_partial_path,
    validate_path_dependent_payoff,
)


_UTC = timezone.utc


_T0 = datetime(2026, 6, 1, 16, 0, tzinfo=_UTC)


_T1 = datetime(2026, 6, 2, 16, 0, tzinfo=_UTC)


_T2 = datetime(2026, 6, 3, 16, 0, tzinfo=_UTC)


def _ctx(obs: dict[str, Any]) -> PayoffContext:
    return PayoffContext(
        evaluation_mode=EvaluationMode.SCENARIO,
        effective_at=_T0,
        knowledge_time=_T0,
        hypothetical_observations=obs,
    )


_MODULE_LIST = (
    *(
        f"commodex.instruments.payoffs.path_dependent.{m}" if m != "__init__" else "commodex.instruments.payoffs.path_dependent"
        for m in (
            "__init__",
            "base",
            "path_requirements",
            "extrema",
            "cumulative",
            "running_average",
            "rolling_average",
            "crossing",
            "occupation",
            "sequence",
            "reset",
            "historical_state",
            "partial_path",
            "continuation",
            "validation",
        )
    ),
    *(
        f"commodex.instruments.payoffs.state_dependent.{m}" if m != "__init__" else "commodex.instruments.payoffs.state_dependent"
        for m in (
            "__init__",
            "base",
            "state",
            "state_variables",
            "transitions",
            "accumulation",
            "depletion",
            "exercise_history",
            "inventory_state",
            "target_state",
            "termination_state",
            "replay",
            "validation",
        )
    ),
    *(
        f"commodex.instruments.payoffs.settlement.{m}" if m != "__init__" else "commodex.instruments.payoffs.settlement"
        for m in (
            "__init__",
            "types",
            "cash",
            "physical",
            "entitlement",
            "position_creation",
            "instrument_creation",
            "service",
            "hybrid",
            "conditional",
            "provisional",
            "residual",
            "rounding",
            "currency_conversion",
            "outcome_mapping",
            "validation",
        )
    ),
    *(
        f"commodex.instruments.payoffs.results.{m}" if m != "__init__" else "commodex.instruments.payoffs.results"
        for m in (
            "__init__",
            "base",
            "types",
            "scalar",
            "monetary",
            "quantity",
            "physical",
            "entitlement",
            "position",
            "service",
            "composite",
            "conditional",
            "partial",
            "unresolved",
            "scenario",
            "aggregation",
            "diagnostics",
            "validation",
        )
    ),
)


@pytest.mark.parametrize("mod_path", _MODULE_LIST)
def test_all_section_31_to_33_modules_importable(mod_path: str) -> None:
    assert importlib.import_module(mod_path) is not None


def test_path_extrema_cumulative_running_and_rolling_averages() -> None:
    path = [Decimal("100"), Decimal("120"), Decimal("90"), Decimal("110")]
    ctx = _ctx({"P": path})

    ext = compute_running_extrema(path)
    assert ext.running_max == Decimal("120") and ext.running_min == Decimal("90")
    assert ext.max_drawdown == Decimal("30") and ext.max_runup == Decimal("20")

    ext_p = RunningExtremaPayoff(
        payoff_id="dd_payoff", path_key="P", extrema_kind=ExtremaKind.MAX_DRAWDOWN, currency="USD", quantity=Decimal("10")
    )
    assert ext_p.evaluate(ctx).value == Decimal("300")

    cum_p = CumulativePathPayoff(
        payoff_id="cum_p", path_key="P", currency="USD", strike=Decimal("400"), multiplier=Decimal("5"), cap=Decimal("150")
    )
    assert cum_p.evaluate(ctx).value == Decimal("100")  # (420 - 400) * 5 = 100

    w_avg = compute_running_average([Decimal("10"), Decimal("20")], weights=[Decimal("1"), Decimal("3")])
    assert w_avg.final_average == Decimal("17.5")

    run_p = RunningAveragePayoff(payoff_id="run_avg", path_key="P", currency="USD", strike=Decimal("100"), is_option=True, quantity=Decimal("20"))
    assert run_p.evaluate(ctx).value == Decimal("100")  # mean 105 - 100 = 5 * 20

    roll_p = RollingAveragePayoff(payoff_id="roll_avg", path_key="P", window_size=2, currency="USD", selection="max")
    # 2-step rolling averages: 110, 105, 100 -> max = 110
    assert roll_p.evaluate(ctx).value == Decimal("110")
    assert validate_path_dependent_payoff(roll_p).is_valid


def test_path_crossing_occupation_sequence_reset_and_continuation() -> None:
    path = [Decimal("75"), Decimal("85"), Decimal("82"), Decimal("78"), Decimal("92")]
    ctx = _ctx({"P": path})

    cross = detect_threshold_crossings(path, level=Decimal("80"), direction=CrossingDirection.UPWARD, strict_transition=True)
    assert cross.crossing_count == 2 and cross.first_crossing_index == 1  # 75->85 and 78->92

    cross_p = CrossingPayoff(
        payoff_id="cross_p", path_key="P", level=Decimal("80"), currency="USD", strict_transition=True, payout_per_crossing=Decimal("50")
    )
    assert cross_p.evaluate(ctx).value == Decimal("100")

    occ = compute_occupation(path, lower_bound=Decimal("78"), upper_bound=Decimal("85"))
    assert occ.occupied_steps == 3 and occ.max_consecutive_steps == 3
    occ_p = OccupationTimePayoff(
        payoff_id="occ_p", path_key="P", currency="USD", lower_bound=Decimal("78"), upper_bound=Decimal("85"), notional=Decimal("1000")
    )
    assert occ_p.evaluate(ctx).value == Decimal("600")  # 3/5 * 1000

    seq_p = SequencePathPayoff(
        payoff_id="seq_p",
        path_key="P",
        currency="USD",
        predicates=(
            SequenceStepPredicate(step_label="spike", operator=ComparisonOperator.GE, threshold=Decimal("85")),
            SequenceStepPredicate(step_label="dip", operator=ComparisonOperator.LE, threshold=Decimal("78")),
            SequenceStepPredicate(step_label="breakout", operator=ComparisonOperator.GE, threshold=Decimal("90")),
        ),
        payout_if_matched=Decimal("250"),
    )
    assert seq_p.evaluate(ctx).value == Decimal("250")

    reset_p = ResettingPathPayoff(
        payoff_id="cliquet_p",
        path_key="P",
        currency="USD",
        notional=Decimal("10"),
        local_floor=Decimal("0"),
        local_cap=Decimal("8"),
        global_cap=Decimal("15"),
    )
    # Changes: +10->cap 8, -3->floor 0, -4->floor 0, +14->cap 8 -> sum 16 -> global cap 15 -> 150
    assert reset_p.evaluate(ctx).value == Decimal("150")

    # Partial path & continuation (strictly preserves realised history separation!)
    req = PathObservationRequirement(requirement_id="R1", path_key="P", expected_length=10, completeness_policy=PathCompletenessPolicy.STRICT_COMPLETE)
    chk = check_path_requirements(req, ctx)
    assert not chk.is_satisfied and chk.remaining_observations == 5

    part = evaluate_partial_path(ctx, "P", expected_length=10, as_of=_T1, is_realised=True)
    assert part.status is EvaluationStatus.PARTIAL and part.remaining_count == 5
    assert part.historical_state is not None and part.historical_state.is_realised

    cont = continue_path_from_history(
        part.historical_state,
        [Decimal("100"), Decimal("105")],
        as_of=_T2,
        continuation_mode=EvaluationMode.SIMULATED,
    )
    assert part.historical_state.observation_count == 5  # Prior realised history unmutated!
    assert cont.continued_state.observation_count == 7
    assert cont.continued_state.running_max == Decimal("105")
    assert cont.contains_hypothetical_data and not cont.continued_state.is_realised
