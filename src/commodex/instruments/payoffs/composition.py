"""Ordered payoff trees. Analytical totals never authorise settlement netting.

Flattening is a view: every occurrence retains its enclosing stages, including
inactive branches. Nonlinear stages on groups affect the analytical total only.
No allocation of a group adjustment to individual obligations is inferred.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ..specifications.identifiers import _text
from .base import BasePayoff, PayoffCapability
from .dependencies import get_direct_dependencies
from .enums import EvaluationStatus, PayoffOutcomeType
from .expressions.base import ExpressionNode
from .expressions.evaluation import partially_evaluate_expression
from .expressions.functions import DEFAULT_FUNCTION_REGISTRY
from .linear.base import RoundingConfig, _extract_mode, apply_rounding
from .primitives.types import DimensionalValue, _exact_decimal
from .requirements import merge_requirements
from .types import PayoffDependency, PayoffResult

__all__ = (
    "Operation", "LegTerms", "ComponentPath", "CompositionResult", "PayoffComposition",
    "compose_payoffs", "combine_payoffs", "add_payoff", "subtract_payoff", "scale_payoff",
    "reverse_payoff", "weight_payoff", "nest_payoff", "map_payoff", "round_payoff",
    "cap_payoff", "floor_payoff", "conditional_payoff", "piecewise_payoff",
    "sequence_payoffs", "accumulate_payoff", "flatten_composition", "get_component_payoffs",
    "get_composition_dependencies", "validate_composition",
)


class Operation(StrEnum):
    COMBINE = "combine"
    ADD = "add"
    SEQUENCE = "sequence"
    NEST = "nest"
    SCALE = "scale"
    CAP = "cap"
    FLOOR = "floor"
    MAP = "map"
    ROUND = "round"
    PIECEWISE = "piecewise"


@dataclass(frozen=True, slots=True, kw_only=True)
class LegTerms:
    leg_id: str | None = None
    role: str | None = None
    lifecycle_reference: str | None = None
    settlement_date: date | None = None
    settlement_reference: str | None = None
    payment_timing_reference: str | None = None
    netting_group: str | None = None
    netting_allowed: bool = False

    def __post_init__(self):
        for name in ("leg_id", "role", "lifecycle_reference", "settlement_reference",
                     "payment_timing_reference", "netting_group"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, _text(getattr(self, name), name))
        if self.settlement_date is not None and type(self.settlement_date) is not date:
            raise TypeError("settlement_date must be a date")
        if not isinstance(self.netting_allowed, bool):
            raise TypeError("netting_allowed must be boolean")


@dataclass(frozen=True, slots=True)
class ComponentPath:
    payoff: Any
    stages: tuple[tuple[PayoffComposition, int], ...]

    @property
    def path(self):
        return tuple(i for _, i in self.stages)

    @property
    def terms(self):
        return tuple(node.terms for node, _ in self.stages if node.terms is not None)


@dataclass(frozen=True, kw_only=True)
class CompositionResult(PayoffResult):
    """Active paths correspond one-to-one with ordered component_results."""
    paths: tuple[ComponentPath, ...] = ()
    originals: tuple[PayoffResult, ...] = ()

    def structured_components(self):
        from .evaluation.base import _component_from_core
        from .settlement.types import ObligationDirection

        for i, (path, result, original) in enumerate(zip(
            self.paths, self.component_results, self.originals, strict=True
        )):
            if result.status != EvaluationStatus.COMPLETE:
                continue
            if result.value is None and result.quantity is None:
                continue  # A state-only transition creates no scalar payment.
            quantity = result.quantity
            physical = original.quantity
            if hasattr(quantity, "quantity"):
                quantity = Decimal(str(quantity.quantity.magnitude))
                result = replace(result, quantity=quantity, unit=result.unit or str(physical.quantity.units))
            component = _component_from_core(result, i)
            updates = {}
            if hasattr(physical, "commodity_id") and hasattr(component, "commodity_reference"):
                updates["commodity_reference"] = physical.commodity_id or component.commodity_reference
                updates["delivery_location"] = physical.location
            if result.outcome_type in (PayoffOutcomeType.QUANTITY, PayoffOutcomeType.ENTITLEMENT,
                                       PayoffOutcomeType.SERVICE):
                signed = quantity if quantity is not None else result.value
                if signed is not None and signed < 0:
                    updates["direction"] = (
                        ObligationDirection.CONSUME if result.outcome_type == PayoffOutcomeType.SERVICE
                        else ObligationDirection.ACCEPT
                    )
            for terms in path.terms:
                if terms.leg_id:
                    updates["leg_id"] = terms.leg_id
                if terms.settlement_reference:
                    updates["settlement_event_reference"] = terms.settlement_reference
                if hasattr(component, "payment_timing_reference"):
                    timing = terms.payment_timing_reference or (
                        terms.settlement_date.isoformat() if terms.settlement_date else None)
                    if timing:
                        updates["payment_timing_reference"] = timing
            yield replace(component, **updates)


@dataclass(frozen=True, kw_only=True)
class PayoffComposition(BasePayoff):
    CAPABILITIES: ClassVar = frozenset({PayoffCapability.COMPOSITE})
    operation: Operation
    children: tuple[Any, ...]
    parameter: Decimal | str | RoundingConfig | None = None
    conditions: tuple[Any, ...] = ()
    terms: LegTerms | None = None

    def __post_init__(self):
        super().__post_init__()
        object.__setattr__(self, "operation", Operation(self.operation))
        object.__setattr__(self, "children", tuple(_expand_strategy(p) for p in self.children))
        object.__setattr__(self, "conditions", tuple(self.conditions))
        op = self.operation
        if op in (Operation.SCALE, Operation.CAP, Operation.FLOOR):
            object.__setattr__(self, "parameter", _exact_decimal(self.parameter, op.value))
        elif op == Operation.MAP:
            DEFAULT_FUNCTION_REGISTRY.get(self.parameter).validate_arity(1)
        elif op == Operation.ROUND:
            if not isinstance(self.parameter, RoundingConfig):
                raise TypeError("Expected RoundingConfig")
        elif self.parameter is not None:
            raise ValueError(f"Unexpected parameter for {op}")
        if self.terms is not None and not isinstance(self.terms, LegTerms):
            raise TypeError("Expected LegTerms")
        if op == Operation.PIECEWISE:
            if not self.conditions or len(self.children) != len(self.conditions) + 1:
                raise ValueError("Each condition needs a branch and the final branch must be a default")
            for condition in self.conditions:
                if not all(callable(getattr(condition, name, None))
                           for name in ("evaluate_condition", "get_required_keys")):
                    raise TypeError("Expected a payoff condition")
        elif self.conditions:
            raise ValueError("Only piecewise payoffs take conditions")
        elif op not in (Operation.COMBINE, Operation.ADD, Operation.SEQUENCE) and len(self.children) != 1:
            raise ValueError(f"{op} requires one child")
        self.validate()

    def validate(self):
        super().validate()
        validate_composition(self)

    def get_component_payoffs(self):
        return self.children

    def get_input_requirements(self):
        extra = [PayoffDependency(dependency_id=f"condition:{key}", dependency_kind="condition_input",
                                  target_reference=key)
                 for condition in self.conditions for key in condition.get_required_keys()]
        if self.operation == Operation.MAP:
            extra.append(PayoffDependency(dependency_id=f"function:{self.parameter}",
                                          dependency_kind="function", target_reference=self.parameter))
        return merge_requirements(extra, *self.children)

    def get_requirements(self):
        return tuple(r.observation_requirement for r in self.get_input_requirements()
                     if r.observation_requirement is not None)

    def get_dependencies(self):
        return get_direct_dependencies(self)

    def evaluate(self, context=None):
        return _evaluate(self, context)


def _expand_strategy(payoff):
    """Adapt standard strategies whose component_results omit their contractual weights."""
    if not hasattr(payoff, "get_legs"):
        return payoff
    from .strategies.base import BaseStrategyPayoff

    if getattr(type(payoff), "evaluate", None) is not BaseStrategyPayoff.evaluate:
        return payoff
    legs = tuple(nest_payoff(leg.payoff, leg_id=leg.leg_id, role=leg.role,
                             lifecycle_reference=leg.lifecycle_reference) for leg in payoff.legs)
    group = compose_payoffs(legs, weights=(leg.weight for leg in payoff.legs))
    group = scale_payoff(group, payoff.contract_multiplier * payoff.strategy_side.sign)
    if payoff.rounding is not None:
        group = round_payoff(group, payoff.rounding)
    return replace(group, payoff_id=payoff.payoff_id, version=payoff.version)


def validate_composition(payoff):
    """Reject cycles on the current path while allowing repeated occurrences."""
    active = set()

    def visit(node):
        if id(node) in active:
            raise ValueError("Circular payoff composition")
        if not isinstance(node, PayoffComposition):
            if not isinstance(node, ExpressionNode) and not callable(getattr(node, "evaluate", None)):
                raise TypeError("Expected an executable payoff")
            return
        if not node.children:
            raise ValueError("Empty payoff composition")
        active.add(id(node))
        for child in node.children:
            visit(child)
        active.remove(id(node))

    visit(payoff)


def flatten_composition(payoff) -> tuple[ComponentPath, ...]:
    validate_composition(payoff)

    def walk(node, stages):
        if isinstance(node, PayoffComposition):
            for i, child in enumerate(node.children):
                yield from walk(child, stages + ((node, i),))
        else:
            yield ComponentPath(node, stages)

    return tuple(walk(_expand_strategy(payoff), ()))


def get_component_payoffs(payoff, *, recursive=False):
    if recursive:
        return tuple(entry.payoff for entry in flatten_composition(payoff))
    return payoff.children if isinstance(payoff, PayoffComposition) else (payoff,)


def get_composition_dependencies(payoff):
    validate_composition(payoff)
    return get_direct_dependencies(payoff)


def _scale(result, factor):
    if result.status != EvaluationStatus.COMPLETE:
        return result
    qty, value = result.quantity, result.value
    if hasattr(qty, "quantity"):
        result = replace(result, unit=result.unit or str(qty.quantity.units))
        qty = Decimal(str(qty.quantity.magnitude))
    if result.outcome_type == PayoffOutcomeType.POSITION_CREATION and qty is None:
        qty = Decimal(1)
    if qty is not None:
        qty *= factor
    if value is not None and (qty is None or result.outcome_type == PayoffOutcomeType.CASH):
        value *= factor
    return replace(result, value=value, quantity=qty)


def _transform(node, value, unit):
    param = node.parameter
    if node.operation == Operation.CAP:
        return min(value, param)
    if node.operation == Operation.FLOOR:
        return max(value, param)
    if node.operation == Operation.ROUND:
        return apply_rounding(value, param, unit=unit)
    mapped = DEFAULT_FUNCTION_REGISTRY.get(param).fn(DimensionalValue(value, unit=unit))
    if not isinstance(mapped, DimensionalValue) or mapped.unit != unit:
        raise ValueError("Mapped payoff must preserve the input dimension")
    return mapped.value


def _with_state(context, state):
    if state is None:
        return context
    if context is None or isinstance(context, Mapping):
        return {**(context or {}), "contractual_state": state, "state": state}
    return replace(context, contractual_state=state)


def _evaluate_child(child, context):
    if not isinstance(child, ExpressionNode):
        return child.evaluate(context)
    if isinstance(context, Mapping):
        ev = partially_evaluate_expression(child, observations=context, parameters=context,
                                           variables=context, paths=context.get("paths"))
    else:
        ev = partially_evaluate_expression(child, context=context)
    if ev.unresolved_dependencies:
        return PayoffResult(payoff_id=child.node_type, status=EvaluationStatus.UNRESOLVED,
                            mode=_extract_mode(context),
                            unresolved_requirements=tuple(d.name for d in ev.unresolved_dependencies))
    if not isinstance(ev.value, DimensionalValue):
        raise TypeError("Payoff expressions must produce a dimensional value")
    unit = ev.value.unit
    currency = unit if len(unit) == 3 and unit.isalpha() and unit.isupper() else None
    return PayoffResult(payoff_id=child.node_type, status=EvaluationStatus.COMPLETE,
                        mode=_extract_mode(context), value=ev.value.value, unit=unit, currency=currency)


def _evaluate(node, context, *, observations=None):
    op = node.operation
    mode = _extract_mode(context)
    slots = enumerate(node.children)
    if op == Operation.PIECEWISE:
        index = len(node.conditions)
        for i, condition in enumerate(node.conditions):
            decision = condition.evaluate_condition(context)
            if decision.is_unknown:
                return CompositionResult(payoff_id=node.payoff_id, status=EvaluationStatus.UNRESOLVED,
                                         mode=mode, unresolved_requirements=decision.unresolved_keys)
            if decision.is_true:
                index = i
                break
        slots = [(index, node.children[index])]

    state = None
    children, paths, components, originals = [], [], [], []
    for i, child in slots:
        current = context if observations is None else observations[i]
        if op == Operation.SEQUENCE:
            current = _with_state(current, state)
        result = _evaluate_child(child, current)
        if not isinstance(result, PayoffResult):
            raise TypeError("Expected a PayoffResult from each component")
        children.append(result)
        if isinstance(result, CompositionResult):
            paths.extend(ComponentPath(p.payoff, ((node, i), *p.stages)) for p in result.paths)
            components.extend(result.component_results)
            originals.extend(result.originals)
        else:
            paths.append(ComponentPath(child, ((node, i),)))
            components.append(result)
            originals.append(result)
        if op == Operation.SEQUENCE:
            if result.status != EvaluationStatus.COMPLETE:
                break
            state = result.resulting_state or state
        elif len(node.children) == 1 or op == Operation.PIECEWISE:
            state = result.resulting_state

    statuses = {r.status for r in children}
    if EvaluationStatus.INVALID in statuses:
        status = EvaluationStatus.INVALID
    elif statuses == {EvaluationStatus.COMPLETE}:
        status = EvaluationStatus.COMPLETE
    elif statuses == {EvaluationStatus.UNRESOLVED}:
        status = EvaluationStatus.UNRESOLVED
    else:
        status = EvaluationStatus.PARTIAL
    value = currency = unit = None
    if status == EvaluationStatus.COMPLETE:
        dimensions = {(r.currency, r.unit or r.currency) for r in children}
        if len(dimensions) == 1 and all(
            r.value is not None and r.outcome_type in (PayoffOutcomeType.CASH, PayoffOutcomeType.COMPOSITE)
            for r in children
        ):
            currency, unit = dimensions.pop()
            value = sum((r.value for r in children), Decimal(0))
        elif op == Operation.ADD:
            raise ValueError("Addition requires compatible scalar units and currencies")
    if op == Operation.SCALE:
        components = [_scale(r, node.parameter) for r in components]
        if value is not None:
            value *= node.parameter
    elif status == EvaluationStatus.COMPLETE and op in (
        Operation.CAP, Operation.FLOOR, Operation.ROUND, Operation.MAP
    ):
        if value is None:
            raise ValueError(f"{op} requires a single compatible analytical total")
        value = _transform(node, value, currency or unit or "1")
        if len(components) == 1:
            components[0] = replace(components[0], value=value)

    return CompositionResult(
        payoff_id=node.payoff_id, mode=mode, status=status, value=value, currency=currency, unit=unit,
        outcome_type=PayoffOutcomeType.COMPOSITE, resulting_state=state,
        component_results=tuple(components), paths=tuple(paths), originals=tuple(originals),
        unresolved_requirements=tuple(dict.fromkeys(k for r in children for k in r.unresolved_requirements)),
        diagnostics=tuple(d for r in children for d in r.diagnostics),
    )


def _children(payoffs):
    if len(payoffs) == 1 and not isinstance(payoffs[0], ExpressionNode) and not hasattr(payoffs[0], "evaluate"):
        return tuple(payoffs[0])
    return payoffs


def compose_payoffs(*payoffs, weights=None, payoff_id="composition"):
    """Preserve heterogeneous outcomes. Sum only comparable scalar results."""
    children = _children(payoffs)
    if weights is not None:
        children = tuple(weight_payoff(p, w) for p, w in zip(children, weights, strict=True))
    return PayoffComposition(payoff_id=payoff_id, operation=Operation.COMBINE, children=children)


combine_payoffs = compose_payoffs


def add_payoff(left, right, *, payoff_id="add"):
    return PayoffComposition(payoff_id=payoff_id, operation=Operation.ADD, children=(left, right))


def subtract_payoff(left, right, *, payoff_id="subtract"):
    return add_payoff(left, reverse_payoff(right), payoff_id=payoff_id)


def scale_payoff(payoff, factor, *, payoff_id="scale"):
    return PayoffComposition(payoff_id=payoff_id, operation=Operation.SCALE, children=(payoff,), parameter=factor)


def weight_payoff(payoff, weight, *, payoff_id="weight"):
    return scale_payoff(payoff, weight, payoff_id=payoff_id)


def reverse_payoff(payoff, *, payoff_id="reverse"):
    return scale_payoff(payoff, -1, payoff_id=payoff_id)


def nest_payoff(payoff, *, payoff_id="nest", terms=None, **leg_terms):
    if terms is not None and leg_terms:
        raise ValueError("Supply a LegTerms object or individual fields")
    return PayoffComposition(payoff_id=payoff_id, operation=Operation.NEST, children=(payoff,),
                             terms=terms or LegTerms(**leg_terms))


def cap_payoff(payoff, cap, *, payoff_id="cap"):
    return PayoffComposition(payoff_id=payoff_id, operation=Operation.CAP, children=(payoff,), parameter=cap)


def floor_payoff(payoff, floor, *, payoff_id="floor"):
    return PayoffComposition(payoff_id=payoff_id, operation=Operation.FLOOR, children=(payoff,), parameter=floor)


def map_payoff(payoff, function_name, *, payoff_id="map"):
    return PayoffComposition(payoff_id=payoff_id, operation=Operation.MAP, children=(payoff,),
                             parameter=function_name)


def round_payoff(payoff, rounding, *, payoff_id="round"):
    return PayoffComposition(payoff_id=payoff_id, operation=Operation.ROUND, children=(payoff,),
                             parameter=rounding)


def conditional_payoff(condition, if_true, if_false, *, payoff_id="conditional"):
    return piecewise_payoff(((condition, if_true),), if_false, payoff_id=payoff_id)


def piecewise_payoff(branches, default, *, payoff_id="piecewise"):
    """Use the first matching branch. Unknown conditions block later branches."""
    branches = tuple(branches)
    return PayoffComposition(payoff_id=payoff_id, operation=Operation.PIECEWISE,
                             children=(*(p for _, p in branches), default),
                             conditions=tuple(c for c, _ in branches))


def sequence_payoffs(*payoffs, payoff_id="sequence"):
    return PayoffComposition(payoff_id=payoff_id, operation=Operation.SEQUENCE, children=_children(payoffs))


def accumulate_payoff(payoff, observations, *, payoff_id="accumulate"):
    """Evaluate one payoff against ordered contexts, carrying state until the first incomplete step."""
    contexts = tuple(observations)
    sequence = sequence_payoffs((payoff,) * len(contexts), payoff_id=payoff_id)
    return _evaluate(sequence, contexts[0], observations=contexts)
