from datetime import date, datetime, timezone
from decimal import Decimal as D

import pytest

from commodex.instruments.payoffs.base import BasePayoff
from commodex.instruments.payoffs.composition import (
    accumulate_payoff, add_payoff, cap_payoff, compose_payoffs, conditional_payoff,
    flatten_composition, floor_payoff, get_component_payoffs, get_composition_dependencies,
    map_payoff, nest_payoff, piecewise_payoff, reverse_payoff, round_payoff,
    scale_payoff, sequence_payoffs, subtract_payoff, validate_composition,
)
from commodex.instruments.payoffs.conditional.comparison import ComparisonCondition
from commodex.instruments.payoffs.evaluation import PayoffEvaluator, evaluate_composite
from commodex.instruments.payoffs.evaluation.composite import evaluate_composite as evaluate_backend
from commodex.instruments.payoffs.expressions.path import PathMaximum
from commodex.instruments.payoffs.linear.base import RoundingConfig
from commodex.instruments.payoffs.linear.fixed import FixedPayoff
from commodex.instruments.payoffs.strategies.base import BaseStrategyPayoff, StrategyLeg
from commodex.instruments.payoffs.types import PayoffResult, PayoffState


def cash(amount, currency="USD"):
    return FixedPayoff(payoff_id="cash", amount=D(amount), currency=currency)


def test_zero_total_keeps_both_payments():
    a = nest_payoff(cash(5), leg_id="fee", role="premium", settlement_date=date(2027, 1, 1),
                    settlement_reference="early", netting_allowed=False)
    b = nest_payoff(cash(5), leg_id="rebate", settlement_date=date(2027, 2, 1),
                    settlement_reference="late")
    tree = subtract_payoff(a, b)
    out = PayoffEvaluator().evaluate(tree, {})
    assert out.core_result.value == 0
    assert [x.amount for x in out.result.components] == [5, -5]
    assert [x.leg_id for x in out.result.components] == ["fee", "rebate"]
    assert [x.payment_timing_reference for x in out.result.components] == ["2027-01-01", "2027-02-01"]
    assert [x.settlement_event_reference for x in out.result.components] == ["early", "late"]
    assert out.core_result.paths == flatten_composition(tree)
    assert out.core_result.paths[0].terms[0].role == "premium"
    assert not out.core_result.paths[0].terms[0].netting_allowed
    assert len(evaluate_backend(tree, preserve_leg_components=False).result.components) == 2


def test_heterogeneous_outcomes():
    class Delivery(BasePayoff):
        def evaluate(self, context):
            return PayoffResult(payoff_id=self.payoff_id, status="complete",
                                outcome_type="quantity", quantity=D(20), unit="bbl")

    leg = Delivery(payoff_id="oil")
    out = evaluate_composite(compose_payoffs(cash(4), cash(5, "EUR"), scale_payoff(leg, -2)))
    assert out.core_result.value is None
    usd, eur, delivery = out.result.components
    assert (usd.currency, eur.currency) == ("USD", "EUR")
    assert (delivery.quantity, delivery.unit, delivery.direction) == (40, "bbl", "accept")
    with pytest.raises(ValueError):
        add_payoff(cash(4), cash(5, "EUR")).evaluate()


def test_stages_and_occurrences():
    p = cash("1.235")
    a = round_payoff(p, RoundingConfig(decimals=2))
    b = compose_payoffs([a, p], weights=[2, -1])
    assert b.evaluate().value == D("1.245")
    assert get_component_payoffs(b, recursive=True) == (p, p)
    assert [e.path for e in flatten_composition(b)] == [(0, 0, 0), (1, 0)]
    assert map_payoff(reverse_payoff(b), "abs").evaluate().value == D("1.245")
    capped = cap_payoff(b, 1).evaluate()
    assert capped.value == 1
    assert [c.value for c in capped.component_results] == [D("2.48"), D("-1.235")]
    assert floor_payoff(b, 2).evaluate().value == 2
    assert b.fingerprint() != reverse_payoff(b).fingerprint()


def test_selection_and_dependencies():
    condition = ComparisonCondition(operator="gt", left_key="level", right_value=D(0))
    missing = FixedPayoff(payoff_id="variable", amount_reference="fix", currency="USD")
    p = conditional_payoff(condition, cash(3), missing)
    assert p.evaluate({}).status == "unresolved"
    assert p.evaluate({"level": D(1)}).value == 3
    assert p.evaluate({"level": D(-1)}).value is None
    assert {d.target_reference for d in get_composition_dependencies(p)} == {"level", "fix"}
    assert len(flatten_composition(p)) == 2
    ordered = piecewise_payoff([(condition, cash(4)), (condition, cash(5))], cash(0))
    assert ordered.evaluate({"level": D(1)}).value == 4
    partial = compose_payoffs(cash(8), p).evaluate({})
    assert partial.status == "partial" and partial.value is None
    assert "level" in partial.unresolved_requirements


def test_sequential_state_and_stop():
    class Step(BasePayoff):
        def evaluate(self, context):
            before = context.get("state")
            total = (before.inventory_level if before else D(0)) + context["in"]
            state = PayoffState(state_id="store", as_of=datetime(2027, 1, 1, tzinfo=timezone.utc),
                                inventory_level=total)
            return PayoffResult(payoff_id=self.payoff_id, status="complete", value=total,
                                resulting_state=state)

    p = Step(payoff_id="step")
    context = {"in": D(1)}
    assert sequence_payoffs(p, p).evaluate(context).value == 3
    assert compose_payoffs(p, p).evaluate(context).value == 2
    assert accumulate_payoff(p, [context, {"in": D(4)}]).resulting_state.inventory_level == 5
    assert "state" not in context
    missing = FixedPayoff(payoff_id="missing", amount_reference="unknown", currency="USD")
    assert sequence_payoffs(missing, p).evaluate({}).status == "unresolved"


def test_path_dependency():
    path = PathMaximum("oil", expected_unit="USD")
    tree = scale_payoff(nest_payoff(path), 2)
    assert tree.evaluate({}).value is None
    assert tree.evaluate({"oil": [D(1), D(6), D(4)]}).value == 12
    edge, = get_composition_dependencies(tree)
    assert (edge.dependency_kind, edge.target_reference) == ("observation_path", "oil")


def test_invalid_composition():
    with pytest.raises(ValueError):
        compose_payoffs()
    with pytest.raises(ValueError):
        compose_payoffs(cash(2), weights=[1, 2])
    with pytest.raises(TypeError):
        compose_payoffs(cash(1), None)
    tree = compose_payoffs(cash(1))
    object.__setattr__(tree, "children", (tree,))
    with pytest.raises(ValueError, match="Circular"):
        validate_composition(tree)


def test_existing_strategy_keeps_signed_legs():
    strategy = BaseStrategyPayoff(
        payoff_id="collar", currency="USD", contract_multiplier=D(3), strategy_side="short",
        legs=(StrategyLeg(leg_id="a", role="premium", payoff=cash(5), lifecycle_reference="issue"),
              StrategyLeg(leg_id="b", role="expiry", payoff=cash(2), weight=D(-2))),
    )
    tree = compose_payoffs(strategy, cash(3))
    result = tree.evaluate({})
    assert result.value == strategy.evaluate({}).value + 3 == 0
    assert [r.value for r in result.component_results] == [-15, 12, 3]
    assert flatten_composition(tree)[0].terms[0].lifecycle_reference == "issue"


def test_typed_physical_quantity_keeps_location_and_commodity():
    from commodex.core.units.types import PhysicalQuantity

    class Shipment(BasePayoff):
        def evaluate(self, context):
            qty = PhysicalQuantity(D("2.5"), "kg", location="vault", commodity_id="silver")
            return PayoffResult(payoff_id=self.payoff_id, status="complete",
                                outcome_type="quantity", quantity=qty)

    out = evaluate_backend(scale_payoff(Shipment(payoff_id="metal"), -2))
    leg, = out.result.components
    assert (leg.quantity, leg.delivery_location, leg.commodity_reference) == (5, "vault", "silver")
    assert leg.direction == "accept"
