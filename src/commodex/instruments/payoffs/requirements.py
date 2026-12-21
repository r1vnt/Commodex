"""Inspect contractual inputs without evaluating formulas or acquiring market data.

Selectors return typed PayoffRequirement records. A mapping can bind an input
by (kind, input_name) or by an unambiguous name. Structured contexts preserve
distinct observation, decision, parameter and state namespaces.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from types import MappingProxyType

from ..observables.requirements import ObservationRequirement, validate_requirement
from ..observables.types import Observation, ObservationContext, ObservationSeries
from .expressions.base import ExpressionNode
from .expressions.dependency_graph import get_expression_dependencies
from .expressions.functions import DEFAULT_FUNCTION_REGISTRY
from .types import (
    BasePayoffRequirement, PayoffDefinition, PayoffDependency, PayoffExpression,
    PayoffRequirement, PayoffVariable,
)


class RequirementKind(StrEnum):
    PARAMETER = "parameter"
    OBSERVABLE = "observable"
    SERIES = "observation_series"
    PATH = "observation_path"
    QUANTITY = "contract_quantity"
    EVENT = "lifecycle_event"
    DECISION = "exercise_decision"
    STATE = "state"
    CONVERSION = "conversion_factor"
    FX = "fx"
    RULE = "external_rule"
    NUMERICAL_POLICY = "numerical_policy"


_ALIASES = {
    "contract_parameter": "parameter", "quantity": "contract_quantity",
    "event": "lifecycle_event", "decision": "exercise_decision",
    "state_variable": "state", "state_input": "state", "payoff_state": "state",
    "fx_observation": "fx", "fx_observable": "fx", "path": "observation_path",
    "series": "observation_series", "derived": "derived_observable",
}
_DECISIONS = {"exercise_decision", "nomination", "nomination_confirmation", "contractual_election"}
_PARAMETERS = {"parameter", "contract_quantity", "conversion_factor"}
_OBSERVATIONS = {"observable", "observation_series", "observation_path", "fx",
                 "benchmark", "quality_assay", "settlement_history", "parametric_index"}


def _observable(kind):
    return kind in _OBSERVATIONS or kind.endswith("_observable")


def _variable(v):
    return PayoffRequirement(requirement_id=f"{v.variable_kind}:{v.name}", input_name=v.name,
                             variable=v, required=v.required, unit=v.unit, currency=v.currency)


def _observation(obs):
    return PayoffRequirement(requirement_id=obs.requirement_id, input_name=str(obs.observable_id),
                             observation_requirement=obs, required=obs.required,
                             unit=obs.required_unit, currency=obs.required_currency)


def _dependency(d):
    kind = d.dependency_kind
    if kind == "observable" and d.dependency_id.endswith(":quantity"):
        kind = "contract_quantity"
    return PayoffRequirement(requirement_id=d.dependency_id, kind=kind, input_name=d.target_reference,
                             required=d.required, version=d.version)


def _declarations(source):
    if isinstance(source, PayoffRequirement):
        yield source
    elif isinstance(source, ObservationRequirement):
        yield _observation(source)
    elif isinstance(source, PayoffVariable):
        yield _variable(source)
    elif isinstance(source, PayoffDependency):
        yield _dependency(source)
    elif isinstance(source, BasePayoffRequirement):
        for name in source.required_inputs:
            yield PayoffRequirement(requirement_id=f"input:{name}", input_name=name,
                                    base_payoff_requirement=source)
    elif isinstance(source, PayoffExpression):
        yield from map(_variable, source.variables)
        if source.root is not None:
            yield from _declarations(source.root)
    elif isinstance(source, ExpressionNode):
        for d in get_expression_dependencies(source):
            kind = d.kind.value
            if d.detail in ("path_maximum", "path_minimum"):
                kind = "observation_path"
            elif d.detail == "observation_count":
                kind = "observation_series"
            yield PayoffRequirement(requirement_id=f"{kind}:{d.name}:{d.detail or ''}",
                                     input_name=d.name, kind=kind, unit=d.expected_unit, detail=d.detail)
    elif isinstance(source, PayoffDefinition):
        for item in source.requirements:
            if not isinstance(item, PayoffRequirement):
                raise TypeError("Expected a PayoffRequirement in the payoff definition")
            yield item
        yield from map(_dependency, source.dependencies)
        if source.expression is not None:
            yield from _declarations(source.expression)
        for part in (*source.components, *source.legs):
            ref = part.payoff_reference
            yield PayoffRequirement(requirement_id=f"payoff:{ref.payoff_id}", kind="payoff",
                                     input_name=ref.payoff_id, version=ref.version)
    elif callable(getattr(source, "get_input_requirements", None)):
        yield from source.get_input_requirements()
    elif isinstance(source, Iterable) and not isinstance(source, (str, bytes, Mapping)):
        for item in source:
            yield from _declarations(item)
    else:
        if not any(hasattr(source, attr) for attr in ("get_requirements", "requirements",
                "get_dependencies", "dependencies", "get_underlying_references", "evaluate")):
            raise TypeError("Expected a payoff, expression or requirement declaration")
        seen = set()
        for method, field in (("get_requirements", "requirements"), ("get_dependencies", "dependencies")):
            getter = getattr(source, method, None)
            entries = getter() if callable(getter) else getattr(source, field, ())
            for item in entries:
                for req in _declarations(item):
                    seen.add(req.input_name)
                    yield req
        for name in getattr(source, "get_underlying_references", lambda: ())():
            if name not in seen:
                yield PayoffRequirement(requirement_id=f"observable:{name}", kind="observable", input_name=name)


def _normalise(req):
    obs, variable = req.observation_requirement, req.variable
    if obs:
        report = validate_requirement(obs)
        if not report.is_valid:
            raise ValueError("; ".join(i.message for i in report.errors))
    ref = variable.observable_reference if variable else None
    if obs and ref and ref.observable_id != obs.observable_id:
        raise ValueError(f"Conflicting observable identities for {req.input_name}")
    refs = [r for r in (ref, obs.observable_reference if obs else None) if r]
    if variable and _ALIASES.get(variable.variable_kind, variable.variable_kind) != _ALIASES.get(req.kind, req.kind):
        raise ValueError(f"Conflicting input kinds for {req.input_name}")
    if obs and not _observable(_ALIASES.get(req.kind, req.kind)):
        raise ValueError(f"Expected observation kind for {req.input_name}")
    def consistent(field, *values):
        unique = {value for value in values if value is not None}
        if len(unique) > 1:
            raise ValueError(f"Conflicting {field} for {req.input_name}")
        return next(iter(unique), None)
    return replace(req, kind=_ALIASES.get(req.kind, req.kind),
                   version=consistent("versions", req.version, *(r.version for r in refs)),
                   unit=consistent("units", req.unit, variable.unit if variable else None,
                                   obs.required_unit if obs else None),
                   currency=consistent("currencies", req.currency, variable.currency if variable else None,
                                       obs.required_currency if obs else None))


def merge_requirements(*sources):
    """Preserve declaration order and distinct occurrences. Required dominates optional."""
    by_id, merged = {}, {}
    for source in sources:
        for raw in _declarations(source):
            req = _normalise(raw)
            key = (req.kind, req.input_name, req.detail,
                   req.observation_requirement.requirement_id if req.observation_requirement else None)
            if by_id.setdefault(req.requirement_id, key) != key:
                raise ValueError(f"Conflicting requirement ID {req.requirement_id}")
            previous = merged.get(key)
            if previous is not None:
                updates = {}
                for attr in ("version", "currency", "unit", "variable", "observation_requirement",
                             "base_payoff_requirement"):
                    a, b = getattr(previous, attr), getattr(req, attr)
                    if a is not None and b is not None and a != b:
                        raise ValueError(f"Conflicting {attr} for {req.input_name}")
                    updates[attr] = a if a is not None else b
                req = replace(previous, required=previous.required or req.required, **updates)
            merged[key] = req
    return tuple(merged.values())


def get_requirements(payoff, *, registry=None):
    if registry is None:
        return merge_requirements(payoff)
    from .dependencies import iter_referenced_payoffs
    return merge_requirements(*iter_referenced_payoffs(payoff, registry))


def _select(payoff, accept, registry):
    return tuple(r for r in get_requirements(payoff, registry=registry) if r.required and accept(r.kind))


def get_required_observables(payoff, *, registry=None):
    return _select(payoff, _observable, registry)


def get_required_parameters(payoff, *, registry=None):
    return _select(payoff, _PARAMETERS.__contains__, registry)


def get_required_decisions(payoff, *, registry=None):
    return _select(payoff, _DECISIONS.__contains__, registry)


def get_required_state(payoff, *, registry=None):
    return _select(payoff, lambda kind: kind == "state", registry)


@dataclass(frozen=True, slots=True)
class RequirementValidation:
    errors: tuple[str, ...] = ()

    @property
    def is_valid(self):
        return not self.errors


def validate_requirements(source, *, raise_on_error=False):
    try:
        get_requirements(source)
    except (ValueError, TypeError) as exc:
        if raise_on_error:
            raise
        return RequirementValidation((str(exc),))
    return RequirementValidation()


@dataclass(frozen=True, slots=True)
class RequirementResolution:
    requirements: tuple[PayoffRequirement, ...]
    values: Mapping[str, object]
    unresolved: tuple[PayoffRequirement, ...]

    @property
    def is_complete(self):
        return not self.unresolved

    @property
    def resolved(self):
        return tuple(r for r in self.requirements if r.requirement_id in self.values)


def _lookup(req, context, bindings, ambiguous, registry, functions):
    from .conditional.base import resolve_condition_value

    name, kind = req.input_name, req.kind
    if req.observation_requirement:
        name = str(req.observation_requirement.observable_id)
    elif req.variable and req.variable.observable_reference:
        name = str(req.variable.observable_reference.observable_id)
    if kind == "function":
        return functions.get(name) if functions.has(name) else None
    if kind in ("payoff", "reference", "expression", "payoff_reference"):
        return registry.get(name) if registry is not None else None
    for alias in dict.fromkeys((req.input_name, name)):
        if req.detail and (kind, alias, req.detail) in bindings:
            return bindings[kind, alias, req.detail]
        if (kind, alias) in ambiguous:
            continue
        if (kind, alias) in bindings:
            return bindings[kind, alias]
        if alias not in ambiguous and alias in bindings:
            return bindings[alias]
    if context is None or isinstance(context, Mapping):
        return None
    if kind == "numerical_policy":
        return getattr(context, "numerical_policy", None)
    if kind in _DECISIONS and hasattr(context, "get_exercise_decision"):
        return context.get_exercise_decision(name)
    if kind == "state":
        state = getattr(context, "contractual_state", None)
        if state is None or state.as_of > context.knowledge_time:
            return None
        if name == "contractual_state":
            return state
        if name in state.values:
            return state.values[name]
        if name in ("inventory_level", "cumulative_quantity", "exercise_count", "barrier_triggered", "step_index"):
            return getattr(state, name)
        return None
    if kind == "lifecycle_event":
        events = getattr(getattr(context, "lifecycle_snapshot", None), "events", ())
        return next((e for e in events if str(e.event_id) == name and e.occurred_at is not None), None)
    if kind in _PARAMETERS:
        params = getattr(context, "contractual_parameters", None)
        if params is not None and params.get(name) is not None:
            return params.get(name)
        if kind == "parameter":
            return None
    if _observable(kind) or kind in ("contract_quantity", "conversion_factor"):
        if (kind, name) not in ambiguous and hasattr(context, "get_observation_value"):
            value, found, _ = context.get_observation_value(name)
            if found:
                return value
        return None
    if kind == "external_rule":
        return None
    return resolve_condition_value(context, name)[0]


def _resolve_occurrences(obs, value, context):
    """Apply Observables' eligibility and vintage rules to the full contractual schedule."""
    from ..observables.resolution import resolve_observations
    ctx = getattr(context, "observation_context", None) or ObservationContext()
    cutoff = getattr(context, "knowledge_time", None)
    if cutoff is not None and (ctx.as_of is None or ctx.as_of > cutoff):
        ctx = replace(ctx, as_of=cutoff)
    if isinstance(value, ObservationSeries):
        value = value.observations
    if isinstance(value, Observation):
        value = (value,)
    if isinstance(value, (tuple, list)) and all(isinstance(item, Observation) for item in value):
        results = resolve_observations(obs, observations=value, context=ctx)
    elif value is None and getattr(context, "observation_snapshot", None) is not None:
        results = resolve_observations(obs, snapshot=context.observation_snapshot, context=ctx)
    else:
        # A scalar alone cannot establish the date, status or revision of a fixing.
        return None
    if not results or not all(item.is_resolved for item in results):
        return None
    records = tuple(item.observation for item in results)
    return records[0] if len(records) == 1 else records


def resolve_requirements(payoff, context=None, *, registry=None, bindings=None,
                         functions=DEFAULT_FUNCTION_REGISTRY):
    """Resolve supplied inputs only. Values are indexed by declaration ID, never by position."""
    requirements = get_requirements(payoff, registry=registry)
    inputs = {}
    if isinstance(context, Mapping):
        inputs.update(context)
    if bindings:
        inputs.update(bindings)
    namespaces = {}
    for r in requirements:
        namespaces.setdefault(r.input_name, set()).add((r.kind, r.detail))
        namespaces.setdefault((r.kind, r.input_name), set()).add(r.detail)
    ambiguous = {name for name, keys in namespaces.items() if len(keys) > 1}
    values, missing = {}, []
    for req in requirements:
        value = _lookup(req, context, inputs, ambiguous, registry, functions)
        if value is None and req.kind in _PARAMETERS:
            definition = registry[payoff] if isinstance(payoff, str) and registry is not None else payoff
            value = getattr(definition, "parameters", {}).get(req.input_name)
        if req.observation_requirement and req.observation_requirement.effective_keys:
            value = _resolve_occurrences(req.observation_requirement, value, context)
        if value is None and req.variable is not None and req.observation_requirement is None:
            value = req.variable.default_value
        if req.version and value is not None:
            for obj in value if isinstance(value, tuple) else (value,):
                actual = getattr(getattr(obj, "observable_reference", obj), "version", None)
                if actual != req.version:
                    value = None
                    break
        if value is not None:
            values[req.requirement_id] = value
        elif req.required:
            missing.append(req)
    return RequirementResolution(requirements, MappingProxyType(values), tuple(missing))


def get_unresolved_requirements(source, context=None, **options):
    if isinstance(source, RequirementResolution):
        return source.unresolved
    return resolve_requirements(source, context, **options).unresolved
