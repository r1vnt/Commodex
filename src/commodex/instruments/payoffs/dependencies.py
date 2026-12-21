"""Payoff and expression graphs with typed external leaves and explicit past-state edges."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from types import MappingProxyType

from ..specifications.identifiers import _text
from .expressions.functions import DEFAULT_FUNCTION_REGISTRY
from .requirements import get_requirements
from .types import PayoffDependency


from .exceptions import CircularPayoffDependencyError


@dataclass(frozen=True, slots=True, kw_only=True)
class StateTransition:
    """A state read from an earlier step. It cannot suppress any same-step edge."""
    payoff_id: str
    state_variable: str
    from_step: int
    to_step: int

    def __post_init__(self):
        for field in ("payoff_id", "state_variable"):
            object.__setattr__(self, field, _text(getattr(self, field), field))
        if (type(self.from_step) is not int or type(self.to_step) is not int
                or not 0 <= self.from_step < self.to_step):
            raise ValueError("State transitions must read a strictly earlier nonnegative step")


@dataclass(frozen=True, slots=True)
class DependencyGraph:
    definitions: Mapping[str, object]
    edges: Mapping[str, tuple[PayoffDependency, ...]]
    transitions: tuple[StateTransition, ...]

    def __getitem__(self, key):
        return self.edges[key]


_INTERNAL = {"payoff", "reference", "expression", "payoff_reference"}


def get_direct_dependencies(payoff):
    """Adapt family declarations and AST dependencies to the shared PayoffDependency type."""
    edges = []
    for req in get_requirements(payoff):
        ref = req.variable.observable_reference if req.variable else None
        if req.observation_requirement:
            ref = req.observation_requirement.observable_reference
            for nested in req.observation_requirement.dependency_references:
                edges.append(PayoffDependency(dependency_id=f"{req.requirement_id}:{nested.observable_id}",
                                              dependency_kind="observable", target_reference=nested.observable_id,
                                              version=nested.version, required=req.required))
        edges.append(PayoffDependency(dependency_id=req.requirement_id, dependency_kind=req.kind,
                                      target_reference=ref.observable_id if ref else req.input_name,
                                      version=req.version, required=req.required))
    return tuple(dict.fromkeys(edges))


def build_dependency_graph(definitions, *, transitions=()):
    if isinstance(definitions, DependencyGraph):
        return definitions
    pairs = definitions.items() if isinstance(definitions, Mapping) else (
        (str(p.payoff_id), p) for p in definitions)
    nodes = {}
    for name, payoff in pairs:
        name = _text(name, "payoff_id")
        if name in nodes or payoff is None:
            raise ValueError(f"Duplicate or empty payoff definition {name}")
        nodes[name] = payoff
    edges = {name: get_direct_dependencies(nodes[name]) for name in sorted(nodes)}
    transitions = tuple(transitions)
    for step in transitions:
        if not isinstance(step, StateTransition) or step.payoff_id not in nodes:
            raise ValueError("Expected a transition on a registered payoff")
        if not any(e.dependency_kind == "state" and e.target_reference == step.state_variable
                   for e in edges[step.payoff_id]):
            raise ValueError("Transition must identify a declared state variable")
    return DependencyGraph(MappingProxyType(nodes), MappingProxyType(edges), transitions)


def _order(graph, root=None):
    if root is not None and root not in graph.edges:
        raise KeyError(root)
    todo = [root] if root is not None else list(graph.edges)
    selected = {}
    while todo:
        node = todo.pop()
        if node in selected:
            continue
        children = sorted({e.target_reference for e in graph[node] if e.dependency_kind in _INTERNAL
                           and e.target_reference in graph.edges})
        selected[node] = children
        todo.extend(children)
    try:
        return tuple(TopologicalSorter(selected).static_order())
    except CycleError as exc:
        raise CircularPayoffDependencyError(exc.args[1]) from exc


def detect_dependency_cycles(definitions):
    """Return a closed cycle witness, or an empty tuple for an acyclic graph."""
    try:
        _order(build_dependency_graph(definitions))
    except CircularPayoffDependencyError as exc:
        return (exc.cycle,)
    return ()


def dependency_order(definitions, *, root=None):
    return _order(build_dependency_graph(definitions), root)


def _check_version(edge, target):
    if edge.version and getattr(target, "version", None) != edge.version:
        raise ValueError(f"Incompatible version of {edge.target_reference}, expected {edge.version}")


def iter_referenced_payoffs(payoff, registry):
    """Expand only reachable nodes. Missing references remain declared inputs."""
    if isinstance(payoff, str):
        root = payoff
        payoff = registry[root]
    else:
        root = str(getattr(payoff, "payoff_id", "<root>"))
    nodes = {root: payoff}
    pending = [root]
    edges = {}
    while pending:
        name = pending.pop()
        edges[name] = get_direct_dependencies(nodes[name])
        for edge in edges[name]:
            if edge.dependency_kind not in _INTERNAL:
                continue
            child = edge.target_reference
            target = nodes.get(child)
            if target is None:
                target = registry.get(child)
            if target is None:
                continue
            _check_version(edge, target)
            if child not in nodes:
                nodes[child] = target
                pending.append(child)
    graph = DependencyGraph(nodes, edges, ())
    for name in _order(graph, root):
        yield nodes[name]


def get_transitive_dependencies(target, definitions, *, derived_observables=None):
    """List leaf-first dependencies, including optional Observables graph expansion."""
    graph = build_dependency_graph(definitions)
    edges = {}
    if derived_observables is not None:
        from ..observables.dependencies import build_dependency_graph as observable_graph
        from ..observables.dependencies import get_transitive_dependencies as observable_inputs
        observables = observable_graph(derived_observables)
    for name in _order(graph, target):
        for edge in graph[name]:
            ref = edge.target_reference
            if edge.dependency_kind in _INTERNAL and ref in graph.definitions:
                _check_version(edge, graph.definitions[ref])
            if derived_observables is not None and edge.dependency_kind in ("derived_observable", "observable") and ref in observables:
                _check_version(edge, observables[ref].definition)
                for dep in observable_inputs(ref, observables):
                    kind = "observable" if dep.kind == "input_observation" else dep.kind.value
                    nested = PayoffDependency(dependency_id=f"{ref}:{kind}:{dep.identifier}",
                                              dependency_kind=kind, target_reference=dep.identifier,
                                              required=edge.required and dep.required, version=dep.version)
                    edges[nested] = None
            edges[edge] = None
    return tuple(edges)


def get_missing_dependencies(target, definitions, *, resources=None, functions=DEFAULT_FUNCTION_REGISTRY,
                             derived_observables=None):
    """Resources use (kind, target) or explicitly pinned (kind, target, version) keys."""
    graph = build_dependency_graph(definitions)
    resources = resources or {}
    missing = []
    if derived_observables is not None:
        from ..observables.dependencies import build_dependency_graph as observable_graph
        derived_observables = observable_graph(derived_observables)
    for edge in get_transitive_dependencies(target, graph, derived_observables=derived_observables):
        if not edge.required:
            continue
        kind, name = edge.dependency_kind, edge.target_reference
        if kind in _INTERNAL:
            found = name in graph.definitions
        elif kind == "function":
            found = functions.has(name)
            if found:
                _check_version(edge, functions.get(name))
        elif kind in ("observable", "derived_observable") and derived_observables and name in derived_observables:
            _check_version(edge, derived_observables[name].definition)
            found = True
        else:
            value = resources.get((kind, name))
            found = value is not None
            if edge.version:
                found = (resources.get((kind, name, edge.version)) is not None
                         or getattr(value, "version", None) == edge.version)
        if not found:
            missing.append(edge)
    return tuple(missing)


def validate_dependencies(target, definitions, **options):
    missing = get_missing_dependencies(target, definitions, **options)
    if missing:
        raise KeyError(tuple((e.dependency_kind, e.target_reference) for e in missing))
    return True
