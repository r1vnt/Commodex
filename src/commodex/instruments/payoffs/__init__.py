"""Contractual payoff construction and evaluation over caller-supplied inputs."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from .context import PayoffContext
from .enums import EvaluationMode, EvaluationStatus
from .evaluation.engine import PayoffEvaluationEngine
from .evaluation.scenario import _as_scenario_context
from .evaluation.types import EvaluationBackendKind, EvaluationOptions
from .exceptions import PayoffDimensionError, PayoffQuantityError
from .expressions.arithmetic import PositivePart
from .expressions.aggregation import Sum
from .expressions.base import ExpressionNode
from .expressions.variables import ObservableValue
from .primitives.dimensional import are_units_compatible
from .primitives.types import _exact_decimal
from .references import PayoffReference
from .registry import PayoffRegistry
from .results.base import PayoffResult
from .types import PayoffDefinition, PayoffExpression
from .vanilla.call import CallPayoff
from .vanilla.put import PutPayoff

__all__ = (
    "PayoffDefinition", "PayoffReference", "PayoffContext", "PayoffEngine", "PayoffResult",
    "PayoffRegistry", "EvaluationMode", "EvaluationStatus", "VanillaPayoff",
    "WeightedObservable", "LinearCombination",
)


def WeightedObservable(reference, weight):
    key = getattr(reference, "observable_id", reference)
    return ObservableValue(key) * _exact_decimal(weight)


def LinearCombination(components):
    return Sum(*components)


def VanillaPayoff(*, right, strike, quantity, quotation_unit=None, quantity_unit=None,
                  payoff_id="vanilla", reference_price_key="settlement_price", currency=None,
                  underlying_expression=None, **terms):
    """Construct a family payoff or a cash option on an explicit scalar expression."""
    if right not in ("call", "put"):
        raise ValueError("Expected call or put")
    currency = currency or (quotation_unit.split("/")[0] if quotation_unit else "USD")
    if quotation_unit or quantity_unit:
        if not (quotation_unit and quantity_unit and are_units_compatible(
            quotation_unit, f"{currency}/{quantity_unit}"
        )):
            raise PayoffDimensionError("Incompatible quotation and quantity units")
        from .normalisation import normalise_quantity
        quantity = normalise_quantity(quantity, quantity_unit, target_unit=quotation_unit.split("/", 1)[1]).value
    strike, quantity = _exact_decimal(strike), _exact_decimal(quantity)
    if quantity < 0:
        raise PayoffQuantityError("Negative unsigned quantity")
    if underlying_expression is None:
        factory = CallPayoff if right == "call" else PutPayoff
        return factory(payoff_id=payoff_id, currency=currency, reference_price_key=reference_price_key,
                       strike_price=strike, quantity=quantity, metadata={
                           "quotation_unit": quotation_unit, "quantity_unit": quantity_unit,
                           **terms.pop("metadata", {})}, **terms)
    if terms or not isinstance(underlying_expression, ExpressionNode):
        raise TypeError("Expected a scalar expression and standard cash exercise terms")
    diff = underlying_expression - strike if right == "call" else strike - underlying_expression
    return PayoffDefinition(payoff_id=payoff_id, payoff_type="vanilla", right=right, currency=currency,
                            linearity="non_linear", parameters={"strike": strike, "quantity": quantity},
                            expression=PayoffExpression(expression_id=payoff_id, root=PositivePart(diff) * quantity))


class PayoffEngine:
    """Expose rich outcomes and retain the lower-level trace through evaluate_detailed."""

    def __init__(self, **options):
        self._engine = PayoffEvaluationEngine(**options)

    def evaluate_detailed(self, payoff, context=None, *, options=None):
        return self._engine.evaluate(payoff, context, options=options)

    def evaluate(self, payoff, context=None, *, options=None):
        outcome = self.evaluate_detailed(payoff, context, options=options)
        return replace(outcome.result, residual_expression=outcome.residual_expression)

    def evaluate_scenarios(self, payoff, scenarios):
        if isinstance(scenarios, Mapping):
            return {key: self.evaluate(payoff, _as_scenario_context(ctx)) for key, ctx in scenarios.items()}
        return tuple(self.evaluate(payoff, _as_scenario_context(ctx)) for ctx in scenarios)

    def partially_evaluate(self, payoff, context=None, *, observation_snapshot=None):
        if observation_snapshot is not None:
            if context is not None:
                raise ValueError("Supply context or observation_snapshot")
            snapshot = observation_snapshot
            cutoff = getattr(snapshot, "knowledge_time", None) or snapshot.as_of
            context = PayoffContext(observation_snapshot=snapshot, effective_at=cutoff,
                                    knowledge_time=cutoff, evaluation_mode=EvaluationMode.PARTIAL)
        return self.evaluate(payoff, context, options=EvaluationOptions(backend_override=EvaluationBackendKind.PARTIAL))
