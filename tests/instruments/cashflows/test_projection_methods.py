"""Tests for the per-method projection modules and their reporting helpers."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.cashflows import (
    CashFlowStatus,
    CashFlowType,
    ConditionalAmount,
    FormulaAmount,
    KnownAmount,
    PartialAmount,
    PartyReference,
    ProjectedAmount,
    ScenarioAmount,
    UnresolvedAmount,
)
from commodex.instruments.cashflows.projection import (
    CashFlowProjectionEngine,
    FutureCashFlowSpec,
    ProjectionAssumptions,
    ProjectionMethod,
    ProjectionMissingDataPolicy,
    ScenarioDefinition,
    SpecContext,
    build_future_swap_spec,
    compare_scenarios,
    handle_missing_inputs,
    missing_inputs_report,
    partial_progress,
    project_conditional,
    project_deterministic,
    project_from_inputs,
    project_partial,
    project_symbolic,
    resolve_condition,
    scenario_assumptions,
    scenario_range,
)

PAYER = PartyReference(party_id="A", role="payer")
RECEIVER = PartyReference(party_id="B", role="receiver")
TS = datetime(2026, 7, 15, 16, 0, tzinfo=timezone.utc)


def _spec(method: ProjectionMethod, cid: str = "CF-1", **kw) -> FutureCashFlowSpec:
    base = dict(
        cashflow_id=cid, instrument_id="I-1", cashflow_type=CashFlowType.SWAP_SETTLEMENT, currency="USD",
        nominal_payer=PAYER, nominal_receiver=RECEIVER, payment_date=date(2026, 9, 1), method=method,
    )
    base.update(kw)
    return FutureCashFlowSpec(**base)


def _assumptions(**kw) -> ProjectionAssumptions:
    return ProjectionAssumptions(market_observation_timestamp=TS, evaluation_timestamp=TS, **kw)


def _ctx(spec: FutureCashFlowSpec, assumptions: ProjectionAssumptions | None = None) -> SpecContext:
    return SpecContext.build(spec, assumptions or _assumptions())


def _evaluator(inputs):
    return (inputs["px"] - Decimal("80")) * Decimal("100")


class TestDeterministic:
    def test_known_amount_stays_a_determined_obligation(self) -> None:
        item = project_deterministic(_ctx(_spec(ProjectionMethod.DETERMINISTIC, deterministic_amount=Decimal("500"))))
        assert item.is_determined_obligation
        assert isinstance(item.cashflow.amount, KnownAmount)
        assert item.cashflow.status is CashFlowStatus.SCHEDULED

    def test_assumed_fx_conversion_turns_it_into_a_projection(self) -> None:
        spec = _spec(ProjectionMethod.DETERMINISTIC, deterministic_amount=Decimal("500"), target_settlement_currency="EUR")
        item = project_deterministic(_ctx(spec, _assumptions(fx_assumptions={"USD/EUR": Decimal("0.9")})))
        assert not item.is_determined_obligation
        assert isinstance(item.cashflow.amount, ProjectedAmount)
        assert item.cashflow.amount.value == Decimal("450.0")
        assert item.used_assumption_keys == ("USD/EUR",)

    def test_negative_input_based_result_swaps_payer(self) -> None:
        spec = _spec(ProjectionMethod.INPUT_BASED, required_input_keys=("px",), evaluator=_evaluator)
        item = project_from_inputs(_ctx(spec, _assumptions(forward_prices={"px": Decimal("75")})))
        assert item.cashflow.payer == RECEIVER
        assert item.cashflow.amount.value == Decimal("500")


class TestConditional:
    @pytest.mark.parametrize(
        ("key", "expected"),
        [("ex_true", True), ("ex_zero", False), ("ex_pos", True), ("dl_map", True), ("dl_no", False), ("nope", None)],
    )
    def test_resolve_condition(self, key: str, expected: bool | None) -> None:
        a = _assumptions(
            exercise_assumptions={"ex_true": True, "ex_zero": Decimal("0"), "ex_pos": Decimal("2")},
            delivery_assumptions={"dl_map": {"confirmed": True}, "dl_no": False},
        )
        assert resolve_condition(key, a) is expected

    def test_unknown_condition_gives_conditional_amount_with_projected_true_branch(self) -> None:
        spec = _spec(ProjectionMethod.CONDITIONAL, condition_key="call", required_input_keys=("px",), evaluator=_evaluator)
        item = project_conditional(_ctx(spec, _assumptions(forward_prices={"px": Decimal("90")})))
        amt = item.cashflow.amount
        assert isinstance(amt, ConditionalAmount)
        assert amt.if_true_amount.value == Decimal("1000")
        assert item.missing_input_keys == ("call",)

    def test_condition_assumed_false_projects_zero(self) -> None:
        spec = _spec(ProjectionMethod.CONDITIONAL, condition_key="call", deterministic_amount=Decimal("10"))
        item = project_conditional(_ctx(spec, _assumptions(exercise_assumptions={"call": False})))
        assert item.cashflow.amount.value == Decimal("0")
        assert item.used_assumption_keys == ("call",)


class TestPartialAndUnresolved:
    def test_partial_amount_and_progress(self) -> None:
        spec = _spec(
            ProjectionMethod.PARTIAL, realised_known_amount=Decimal("12"),
            resolved_component_ids=("d1", "d2", "d3"), unresolved_component_ids=("d4",),
        )
        item = project_partial(_ctx(spec))
        assert isinstance(item.cashflow.amount, PartialAmount)
        assert item.missing_input_keys == ("remaining_unresolved_components",)
        (progress,) = partial_progress([item.cashflow])
        assert progress.total_components == 4
        assert progress.completion_ratio == Decimal("0.75")

    def test_partial_progress_ignores_other_amounts_and_rejects_non_cashflows(self) -> None:
        det = project_deterministic(_ctx(_spec(ProjectionMethod.DETERMINISTIC, deterministic_amount=Decimal("1"))))
        assert partial_progress([det.cashflow]) == ()
        with pytest.raises(TypeError):
            partial_progress(["not a cashflow"])

    def test_symbolic_keeps_formula_and_outstanding_inputs(self) -> None:
        item = project_symbolic(_ctx(_spec(ProjectionMethod.SYMBOLIC, required_input_keys=("px",))))
        assert isinstance(item.cashflow.amount, FormulaAmount)
        assert item.cashflow.amount.formula == "symbolic:CF-1"
        assert item.missing_input_keys == ("px",)

    @pytest.mark.parametrize(
        ("policy", "amount_type"),
        [(ProjectionMissingDataPolicy.MARK_UNRESOLVED, UnresolvedAmount),
         (ProjectionMissingDataPolicy.EMIT_SYMBOLIC, FormulaAmount)],
    )
    def test_missing_policy_amounts(self, policy, amount_type) -> None:
        ctx = _ctx(_spec(ProjectionMethod.INPUT_BASED), _assumptions(missing_data_policy=policy))
        assert isinstance(handle_missing_inputs(ctx, ("px",)).cashflow.amount, amount_type)

    def test_missing_policy_skip_and_error(self) -> None:
        spec = _spec(ProjectionMethod.INPUT_BASED)
        assert handle_missing_inputs(
            _ctx(spec, _assumptions(missing_data_policy=ProjectionMissingDataPolicy.SKIP)), ("px",)) is None
        with pytest.raises(ValueError, match="CF-1: px"):
            handle_missing_inputs(_ctx(spec, _assumptions(missing_data_policy=ProjectionMissingDataPolicy.ERROR)), ("px",))

    def test_missing_inputs_report_ranks_by_blocking_count(self) -> None:
        specs = [
            _spec(ProjectionMethod.INPUT_BASED, "CF-1", required_input_keys=("px", "fx"), evaluator=_evaluator),
            _spec(ProjectionMethod.INPUT_BASED, "CF-2", required_input_keys=("px",), evaluator=_evaluator),
            _spec(ProjectionMethod.DETERMINISTIC, "CF-3", deterministic_amount=Decimal("1")),
        ]
        result = CashFlowProjectionEngine().project(specs, _assumptions())
        report = missing_inputs_report(result)
        assert list(report) == ["px", "fx"]
        assert report["px"].blocking_count == 2
        assert missing_inputs_report(result.items) == report


class TestScenarios:
    def _set(self):
        spec = build_future_swap_spec(
            cashflow_id="SW", instrument_id="I", currency="USD", fixed_payer=RECEIVER, floating_payer=PAYER,
            payment_date=date(2026, 10, 1), fixed_price="80", volume="100", floating_price_key="px",
        )
        scenarios = [
            ScenarioDefinition(scenario_id="BASE", scenario_name="Base", assumptions=_assumptions(forward_prices={"px": Decimal("82")})),
            ScenarioDefinition(scenario_id="LOW", scenario_name="Low", assumptions=_assumptions(forward_prices={"px": Decimal("78")})),
            ScenarioDefinition(scenario_id="HIGH", scenario_name="High", assumptions=_assumptions(forward_prices={"px": Decimal("85")})),
        ]
        return CashFlowProjectionEngine().project_scenarios([spec], scenarios, perspective_party=RECEIVER)

    def test_scenario_assumptions_bind_id_and_scenario_amounts(self) -> None:
        sc = ScenarioDefinition(scenario_id="S", scenario_name="Stress", assumptions=_assumptions())
        bound = scenario_assumptions(sc)
        assert (bound.scenario_id, bound.scenario_name) == ("S", "Stress")
        assert scenario_assumptions(ScenarioDefinition(scenario_id="S", scenario_name=None, assumptions=bound)) is bound
        item = self._set().by_scenario("HIGH").result.items[0]
        assert isinstance(item.cashflow.amount, ScenarioAmount)

    def test_compare_against_base(self) -> None:
        comparison = compare_scenarios(self._set(), "BASE")
        assert set(comparison) == {"LOW", "HIGH"}
        (low,) = comparison["LOW"]
        assert low.base_total == Decimal("200")
        assert low.total == Decimal("-200")
        assert low.difference == Decimal("-400")
        with pytest.raises(Exception):
            compare_scenarios(self._set(), "MISSING")

    def test_range_names_extreme_scenarios(self) -> None:
        (rng,) = scenario_range(self._set()).values()
        assert (rng.low, rng.low_scenario_ids) == (Decimal("-200"), ("LOW",))
        assert (rng.high, rng.high_scenario_ids) == (Decimal("500"), ("HIGH",))
        assert rng.spread == Decimal("700")
