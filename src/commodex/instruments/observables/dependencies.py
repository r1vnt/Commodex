"""Typed dependency edges and deterministic traversal using the derived graph engine.

A graph represents one selected definition version per ID. External resources
are keyed by (kind, identifier), or (kind, identifier, version) for exact pins.
Only input observations and observable conversion factors are traversed.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from ...core.calendar.lifecycle.types import content_hash
from ...core.calendar.provenance import freeze_audit_value
from .derived.dependencies import detect_derived_cycles, get_derived_dependencies
from .derived.types import DerivedObservableDefinition
from .exceptions import CircularObservableDependencyError, ObservableReferenceError
from .fingerprinting import fingerprint_definition, fingerprint_revision
from .registry import ObservableRegistry
from .types import ObservableDefinition, Observation


class DependencyKind(StrEnum):
    INPUT_OBSERVATION = "input_observation"
    METHODOLOGY = "methodology"
    CALENDAR = "calendar"
    CONVERSION_FACTOR = "conversion_factor"


@dataclass(frozen=True, slots=True)
class DependencyReference:
    kind: DependencyKind
    identifier: str
    version: str | None = None
    required: bool = True

    @property
    def is_observable(self):
        return self.kind in (DependencyKind.INPUT_OBSERVATION, DependencyKind.CONVERSION_FACTOR)


@dataclass(frozen=True, slots=True)
class DependencyNode:
    definition: ObservableDefinition | DerivedObservableDefinition
    dependencies: tuple[DependencyReference, ...]

    @property
    def input_dependencies(self):
        return tuple(d.identifier for d in self.dependencies if d.is_observable)


@dataclass(frozen=True, slots=True)
class DependencyResolution:
    resolved: Mapping[DependencyReference, object]
    missing: tuple[DependencyReference, ...]

    @property
    def is_complete(self):
        return not self.missing


def get_direct_dependencies(definition):
    """Extract named resources without inferring external dependencies from formula text."""
    if isinstance(definition, DependencyNode):
        return definition.dependencies
    if isinstance(definition, DerivedObservableDefinition):
        return tuple(DependencyReference(DependencyKind.INPUT_OBSERVATION, name)
                     for name in definition.input_dependencies)
    if not isinstance(definition, ObservableDefinition):
        raise TypeError("Expected a reusable or derived observable definition")
    edges = []
    for dep in definition.dependencies:
        ref = dep.observable_reference
        try:
            kind = DependencyKind(dep.role)
        except ValueError:
            kind = DependencyKind.INPUT_OBSERVATION
        edges.append(DependencyReference(kind, ref.observation_id, ref.version, dep.required))
    if definition.methodology_reference:
        edges.append(DependencyReference(DependencyKind.METHODOLOGY, definition.methodology_reference))
    if definition.calendar_reference:
        ref = definition.calendar_reference
        edges.append(DependencyReference(DependencyKind.CALENDAR, ref.calendar_id, ref.version))
    return tuple(dict.fromkeys(edges))


def build_dependency_graph(definitions, *, context=None):
    """Select registry versions explicitly, or accept an already selected set of definitions."""
    if isinstance(definitions, ObservableRegistry):
        snapshot = definitions.create_registry_snapshot()
        registry = ObservableRegistry(snapshot.definitions)
        definitions = [registry.get_observable(key, context=context)
                       for key in sorted({d.observable_id for d in snapshot.definitions})]
    if isinstance(definitions, Mapping):
        definitions = definitions.values()
    nodes = {}
    for item in definitions:
        node = item if isinstance(item, DependencyNode) else DependencyNode(item, get_direct_dependencies(item))
        definition = node.definition
        key = definition.derived_id if isinstance(definition, DerivedObservableDefinition) else definition.observable_id
        if key in nodes:
            raise ObservableReferenceError(f"Select one definition version for {key!r}")
        nodes[key] = node
    return MappingProxyType(dict(sorted(nodes.items())))


def detect_dependency_cycles(definitions):
    return detect_derived_cycles(build_dependency_graph(definitions))


def _walk(target, graph):
    if target not in graph:
        raise ObservableReferenceError(f"Unknown root observable {target!r}")
    try:
        order = get_derived_dependencies(target, graph)
    except ValueError as exc:
        raise CircularObservableDependencyError(str(exc), observable_id=target) from exc
    edges = {}
    for node_id in (*order, target):
        if node_id in graph:
            for edge in graph[node_id].dependencies:
                edges[edge] = None
    return tuple(edges)


def get_transitive_dependencies(target, definitions, *, context=None):
    return _walk(target, build_dependency_graph(definitions, context=context))


def resolve_dependencies(target, definitions, *, resources=None, context=None, strict=False):
    """Bind the definition graph and explicit resource versions without fetching external data."""
    graph = build_dependency_graph(definitions, context=context)
    resources = resources or {}
    resolved, missing = {}, []
    for edge in _walk(target, graph):
        key = (edge.kind, edge.identifier)
        resource = resources.get((*key, edge.version), resources.get(key))
        if resource is None and edge.is_observable and edge.identifier in graph:
            resource = graph[edge.identifier].definition
        version = getattr(resource, "version", None)
        if isinstance(resource, Mapping):
            version = resource.get("version")
        if isinstance(resource, Observation):
            if resource.observable_id != edge.identifier:
                raise ObservableReferenceError(f"Input identity mismatch for {edge.identifier}")
            version = resource.observable_reference.version
        if resource is None or (edge.version and version != edge.version
                                and not (version is None and (*key, edge.version) in resources)):
            if edge.required:
                missing.append(edge)
            continue
        if isinstance(resource, (Mapping, list, tuple, set)):
            resource = freeze_audit_value(resource)
        resolved[edge] = resource
    if strict and missing:
        raise ObservableReferenceError("Missing required dependencies", observable_id=target,
                                       context={"missing": [d.identifier for d in missing]})
    return DependencyResolution(MappingProxyType(resolved), tuple(missing))


def get_missing_dependencies(target, definitions, **options):
    return resolve_dependencies(target, definitions, **options).missing


def get_dependency_fingerprints(target, definitions, **options):
    """Include the dependency kind and pin even where two resources have equal content."""
    report = resolve_dependencies(target, definitions, strict=True, **options)
    result = {}
    for edge, resource in report.resolved.items():
        if isinstance(resource, (ObservableDefinition, DerivedObservableDefinition)):
            digest = fingerprint_definition(resource).digest
        elif isinstance(resource, Observation):
            digest = fingerprint_revision(resource).digest
        else:
            digest = content_hash(resource)
        result[edge] = content_hash((edge.kind.value, str(edge.identifier), edge.version, digest))
    return MappingProxyType(result)
