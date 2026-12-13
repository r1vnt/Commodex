"""Versioned, copy-on-write registry for immutable convention definitions.

Identifiers are case-sensitive. Use e.g. "desk:ACT/360" to isolate a local
definition. Aliases are explicit, never inferred from the unqualified name.
Version labels sort lexically for display only, never to break a tie.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime
from threading import RLock
from types import MappingProxyType

from .enums import ConventionFamily, OverridePolicy
from .protocols import ConventionProvider, ConventionValidatorProtocol
from .types import (
    ConventionContext,
    ConventionId,
    ConventionOverride,
    ConventionReference,
    ConventionResolution,
    ConventionSpec,
    ConventionVersion,
)

from .validation import validate_applicability, validate_convention

__all__ = ["ConventionRegistry", "ConventionRegistrySnapshot"]


@dataclass(frozen=True, slots=True)
class _Entry:
    spec: ConventionSpec
    provider_id: str | None


def _reference(value: ConventionReference | str, version: str | None) -> ConventionReference:
    if isinstance(value, ConventionReference):
        if version is not None and value.version not in (None, version):
            raise ValueError("Conflicting convention versions")
        return value if version is None else ConventionReference(value.convention_id, version)
    return ConventionReference(value, version)


def _unique(identifier: str, specs: list[ConventionSpec]) -> ConventionSpec:
    if not specs:
        raise ValueError(f"No applicable version for {identifier}")
    if len(specs) > 1:
        raise ValueError(f"Ambiguous convention {identifier}, pin a version")
    return specs[0]


class _Reader:
    """Every operation reads one consistent snapshot, even during updates."""

    __slots__ = ()

    def snapshot(self) -> ConventionRegistrySnapshot:
        raise NotImplementedError

    def resolve_alias(self, alias: str) -> ConventionId:
        state = self.snapshot()
        name = ConventionId(alias)
        if name in state.definitions:
            return name
        return state.aliases[name]

    def contains(
        self, convention_id: ConventionReference | str, version: str | None = None
    ) -> bool:
        ref = _reference(convention_id, version)
        state = self.snapshot()
        try:
            key = state.resolve_alias(ref.convention_id)
        except KeyError:
            return False
        return ref.version is None or ref.version in state.definitions[key]

    def get(
        self, convention_id: ConventionReference | str, version: str | None = None
    ) -> ConventionSpec:
        """Fetch a raw definition without applying context or overrides."""
        ref = _reference(convention_id, version)
        state = self.snapshot()
        key = state.resolve_alias(ref.convention_id)
        versions = state.definitions[key]
        if ref.version is not None:
            return versions[ref.version].spec
        return _unique(key, [entry.spec for entry in versions.values()])

    def list_conventions(
        self, *, family: ConventionFamily | str | None = None, namespace: str | None = None
    ) -> tuple[ConventionSpec, ...]:
        """Return all matching versions ordered by canonical ID then version."""
        definitions = self.snapshot().definitions
        group = None if family is None else ConventionFamily(family)
        prefix = "" if namespace is None else f"{ConventionId(namespace)}:"
        return tuple(
            definitions[key][version].spec
            for key in sorted(definitions) if key.startswith(prefix)
            for version in sorted(definitions[key])
            if group is None or definitions[key][version].spec.family == group
        )

    def list_families(self) -> tuple[ConventionFamily, ...]:
        return tuple(sorted({ConventionFamily(s.family) for s in self.list_conventions()}))

    def list_versions(self, convention_id: str) -> tuple[ConventionVersion, ...]:
        state = self.snapshot()
        key = state.resolve_alias(convention_id)
        return tuple(ConventionVersion(v) for v in sorted(state.definitions[key]))

    def list_providers(self) -> tuple[str, ...]:
        return tuple(sorted(self.snapshot().providers))

    def get_effective_version(
        self, convention_id: str, effective_date: date, *, as_of: datetime | None = None
    ) -> ConventionSpec:
        """Select by effective and publication dates alone, before context validation."""
        if type(effective_date) is not date:
            raise TypeError("effective_date must be a date")
        context = ConventionContext(effective_date=effective_date, as_of=as_of)
        state = self.snapshot()
        key = state.resolve_alias(convention_id)
        return state._select(key, context, dates_only=True)

    def _select(
        self, key: str, context: ConventionContext, *, dates_only: bool = False
    ) -> ConventionSpec:
        state = self.snapshot()
        matches = []
        errors = []
        for label in state.list_versions(key):
            candidate = state.definitions[key][label].spec
            try:
                if dates_only:
                    candidate.validate_effectivity(context)
                else:
                    validate_applicability(candidate, context)
            except ValueError as exc:
                errors.append(f"{label}: {exc}")
            else:
                matches.append(candidate)
        if not matches:
            raise ValueError(f"No applicable version for {key}: " + "; ".join(errors))
        return _unique(key, matches)

    def resolve(
        self,
        reference: ConventionReference | str,
        context: ConventionContext | None = None,
        *,
        version: str | None = None,
        override: ConventionOverride | None = None,
        confirm_override: bool = False,
    ) -> ConventionResolution:
        """Apply the registry's override policy without changing stored parameters."""
        state = self.snapshot()
        ref = _reference(reference, version)
        key = state.resolve_alias(ref.convention_id)
        if context is None:
            context = ConventionContext()
        if ref.version is not None:
            spec = state.get(key, ref.version)
            validate_applicability(spec, context)
        else:
            spec = state._select(key, context)

        if override is not None:
            if not isinstance(override, ConventionOverride):
                raise TypeError("Expected ConventionOverride")
            if state.override_policy is OverridePolicy.DENY:
                raise PermissionError("Overrides are disabled")
            if (state.override_policy is OverridePolicy.REQUIRE_CONFIRMATION
                    and confirm_override is not True):
                raise PermissionError("Explicit override confirmation required")
            target = override.target
            if target.convention_id in state.aliases:
                override = replace(override, target=ConventionReference(
                    state.aliases[target.convention_id], target.version
                ))
        result = ConventionResolution(spec, context, override)
        if override is not None:
            validate_convention(replace(spec, parameters=result.parameters), context=context)
        return result


@dataclass(frozen=True, slots=True)
class ConventionRegistrySnapshot(_Reader):
    """A read-only view retaining its definitions, aliases and policy across writes."""

    definitions: Mapping[str, Mapping[str, _Entry]]
    aliases: Mapping[str, ConventionId]
    providers: frozenset[str]
    override_policy: OverridePolicy

    def snapshot(self) -> ConventionRegistrySnapshot:
        return self


def _validate(spec: ConventionSpec, validator: ConventionValidatorProtocol | None) -> None:
    if not isinstance(spec, ConventionSpec):
        raise TypeError("Expected ConventionSpec")
    validate_convention(spec)
    if validator is not None:
        validator.validate(spec)


def _provider_id(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected a non-empty provider_id")
    return value.strip()


class ConventionRegistry(_Reader):
    """Publish complete updates under a lock. Provider and validator calls run outside it."""

    def __init__(self, *, override_policy: OverridePolicy = OverridePolicy.ALLOW) -> None:
        self._lock = RLock()
        self._state = ConventionRegistrySnapshot(
            MappingProxyType({}), MappingProxyType({}), frozenset(), OverridePolicy(override_policy)
        )

    def snapshot(self) -> ConventionRegistrySnapshot:
        with self._lock:
            return self._state

    def register(
        self,
        spec: ConventionSpec,
        *,
        aliases: Iterable[str] = (),
        validator: ConventionValidatorProtocol | None = None,
    ) -> None:
        _validate(spec, validator)
        if isinstance(aliases, str):
            aliases = (aliases,)
        names = tuple(ConventionId(name) for name in aliases)
        with self._lock:
            self._add((spec,), None, names)

    def register_alias(self, alias: str, target: str) -> None:
        """Flatten alias chains on insertion so cycles cannot form."""
        name = ConventionId(alias)
        with self._lock:
            state = self._state
            key = state.resolve_alias(target)
            if name in state.definitions or name in state.aliases:
                raise ValueError(f"Duplicate alias or convention ID {name}")
            self._state = replace(state, aliases=MappingProxyType({**state.aliases, name: key}))

    def _add(
        self, specs: tuple[ConventionSpec, ...], provider_id: str | None,
        aliases: tuple[ConventionId, ...] = (),
    ) -> None:
        state = self._state
        providers = state.providers
        if provider_id is not None:
            if provider_id in providers:
                raise ValueError(f"Duplicate provider {provider_id}")
            providers = providers | {provider_id}

        changes: dict[str, dict[str, _Entry]] = {}
        for spec in specs:
            key = spec.convention_id
            if key in state.aliases:
                raise ValueError(f"Convention ID conflicts with alias {key}")
            if key not in changes:
                changes[key] = dict(state.definitions.get(key, {}))
            versions = changes[key]
            if spec.version in versions:
                raise ValueError(f"Duplicate convention {spec.reference}")
            if versions and next(iter(versions.values())).spec.family != spec.family:
                raise ValueError("Convention identifier already belongs to another family")
            versions[spec.version] = _Entry(spec, provider_id)

        definitions = dict(state.definitions)
        definitions.update({key: MappingProxyType(v) for key, v in changes.items()})
        names = dict(state.aliases)
        for name in aliases:
            if name in definitions or name in names:
                raise ValueError(f"Duplicate alias or convention ID {name}")
            names[name] = ConventionId(specs[0].convention_id)
        self._state = ConventionRegistrySnapshot(
            MappingProxyType(definitions), MappingProxyType(names), providers, state.override_policy
        )

    def register_provider(
        self,
        provider: ConventionProvider,
        *,
        validator: ConventionValidatorProtocol | None = None,
    ) -> None:
        """Import the provider's entire catalogue in one atomic update."""
        if not isinstance(provider, ConventionProvider) or not (
            callable(provider.get_convention) and callable(provider.list_conventions)
        ):
            raise TypeError("Expected a ConventionProvider")
        provider_id = _provider_id(provider.provider_id)
        specs = provider.list_conventions()
        if not isinstance(specs, tuple):
            raise TypeError(f"{provider_id} must return a tuple of ConventionSpec records")
        for spec in specs:
            _validate(spec, validator)
        with self._lock:
            self._add(specs, provider_id)

    def unregister(
        self, convention_id: ConventionReference | str, version: str | None = None
    ) -> None:
        """Remove one pinned version or all versions of the referenced identifier."""
        ref = _reference(convention_id, version)
        with self._lock:
            state = self._state
            key = state.resolve_alias(ref.convention_id)
            labels = state.definitions[key] if ref.version is None else (ref.version,)
            self._remove({key: set(labels)}, state.providers)

    def unregister_provider(self, provider_id: str) -> None:
        """Remove only definitions still owned by this provider."""
        name = _provider_id(provider_id)
        with self._lock:
            state = self._state
            if name not in state.providers:
                raise KeyError(name)
            removals: dict[str, set[str]] = {}
            for key, versions in state.definitions.items():
                for label, entry in versions.items():
                    if entry.provider_id == name:
                        removals.setdefault(key, set()).add(label)
            self._remove(removals, state.providers - {name})

    def _remove(self, removals: dict[str, set[str]], providers: frozenset[str]) -> None:
        state = self._state
        definitions = dict(state.definitions)
        for key, labels in removals.items():
            versions = dict(definitions[key])
            for label in labels:
                del versions[label]
            if versions:
                definitions[key] = MappingProxyType(versions)
            else:
                del definitions[key]
        aliases = {a: k for a, k in state.aliases.items() if k in definitions}
        self._state = ConventionRegistrySnapshot(
            MappingProxyType(definitions), MappingProxyType(aliases), providers, state.override_policy
        )
