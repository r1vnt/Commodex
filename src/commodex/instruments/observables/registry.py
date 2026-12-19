"""Caller-owned observable registries. No observations are fetched or retained.

Snapshots freeze registrations in process. Provider connections and executable
implementations are opaque handles, not copies of external provider state.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from graphlib import CycleError, TopologicalSorter
from threading import RLock

from ...core.calendar.provenance import freeze_audit_value
from ..specifications.identifiers import _text
from .derived.base import DerivedCalculationCallable
from .derived.registry import DerivedObservableRegistry
from .derived.types import DerivedObservableDefinition
from .enums import ObservableType, ObservationValueType
from .identifiers import (
    ExternalIdentifierMapping, ObservableAliasRegistry, normalise_observable_id, validate_observable_id,
)
from .protocols import (
    PROVIDER_PROTOCOL_BY_CAPABILITY, ProviderCapability, detect_provider_capabilities,
    validate_provider_protocol,
)
from .references import resolve_observable_reference
from .exceptions import UnknownObservableError
from .transformations.base import BaseTransformation, TransformationRegistry
from .types import (
    ObservableDefinition, ObservableId, ObservableReference, ObservationContext,
    ObservationDependency, ObservationReference,
)


__all__ = (
    "ObservableRegistry", "RegistrySnapshot", "ProviderRegistration",
    "register_observable",
    "register_observables",
    "unregister_observable",
    "get_observable",
    "contains_observable",
    "list_observables",
    "register_alias",
    "resolve_alias",
    "register_provider",
    "unregister_provider",
    "get_provider_capabilities",
    "register_derived_observable",
    "register_transformation",
    "resolve_definition_version",
    "create_registry_snapshot",
    "restore_registry_snapshot",
)


@dataclass(frozen=True, slots=True)
class ProviderRegistration:
    provider_id: str
    provider: object
    priority: int
    capabilities: frozenset[ProviderCapability]


@dataclass(frozen=True, slots=True)
class RegistrySnapshot:
    definitions: tuple[ObservableDefinition, ...]
    aliases: tuple[tuple[str, ObservableId], ...]
    external_aliases: tuple[ExternalIdentifierMapping, ...]
    providers: tuple[ProviderRegistration, ...]
    derivations: tuple[tuple[DerivedObservableDefinition, DerivedCalculationCallable | None], ...]
    transformations: tuple[BaseTransformation, ...]


def _key(identifier: str) -> ObservableId:
    identifier = ObservableId(identifier)
    result = validate_observable_id(identifier)
    if not result.is_valid:
        raise ValueError("; ".join(result.errors))
    return normalise_observable_id(identifier)


def _overlap(left, right):
    if left is None or right is None:
        return True
    return not ((left.end and right.start and left.end <= right.start)
                or (right.end and left.start and right.end <= left.start))


def _order(definition):
    period = definition.effective_period
    return (period.start if period and period.start else date.min, definition.version or "")


def _covers(period, matches):
    """Dated contracts need continuous coverage across adjacent input versions."""
    if not matches:
        return False
    if period is None or matches[0].effective_period is None:
        return True
    cursor = period.start or date.min
    for match in matches:
        interval = match.effective_period
        if interval.start and interval.start > cursor:
            return False
        if interval.end is None or (period.end and interval.end >= period.end):
            return True
        cursor = interval.end
    return False


def _validate_graph(index):
    """Resolve canonical dependency edges per version, including forward batch references."""
    graph = TopologicalSorter()
    for key, definitions in index.items():
        for definition in definitions:
            node = (key, definition.version)
            graph.add(node)
            for dep in definition.dependencies:
                if dep.role in ("methodology", "calendar"):
                    # External resources are bound during dependency resolution.
                    continue
                ref = dep.observable_reference
                target = _key(ref.observation_id)
                matches = [
                    d for d in index.get(target, ())
                    if (ref.version is None or ref.version == d.version)
                    and _overlap(definition.effective_period, d.effective_period)
                ]
                if dep.required and not _covers(definition.effective_period, matches):
                    raise ValueError(f"Missing dependency {target!r} version {ref.version!r} for {node}")
                for match in matches:
                    graph.add(node, (target, match.version))
    try:
        graph.prepare()
    except CycleError as exc:
        raise ValueError(f"Observable dependency cycle: {exc.args[1]}") from exc


def _build_aliases(aliases, external):
    registry = ObservableAliasRegistry()
    for alias, target in aliases:
        registry.register_alias(alias, target)
    for item in external:
        registry.register_external(item.provider_namespace, item.external_id, item.canonical_id)
    return registry


def _build_derived(entries):
    registry = DerivedObservableRegistry()
    for definition, implementation in entries:
        registry.register(definition, implementation=implementation)
    return registry


class ObservableRegistry:
    """Atomic definition registry with case-normalised IDs and provider-scoped symbols."""

    def __init__(self, definitions: Iterable[ObservableDefinition] = ()):
        self._lock = RLock()
        self._index: dict[ObservableId, tuple[ObservableDefinition, ...]] = {}
        self._aliases = ObservableAliasRegistry()
        self._providers: dict[str, ProviderRegistration] = {}
        self._derived = DerivedObservableRegistry()
        self._transformations = TransformationRegistry()
        self.register_observables(definitions)

    def _stage(self, batch):
        index = self._index.copy()
        aliases = self._aliases.list_aliases()
        for definition in batch:
            if not isinstance(definition, ObservableDefinition):
                raise TypeError("Expected an ObservableDefinition")
            key = _key(definition.observable_id)
            if key in aliases:
                raise ValueError(f"Observable ID {key!r} shadows an alias")
            versions = index.get(key, ())
            for previous in versions:
                if previous.observable_id != definition.observable_id:
                    raise ValueError(f"Canonical ID collision for {key!r}")
                if previous.version == definition.version:
                    raise ValueError(f"Duplicate observable {key!r} version {definition.version!r}")
                if previous.version is None or definition.version is None:
                    raise ValueError(f"Multiple definitions of {key!r} require explicit versions")
                if previous.effective_period or definition.effective_period:
                    if _overlap(previous.effective_period, definition.effective_period):
                        raise ValueError(f"Overlapping effective periods for {key!r}")
            index[key] = tuple(sorted((*versions, definition), key=_order))
        _validate_graph(index)
        return index

    def register_observable(self, definition: ObservableDefinition) -> ObservableDefinition:
        self.register_observables((definition,))
        return definition

    def register_observables(self, definitions: Iterable[ObservableDefinition]) -> tuple[ObservableDefinition, ...]:
        """Publish the complete batch only after all versions and edges validate."""
        batch = tuple(definitions)
        if batch:
            with self._lock:
                self._index = self._stage(batch)
        return batch

    def register_alias(self, alias: str, canonical_id: str, *, provider_namespace: str | None = None) -> ObservableId:
        with self._lock:
            target = self._index[_key(canonical_id)][0].observable_id
            if provider_namespace is not None:
                self._aliases.register_external(provider_namespace, alias, target)
            else:
                key = normalise_observable_id(_text(alias, "alias"))
                if key in self._index:
                    raise ValueError(f"Alias {alias!r} shadows an observable")
                self._aliases.register_alias(key, target)
            return target

    def resolve_alias(self, alias: str, *, provider_namespace: str | None = None) -> ObservableId:
        with self._lock:
            if provider_namespace is not None:
                return self._aliases.resolve_external(provider_namespace, alias)
            return self._aliases.resolve_alias(alias)

    def _lookup(self, identifier, namespace=None):
        if namespace is not None:
            return _key(self.resolve_alias(identifier, provider_namespace=namespace))
        try:
            return _key(self.resolve_alias(identifier))
        except KeyError:
            return _key(identifier)

    def resolve_definition_version(
        self, observable_id: str | ObservationReference, *, version: str | None = None,
        effective_date: date | None = None, context: ObservationContext | None = None,
        provider_namespace: str | None = None,
    ) -> ObservableDefinition:
        """Select a pin or the effective definition. Undated alternatives require a pin."""
        ref = observable_id if isinstance(observable_id, ObservationReference) else None
        raw = ref.observation_id if ref else observable_id
        with self._lock:
            # An explicit namespace requests a vendor symbol. A provider hint
            # on a reference can also accompany a canonical economic ID.
            hint = (ref.provider_id if ref else None) or (context.provider_id if context else None)
            if provider_namespace is None and hint is not None:
                try:
                    key = self._lookup(raw, hint)
                except KeyError:
                    key = self._lookup(raw)
            else:
                key = self._lookup(raw, provider_namespace)
            try:
                versions = self._index[key]
            except KeyError as exc:
                raise UnknownObservableError(f"Unknown observable {key}", observable_id=key) from exc
            canonical = versions[0].observable_id
            pins = {v for v in (version, ref.version if ref else None) if v is not None}
            if context is not None:
                pins.update(context.pinned_versions[k] for k in (raw, key, canonical)
                            if k in context.pinned_versions)
                if effective_date is not None and context.effective_date not in (None, effective_date):
                    raise ValueError("Conflicting effective dates")
                effective_date = effective_date or context.effective_date
            if len(pins) > 1:
                raise ValueError(f"Conflicting version pins for {canonical!r}")
            pin = next(iter(pins), None)
            if pin is None and len(versions) > 1:
                if versions[0].effective_period is None:
                    raise ValueError(f"An explicit version is required for {canonical!r}")
                if effective_date is None:
                    return versions[-1]
            result = resolve_observable_reference(
                ObservableReference(observable_id=canonical, version=pin),
                definitions={canonical: versions}, alias_registry=self._aliases,
                context=ObservationContext(effective_date=effective_date),
            )
            if result.definition is None:
                raise KeyError(f"No definition of {canonical!r} for version {pin!r} on {effective_date}")
            return result.definition

    get_observable = resolve_definition_version

    def contains_observable(self, observable_id, **options) -> bool:
        try:
            if not options and isinstance(observable_id, str):
                with self._lock:
                    return self._lookup(observable_id) in self._index
            self.get_observable(observable_id, **options)
            return True
        except KeyError:
            return False

    @property
    def has_definitions(self):
        with self._lock:
            return bool(self._index)

    def list_observables(self, *, observable_type: ObservableType | str | None = None) -> tuple[ObservableDefinition, ...]:
        family = ObservableType(observable_type) if observable_type is not None else None
        with self._lock:
            return tuple(d for key in sorted(self._index) for d in self._index[key]
                         if family is None or d.observable_type == family)

    def unregister_observable(self, observable_id: str, *, version: str | None = None) -> tuple[ObservableDefinition, ...]:
        """Remove one version or the whole series, rejecting dangling mandatory dependencies."""
        with self._lock:
            key = self._lookup(observable_id)
            versions = self._index[key]
            removed = tuple(d for d in versions if version is None or d.version == version)
            if not removed:
                raise KeyError((observable_id, version))
            index = self._index.copy()
            remaining = tuple(d for d in versions if d not in removed)
            if remaining:
                index[key] = remaining
            else:
                del index[key]
            _validate_graph(index)
            if not remaining:
                target = versions[0].observable_id
                aliases = _build_aliases(
                    ((a, t) for a, t in self._aliases.list_aliases().items() if t != target),
                    (m for m in self._aliases.list_external_mappings() if m.canonical_id != target),
                )
                derived = _build_derived((d, fn) for d, fn in self._derivations() if d.derived_id != target)
                self._aliases, self._derived = aliases, derived
            self._index = index
            return removed

    def register_provider(
        self, provider: object, *, priority: int = 0, provider_id: str | None = None,
    ) -> ProviderRegistration:
        """Inspect the provider before locking. No observation methods are called."""
        declared = getattr(provider, "provider_id", None)
        if provider_id is not None and declared is not None and provider_id != declared:
            raise ValueError("Provider ID conflicts with the declared identity")
        pid = _text(provider_id if provider_id is not None else declared, "provider_id")
        if type(priority) is not int:
            raise TypeError("Provider priority must be an integer")
        capabilities = detect_provider_capabilities(provider)
        if not capabilities:
            raise TypeError(f"No supported observation provider capabilities for {pid!r}")
        for capability in sorted(capabilities):
            protocol = PROVIDER_PROTOCOL_BY_CAPABILITY[capability]
            validate_provider_protocol(provider, protocol)
            for name, member in vars(protocol).items():
                if not name.startswith("_") and callable(member) and not callable(getattr(provider, name, None)):
                    raise TypeError(f"{pid!r}.{name} must be callable")
        registration = ProviderRegistration(pid, provider, priority, capabilities)
        with self._lock:
            if pid in self._providers:
                raise ValueError(f"Duplicate provider {pid!r}")
            self._providers[pid] = registration
        return registration

    def unregister_provider(self, provider_id: str) -> ProviderRegistration:
        with self._lock:
            return self._providers.pop(_text(provider_id, "provider_id"))

    def get_provider_capabilities(self, provider_id: str) -> frozenset[ProviderCapability]:
        with self._lock:
            return self._providers[_text(provider_id, "provider_id")].capabilities

    def list_providers(self) -> tuple[ProviderRegistration, ...]:
        """Higher priority first, then ascending provider ID for ties."""
        with self._lock:
            return tuple(sorted(self._providers.values(), key=lambda p: (-p.priority, p.provider_id)))

    def select_provider(
        self, capability: ProviderCapability | str, *, provider_id: str | None = None,
        fallback_ids: Iterable[str] = (),
    ) -> object:
        """Choose a capable handle. A named provider permits only explicitly ordered fallbacks."""
        capability = ProviderCapability(capability)
        if isinstance(fallback_ids, (str, set, frozenset)):
            raise TypeError("Supply an ordered collection of fallback IDs")
        fallback = tuple(_text(pid, "fallback ID") for pid in fallback_ids)
        if provider_id is None and fallback:
            raise ValueError("Fallback IDs require an explicit primary provider")
        with self._lock:
            if provider_id is None:
                candidates = self.list_providers()
            else:
                ids = (_text(provider_id, "provider_id"), *fallback)
                candidates = (self._providers[pid] for pid in ids if pid in self._providers)
            for candidate in candidates:
                if capability in candidate.capabilities:
                    return candidate.provider
        raise KeyError(f"No authorised provider for {capability.value!r} with primary {provider_id!r}")

    def _derivations(self):
        entries = []
        for name in self._derived.list_ids():
            definition = self._derived.get(name)
            implementation = self._derived.get_implementation(definition.implementation_name or name)
            entries.append((definition, implementation))
        return tuple(entries)

    def register_derived_observable(
        self, definition: DerivedObservableDefinition, *,
        implementation: DerivedCalculationCallable | None = None,
    ) -> DerivedObservableDefinition:
        """Publish the decimal output contract and the executable derivation together."""
        if not isinstance(definition, DerivedObservableDefinition):
            raise TypeError("Expected a DerivedObservableDefinition")
        output = self._derived_output(definition)
        with self._lock:
            index = self._stage((output,))
            registered = self._attach_derivation(index, definition, implementation)
            self._index = index
            return registered

    @staticmethod
    def _derived_output(definition):
        return ObservableDefinition(
            observable_id=definition.derived_id, observable_type=ObservableType.DERIVED,
            name=definition.description or definition.derived_id,
            value_type=ObservationValueType.DECIMAL, unit=definition.output_unit,
            currency=definition.output_currency,
            dependencies=tuple(ObservationDependency(
                observable_reference=ObservableReference(observable_id=dep), role=dep,
            ) for dep in definition.input_dependencies),
        )

    def _attach_derivation(self, index, definition, implementation):
        if implementation is not None and not callable(implementation):
            raise TypeError("Expected a callable derivation implementation")
        if implementation is None and definition.expression is None:
            raise ValueError("A derivation requires an expression or implementation")
        for dep in definition.input_dependencies:
            if index[_key(dep)][0].observable_id != dep:
                raise ValueError(f"Use canonical derivation input name for {dep!r}")
        name = definition.implementation_name or definition.derived_id
        for other, fn in self._derivations():
            if (other.implementation_name or other.derived_id) == name and fn is not implementation:
                raise ValueError(f"Conflicting implementation {name!r}")
        definition = replace(definition, parameters=freeze_audit_value(definition.parameters),
                             metadata=freeze_audit_value(definition.metadata))
        self._derived.register(definition, implementation=implementation)
        return definition

    def derived_registry(self) -> DerivedObservableRegistry:
        """Detached registry for the existing evaluator, safe across concurrent updates."""
        with self._lock:
            return _build_derived(self._derivations())

    def register_transformation(self, transformation: BaseTransformation) -> BaseTransformation:
        with self._lock:
            self._transformations.register(transformation)
        return transformation

    def get_transformation(self, name: str) -> BaseTransformation:
        with self._lock:
            return self._transformations.get(name)

    def create_registry_snapshot(self) -> RegistrySnapshot:
        with self._lock:
            return RegistrySnapshot(
                definitions=self.list_observables(),
                aliases=tuple(self._aliases.list_aliases().items()),
                external_aliases=self._aliases.list_external_mappings(),
                providers=self.list_providers(),
                derivations=self._derivations(),
                transformations=tuple(self._transformations.get(name) for name in self._transformations.list_names()),
            )

    def restore_registry_snapshot(self, snapshot: RegistrySnapshot) -> None:
        """Validate a detached candidate before replacing the complete live environment."""
        if not isinstance(snapshot, RegistrySnapshot):
            raise TypeError("Expected a RegistrySnapshot")
        candidate = ObservableRegistry(snapshot.definitions)
        for alias, target in snapshot.aliases:
            candidate.register_alias(alias, target)
        for item in snapshot.external_aliases:
            candidate.register_alias(item.external_id, item.canonical_id, provider_namespace=item.provider_namespace)
        for entry in snapshot.providers:
            actual = candidate.register_provider(entry.provider, priority=entry.priority, provider_id=entry.provider_id)
            if actual.capabilities != entry.capabilities:
                raise ValueError(f"Provider capabilities changed for {entry.provider_id!r}")
        for transformation in snapshot.transformations:
            candidate.register_transformation(transformation)
        for definition, implementation in snapshot.derivations:
            output = candidate.get_observable(definition.derived_id)
            if output != self._derived_output(definition):
                raise ValueError(f"Inconsistent derivation for {definition.derived_id!r}")
            candidate._attach_derivation(candidate._index, definition, implementation)
        with self._lock:
            self._index = candidate._index
            self._aliases = candidate._aliases
            self._providers = candidate._providers
            self._derived = candidate._derived
            self._transformations = candidate._transformations


# Functional forms take the caller-owned registry as their first argument.
register_observable = ObservableRegistry.register_observable
register_observables = ObservableRegistry.register_observables
unregister_observable = ObservableRegistry.unregister_observable
get_observable = ObservableRegistry.get_observable
contains_observable = ObservableRegistry.contains_observable
list_observables = ObservableRegistry.list_observables
register_alias = ObservableRegistry.register_alias
resolve_alias = ObservableRegistry.resolve_alias
register_provider = ObservableRegistry.register_provider
unregister_provider = ObservableRegistry.unregister_provider
get_provider_capabilities = ObservableRegistry.get_provider_capabilities
register_derived_observable = ObservableRegistry.register_derived_observable
register_transformation = ObservableRegistry.register_transformation
resolve_definition_version = ObservableRegistry.resolve_definition_version
create_registry_snapshot = ObservableRegistry.create_registry_snapshot
restore_registry_snapshot = ObservableRegistry.restore_registry_snapshot
