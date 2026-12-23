"""Forward registry (section 26.2).

Registers forward families, commodity product profiles, market conventions,
pricing-term variants, settlement mechanisms, delivery profiles, quantity
and flexibility policies, resolvers, generators and external extensions.

Entries are keyed by ``(namespace, kind, identifier, version)`` and carry
aliases, an effective period and an optional deprecation. Registration
follows an explicit duplicate policy (``error``, ``keep`` or ``replace``);
replacing an existing entry additionally needs ``override=True`` so that no
registration silently displaces another. An unpinned lookup must find
exactly one applicable entry: when several versions apply, it refuses to
guess unless the caller pins a version or date, or asks for ``latest=True``
(the highest applicable version, compared numerically where possible).

There is no instrument-wide registry yet. This one is built to be mounted
into it: every entry is namespaced, :meth:`ForwardRegistry.entries` exports
them, and :meth:`ForwardRegistry.mount` copies them into any registry with
the same ``register`` signature.
"""

from __future__ import annotations

import warnings
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from threading import RLock

from ...core.conventions.types import EffectivePeriod
from ..specifications.identifiers import _text
from .exceptions import (
    DuplicateForwardRegistrationError,
    ForwardValidationError,
    MissingForwardReferenceError,
)


class ForwardEntryKind(StrEnum):
    FAMILY = "family"
    PRODUCT = "product"
    CONVENTION = "convention"
    PRICING = "pricing"
    SETTLEMENT = "settlement"
    DELIVERY = "delivery"
    QUANTITY = "quantity"
    FLEXIBILITY = "flexibility"
    RESOLVER = "resolver"
    GENERATOR = "generator"
    EXTENSION = "extension"


class DuplicatePolicy(StrEnum):
    ERROR = "error"
    KEEP = "keep"
    REPLACE = "replace"


class ForwardRegistryLookupError(MissingForwardReferenceError):
    """No applicable entry, or more than one, matched a lookup."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Deprecation:
    """A deprecated entry still resolves, with a warning naming its replacement."""

    since: date
    reason: str
    replacement: str | None = None

    def __post_init__(self):
        if type(self.since) is not date:
            raise ForwardValidationError("Deprecation needs a date")
        object.__setattr__(self, "reason", _text(self.reason, "deprecation reason"))


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardFamily:
    """A forward instrument family: classification defaults and the wrapper type it builds."""

    family_id: str
    sector: str
    wrapper: type | None = None
    description: str = ""

    def __post_init__(self):
        object.__setattr__(self, "family_id", _text(self.family_id, "family_id"))
        object.__setattr__(self, "sector", _text(self.sector, "sector"))


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardRegistryEntry:
    namespace: str
    kind: ForwardEntryKind
    identifier: str
    version: str
    value: object
    period: EffectivePeriod
    aliases: tuple[str, ...] = ()
    deprecation: Deprecation | None = None
    metadata: dict = field(default_factory=dict)

    @property
    def key(self) -> tuple[str, ForwardEntryKind, str, str]:
        return self.namespace, self.kind, self.identifier, self.version

    @property
    def qualified_name(self) -> str:
        return f"{self.namespace}:{self.kind.value}:{self.identifier}@{self.version}"

    def applies(self, day: date | None) -> bool:
        return day is None or self.period.contains(day)


def _version_key(version: str) -> tuple:
    """Order "2" < "10" and "1.2" < "1.10"; non-numeric parts compare as text."""
    return tuple((0, int(part), "") if part.isdigit() else (1, 0, part) for part in version.replace("-", ".").split("."))


def _check_value(kind: ForwardEntryKind, value, validator: Callable | None):
    if value is None:
        raise ForwardValidationError("A registry entry needs a value")
    if kind in (ForwardEntryKind.RESOLVER, ForwardEntryKind.GENERATOR) and not callable(value) and not callable(
            getattr(value, "resolve", None)):
        raise ForwardValidationError(f"A {kind.value} must be callable or provide resolve()")
    if kind is ForwardEntryKind.FAMILY and not isinstance(value, ForwardFamily):
        raise ForwardValidationError("A family entry must be a ForwardFamily")
    if validator is not None:
        validator(value)


class ForwardRegistry:
    """Thread-safe, instance-local registry of forward building blocks."""

    def __init__(self, *, namespace: str = "forwards"):
        self._namespace = _text(namespace, "namespace")
        self._entries: dict[tuple[str, ForwardEntryKind, str], dict[str, ForwardRegistryEntry]] = {}
        self._aliases: dict[tuple[str, ForwardEntryKind, str], str] = {}
        self._lock = RLock()

    @property
    def namespace(self) -> str:
        return self._namespace

    def _scope(self, namespace):
        return self._namespace if namespace is None else _text(namespace, "namespace")

    def register(self, kind, identifier, value, *, namespace=None, version=None, effective_from=None,
                 effective_to=None, aliases: Iterable[str] = (), deprecation: Deprecation | None = None,
                 on_duplicate=DuplicatePolicy.ERROR, override: bool = False, validator: Callable | None = None,
                 metadata: dict | None = None) -> ForwardRegistryEntry:
        kind, identifier = ForwardEntryKind(kind), _text(identifier, "identifier")
        policy = DuplicatePolicy(on_duplicate)
        _check_value(kind, value, validator)
        if kind is ForwardEntryKind.FAMILY and value.family_id != identifier:
            raise ForwardValidationError("A family's identifier must be its family_id")
        if deprecation is not None and not isinstance(deprecation, Deprecation):
            raise ForwardValidationError("Expected a Deprecation")
        names = tuple(dict.fromkeys(_text(a, "alias") for a in aliases))
        if identifier in names:
            raise ForwardValidationError("An alias cannot repeat the identifier")
        entry = ForwardRegistryEntry(
            namespace=self._scope(namespace), kind=kind, identifier=identifier,
            version="1" if version is None else _text(str(version), "version"), value=value,
            period=EffectivePeriod(start=effective_from, end=effective_to), aliases=names, deprecation=deprecation,
            metadata=dict(metadata or {}))
        with self._lock:
            scope = entry.key[:3]
            for alias in names:
                owner = self._aliases.get((entry.namespace, kind, alias))
                if owner not in (None, identifier) or (entry.namespace, kind, alias) in self._entries:
                    raise DuplicateForwardRegistrationError(f"Alias {alias} already names another {kind.value}")
            if identifier in {k[2] for k, v in self._aliases.items() if v != identifier
                              and k[:2] == (entry.namespace, kind)}:
                raise DuplicateForwardRegistrationError(f"{identifier} is already an alias of another {kind.value}")
            versions = self._entries.setdefault(scope, {})
            previous = versions.get(entry.version)
            if previous is not None:
                if policy is DuplicatePolicy.ERROR:
                    raise DuplicateForwardRegistrationError(f"Duplicate registration {entry.qualified_name}")
                if policy is DuplicatePolicy.KEEP:
                    return previous
                if not override:
                    raise DuplicateForwardRegistrationError(
                        f"Replacing {entry.qualified_name} needs override=True")
            versions[entry.version] = entry
            for alias in names:
                self._aliases[(entry.namespace, kind, alias)] = identifier
        return entry

    # ------------------------------------------------------------------ typed helpers

    def register_family(self, family: ForwardFamily, **options):
        return self.register(ForwardEntryKind.FAMILY, family.family_id, family, **options)

    def register_product(self, product, **options):
        return self.register(ForwardEntryKind.PRODUCT, product.product_id, product, **options)

    def register_convention(self, identifier: str, convention, **options):
        return self.register(ForwardEntryKind.CONVENTION, identifier, convention, **options)

    def register_resolver(self, identifier: str, resolver, **options):
        return self.register(ForwardEntryKind.RESOLVER, identifier, resolver, **options)

    def register_generator(self, identifier: str, generator, **options):
        return self.register(ForwardEntryKind.GENERATOR, identifier, generator, **options)

    def register_extension(self, identifier: str, extension, **options):
        return self.register(ForwardEntryKind.EXTENSION, identifier, extension, **options)

    # ------------------------------------------------------------------ lookup

    def canonical(self, kind, name: str, *, namespace=None) -> str:
        """The identifier an alias stands for (or ``name`` itself)."""
        kind, scope = ForwardEntryKind(kind), self._scope(namespace)
        return self._aliases.get((scope, kind, _text(name, "identifier")), name)

    def resolve_entry(self, kind, identifier, *, namespace=None, version=None,
                      effective_date: date | None = None, latest: bool = False) -> ForwardRegistryEntry:
        kind, scope = ForwardEntryKind(kind), self._scope(namespace)
        name = self.canonical(kind, identifier, namespace=scope)
        with self._lock:
            versions = self._entries.get((scope, kind, name), {})
            if version is None:
                candidates = tuple(versions.values())
            else:
                found = versions.get(_text(str(version), "version"))
                candidates = (found,) if found else ()
        matches = [entry for entry in candidates if entry.applies(effective_date)]
        if not matches:
            raise ForwardRegistryLookupError(f"No applicable {kind.value} {scope}:{identifier}")
        if len(matches) > 1 and latest:
            matches = [max(matches, key=lambda item: _version_key(item.version))]
        if len(matches) > 1:
            raise ForwardRegistryLookupError(f"Ambiguous {kind.value} {scope}:{identifier}; give a version or date, "
                                             "or pass latest=True")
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
        except ForwardRegistryLookupError:
            return False
        return True

    def list_entries(self, kind=None, *, namespace=None, include_deprecated: bool = True):
        scope = self._scope(namespace)
        kind = ForwardEntryKind(kind) if kind is not None else None
        with self._lock:
            return tuple(versions[v] for key, versions in sorted(self._entries.items())
                         if key[0] == scope and (kind is None or key[1] is kind)
                         for v in sorted(versions)
                         if include_deprecated or versions[v].deprecation is None)

    def unregister(self, kind, identifier, *, version, namespace=None) -> ForwardRegistryEntry:
        kind, scope = ForwardEntryKind(kind), self._scope(namespace)
        key = (scope, kind, _text(identifier, "identifier"))
        with self._lock:
            versions = self._entries.get(key, {})
            removed = versions.pop(_text(str(version), "version"), None)
            if removed is None:
                raise ForwardRegistryLookupError(f"Unknown registration {scope}:{kind.value}:{identifier}@{version}")
            if not versions:
                del self._entries[key]
                for alias in removed.aliases:
                    self._aliases.pop((scope, kind, alias), None)
            return removed

    # ------------------------------------------------------------------ integration

    def entries(self) -> tuple[ForwardRegistryEntry, ...]:
        """Every entry in every namespace, for export to an instrument-wide registry."""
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

    def get_conventions(self, instrument, *, context):
        """Registered conventions applicable on the instrument's trade date (a convention provider)."""
        return tuple(entry.value for entry in self.list_entries(ForwardEntryKind.CONVENTION)
                     if entry.applies(instrument.trade_date))


__all__ = ["Deprecation", "DuplicateForwardRegistrationError", "DuplicatePolicy", "ForwardEntryKind",
           "ForwardFamily", "ForwardRegistry", "ForwardRegistryEntry", "ForwardRegistryLookupError"]
