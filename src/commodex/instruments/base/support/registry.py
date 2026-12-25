"""A namespaced, versioned registry shared by every instrument family.

Entries are keyed by ``(namespace, kind, identifier, version)`` and carry
aliases, an effective period, an optional deprecation and free metadata.
Registration follows an explicit duplicate policy (``error``, ``keep`` or
``replace``); by default replacing an entry also needs ``override=True``, so
no registration silently displaces another. An unpinned lookup must find
exactly one applicable entry: when several versions apply it refuses to
guess unless the caller pins a version or date, or asks for ``latest=True``.

A family subclasses :class:`InstrumentRegistry` and supplies only what is
its own: the entry-kind enum, its default namespace, its error classes and,
where needed, value checks or extra applicability rules through the hooks
:meth:`~InstrumentRegistry.check_value`, :meth:`~InstrumentRegistry.prepare`
and :meth:`~InstrumentRegistry.applies`.
"""

from __future__ import annotations

import warnings
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from threading import RLock
from typing import ClassVar

from ....core.conventions.types import EffectivePeriod
from ...specifications.identifiers import _text
from ..exceptions import (
    InstrumentError,
    InstrumentReferenceError,
    InstrumentValidationError,
)

__all__ = [
    "Deprecation",
    "DuplicatePolicy",
    "DuplicateRegistrationError",
    "InstrumentRegistry",
    "RegistryEntry",
    "RegistryLookupError",
    "version_key",
]


class RegistryLookupError(InstrumentReferenceError):
    """No applicable entry, or more than one, matched a lookup."""


class DuplicateRegistrationError(InstrumentError, ValueError):
    """A registration collides with an existing entry or alias."""


class DuplicatePolicy(StrEnum):
    ERROR = "error"
    KEEP = "keep"
    REPLACE = "replace"


@dataclass(frozen=True, slots=True, kw_only=True)
class Deprecation:
    """A deprecated entry still resolves, with a warning naming its replacement."""

    since: date
    reason: str
    replacement: str | None = None

    def __post_init__(self):
        if type(self.since) is not date:
            raise InstrumentValidationError("Deprecation needs a date")
        object.__setattr__(self, "reason", _text(self.reason, "deprecation reason"))


@dataclass(frozen=True, slots=True, kw_only=True)
class RegistryEntry:
    namespace: str
    kind: StrEnum
    identifier: str
    version: str
    value: object
    period: EffectivePeriod
    aliases: tuple[str, ...] = ()
    deprecation: Deprecation | None = None
    metadata: dict = field(default_factory=dict)

    @property
    def key(self) -> tuple:
        return self.namespace, self.kind, self.identifier, self.version

    @property
    def qualified_name(self) -> str:
        return f"{self.namespace}:{self.kind.value}:{self.identifier}@{self.version}"

    def applies(self, day: date | None) -> bool:
        return day is None or self.period.contains(day)


def version_key(version: str) -> tuple:
    """Order "2" < "10" and "1.2" < "1.10"; non-numeric parts compare as text."""
    return tuple((0, int(part), "") if part.isdigit() else (1, 0, part) for part in version.replace("-", ".").split("."))


class InstrumentRegistry:
    """Thread-safe, instance-local registry. Subclass per family."""

    entry_kinds: ClassVar[type[StrEnum]]
    default_namespace: ClassVar[str] = "instruments"
    entry_class: ClassVar[type[RegistryEntry]] = RegistryEntry
    validation_error: ClassVar[type[Exception]] = InstrumentValidationError
    duplicate_error: ClassVar[type[Exception]] = DuplicateRegistrationError
    missing_error: ClassVar[type[Exception]] = RegistryLookupError
    ambiguous_error: ClassVar[type[Exception] | None] = None  # defaults to missing_error
    replace_needs_override: ClassVar[bool] = True
    callable_kinds: ClassVar[frozenset[str]] = frozenset({"resolver", "generator"})
    identity_attributes: ClassVar[dict[str, str]] = {}  # kind -> attribute that must equal the identifier

    def __init__(self, *, namespace: str | None = None):
        self._namespace = _text(namespace if namespace is not None else self.default_namespace, "namespace")
        self._entries: dict[tuple, dict[str, RegistryEntry]] = {}
        self._aliases: dict[tuple, str] = {}
        self._lock = RLock()

    @property
    def namespace(self) -> str:
        return self._namespace

    def _scope(self, namespace):
        return self._namespace if namespace is None else _text(namespace, "namespace")

    def _kind(self, kind) -> StrEnum:
        return self.entry_kinds(kind)

    # ------------------------------------------------------------------ hooks

    def check_value(self, kind, identifier: str, value, validator: Callable | None) -> None:
        """Reject values that cannot be registered under ``kind``. Families extend this."""
        if value is None:
            raise self.validation_error("A registry entry needs a value")
        if kind.value in self.callable_kinds and not callable(value) and not callable(getattr(value, "resolve", None)):
            raise self.validation_error(f"A {kind.value} must be callable or provide resolve()")
        identity = self.identity_attributes.get(kind.value)
        if identity is not None and getattr(value, identity, None) != identifier:
            raise self.validation_error(f"A {kind.value}'s identifier must be its {identity}")
        if validator is not None:
            validator(value)

    def prepare(self, kind, identifier: str, value, version, effective_from, effective_to):
        """Final ``(version, effective_from, effective_to)``; a value may carry its own."""
        return version, effective_from, effective_to

    def applies(self, entry: RegistryEntry, effective_date: date | None, **selection) -> bool:
        """Whether ``entry`` applies; families may accept extra selection keywords."""
        if selection:
            raise TypeError(f"Unknown selection {', '.join(sorted(selection))}")
        return entry.applies(effective_date)

    # ------------------------------------------------------------------ registration

    def register(self, kind, identifier, value, *, namespace=None, version=None, effective_from=None,
                 effective_to=None, aliases: Iterable[str] = (), deprecation: Deprecation | None = None,
                 on_duplicate=DuplicatePolicy.ERROR, override: bool = False, validator: Callable | None = None,
                 metadata: dict | None = None) -> RegistryEntry:
        kind, identifier = self._kind(kind), _text(identifier, "identifier")
        policy = DuplicatePolicy(on_duplicate)
        self.check_value(kind, identifier, value, validator)
        version, effective_from, effective_to = self.prepare(kind, identifier, value, version, effective_from,
                                                             effective_to)
        if deprecation is not None and not isinstance(deprecation, Deprecation):
            raise self.validation_error("Expected a Deprecation")
        names = tuple(dict.fromkeys(_text(a, "alias") for a in aliases))
        if identifier in names:
            raise self.validation_error("An alias cannot repeat the identifier")
        entry = self.entry_class(
            namespace=self._scope(namespace), kind=kind, identifier=identifier,
            version="1" if version is None else _text(str(version), "version"), value=value,
            period=EffectivePeriod(start=effective_from, end=effective_to), aliases=names, deprecation=deprecation,
            metadata=dict(metadata or {}))
        with self._lock:
            scope = entry.key[:3]
            for alias in names:
                owner = self._aliases.get((entry.namespace, kind, alias))
                if owner not in (None, identifier) or (entry.namespace, kind, alias) in self._entries:
                    raise self.duplicate_error(f"Alias {alias} already names another {kind.value}")
            if identifier in {k[2] for k, v in self._aliases.items() if v != identifier
                              and k[:2] == (entry.namespace, kind)}:
                raise self.duplicate_error(f"{identifier} is already an alias of another {kind.value}")
            versions = self._entries.setdefault(scope, {})
            previous = versions.get(entry.version)
            if previous is not None:
                if policy is DuplicatePolicy.ERROR:
                    raise self.duplicate_error(f"Duplicate registration {entry.qualified_name}")
                if policy is DuplicatePolicy.KEEP:
                    return previous
                if self.replace_needs_override and not override:
                    raise self.duplicate_error(f"Replacing {entry.qualified_name} needs override=True")
            versions[entry.version] = entry
            for alias in names:
                self._aliases[(entry.namespace, kind, alias)] = identifier
        return entry

    # ------------------------------------------------------------------ lookup

    def canonical(self, kind, name: str, *, namespace=None) -> str:
        """The identifier an alias stands for (or ``name`` itself)."""
        kind, scope = self._kind(kind), self._scope(namespace)
        return self._aliases.get((scope, kind, _text(name, "identifier")), name)

    def resolve_entry(self, kind, identifier, *, namespace=None, version=None, effective_date: date | None = None,
                      latest: bool = False, **selection) -> RegistryEntry:
        kind, scope = self._kind(kind), self._scope(namespace)
        name = self.canonical(kind, _text(identifier, "identifier"), namespace=scope)
        with self._lock:
            versions = self._entries.get((scope, kind, name), {})
            if version is None:
                candidates = tuple(versions.values())
            else:
                found = versions.get(_text(str(version), "version"))
                candidates = (found,) if found else ()
        matches = [entry for entry in candidates if self.applies(entry, effective_date, **selection)]
        if not matches:
            raise self.missing_error(f"No applicable {kind.value} {scope}:{identifier}")
        if len(matches) > 1 and latest:
            matches = [max(matches, key=lambda item: version_key(item.version))]
        if len(matches) > 1:
            raise (self.ambiguous_error or self.missing_error)(
                f"Ambiguous {kind.value} {scope}:{identifier}; give a version or date, or pass latest=True")
        entry = matches[0]
        if entry.deprecation is not None:
            hint = f"; use {entry.deprecation.replacement}" if entry.deprecation.replacement else ""
            warnings.warn(f"{entry.qualified_name} is deprecated: {entry.deprecation.reason}{hint}",
                          DeprecationWarning, stacklevel=2)
        return entry

    def get(self, kind, identifier, **selection):
        return self.resolve_entry(kind, identifier, **selection).value

    def contains(self, kind, identifier, **selection) -> bool:
        try:
            self.resolve_entry(kind, identifier, **selection)
        except tuple({self.missing_error, self.ambiguous_error or self.missing_error}):
            return False
        return True

    def list_entries(self, kind=None, *, namespace=None, include_deprecated: bool = True):
        scope = self._scope(namespace)
        kind = self._kind(kind) if kind is not None else None
        with self._lock:
            return tuple(versions[v] for key, versions in sorted(self._entries.items())
                         if key[0] == scope and (kind is None or key[1] is kind)
                         for v in sorted(versions)
                         if include_deprecated or versions[v].deprecation is None)

    def unregister(self, kind, identifier, *, version, namespace=None) -> RegistryEntry:
        kind, scope = self._kind(kind), self._scope(namespace)
        key = (scope, kind, _text(identifier, "identifier"))
        with self._lock:
            versions = self._entries.get(key, {})
            removed = versions.pop(_text(str(version), "version"), None)
            if removed is None:
                raise self.missing_error(f"Unknown registration {scope}:{kind.value}:{identifier}@{version}")
            if not versions:
                del self._entries[key]
                for alias in removed.aliases:
                    self._aliases.pop((scope, kind, alias), None)
            return removed

    # ------------------------------------------------------------------ integration

    def entries(self) -> tuple[RegistryEntry, ...]:
        """Every entry in every namespace, for export to another registry."""
        with self._lock:
            return tuple(entry for _, versions in sorted(self._entries.items()) for _, entry in
                         sorted(versions.items()))

    def mount(self, target, *, namespace_prefix: str = "", **options) -> int:
        """Copy every entry into ``target`` (anything with this ``register`` signature); returns the count."""
        count = 0
        for entry in self.entries():
            target.register(entry.kind, entry.identifier, entry.value,
                            namespace=f"{namespace_prefix}{entry.namespace}", version=entry.version,
                            effective_from=entry.period.start, effective_to=entry.period.end, aliases=entry.aliases,
                            deprecation=entry.deprecation, metadata=entry.metadata, **options)
            count += 1
        return count
