"""Thread-safe, versioned catalogue for settlement conventions of any type.

One registry holds :class:`SettlementConvention`, the final, hybrid,
alternative and netting conventions, or third-party types: anything with
``convention_id`` and ``version`` attributes. Entries are keyed by
``(convention_id, version)``. Ids are case-sensitive, matching the generic
convention registry. Aliases map to an id, never to a version.

Lookups without a version must be unambiguous. If the convention has an
``effective_period``, pass ``on`` to select the version in force on that date.
Version labels are never compared to choose a "latest" version.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from threading import RLock
from types import MappingProxyType
from typing import Any

from ..exceptions import (
    AmbiguousConventionError,
    ConventionAliasError,
    ConventionNotFoundError,
    DuplicateConventionError,
)
from ..types import ConventionId, ConventionVersion, EffectivePeriod
from .base import exact_date
from .protocols import VersionedSettlementConvention
from .types import SettlementReference

__all__ = ["SettlementConventionRegistry"]

_Key = tuple[str, str]


def _identity(convention: object) -> _Key:
    if not isinstance(convention, VersionedSettlementConvention):
        raise TypeError("Settlement conventions need convention_id and version attributes")
    return str(ConventionId(str(convention.convention_id))), str(ConventionVersion(str(convention.version)))


def _in_force(convention: object, day: date) -> bool:
    period = getattr(convention, "effective_period", None)
    if period is None:
        return True
    if not isinstance(period, EffectivePeriod):
        raise TypeError("effective_period must be an EffectivePeriod")
    return period.contains(day)


class SettlementConventionRegistry:
    """Isolated catalogue. Create one per desk, test or reference-data load."""

    def __init__(self, conventions: Iterable[Any] = ()) -> None:
        self._lock = RLock()
        self._entries: dict[_Key, Any] = {}
        self._aliases: dict[str, str] = {}
        for convention in conventions:
            self.register(convention)

    # -- writes --------------------------------------------------------------

    def register(self, convention: Any, *, aliases: Iterable[str] = ()) -> None:
        """Add one definition. Re-registering the same ``(id, version)`` is an error."""
        key = _identity(convention)
        if isinstance(aliases, str):
            aliases = (aliases,)
        names = tuple(str(ConventionId(a)) for a in aliases)
        with self._lock:
            if key in self._entries:
                raise DuplicateConventionError(
                    f"Settlement convention {key[0]}@{key[1]} is already registered",
                    convention_id=key[0], requested_version=key[1],
                )
            for name in names:
                if name in self._aliases and self._aliases[name] != key[0]:
                    raise ConventionAliasError(f"Alias {name!r} already points to {self._aliases[name]!r}")
                if any(k[0] == name for k in self._entries) and name != key[0]:
                    raise ConventionAliasError(f"Alias {name!r} collides with a convention id")
            self._entries[key] = convention
            for name in names:
                self._aliases[name] = key[0]

    def unregister(self, convention_id: str, version: str | None = None) -> None:
        """Remove one version, or every version when ``version`` is omitted."""
        cid = self._canonical(convention_id)
        with self._lock:
            keys = [k for k in self._entries if k[0] == cid and (version is None or k[1] == version)]
            if not keys:
                raise ConventionNotFoundError(
                    f"No settlement convention {cid!r}" + (f"@{version}" if version else ""),
                    convention_id=cid, requested_version=version,
                )
            for k in keys:
                del self._entries[k]
            if not any(k[0] == cid for k in self._entries):
                self._aliases = {a: t for a, t in self._aliases.items() if t != cid}

    # -- reads ---------------------------------------------------------------

    def _canonical(self, convention_id: str) -> str:
        cid = str(ConventionId(convention_id))
        with self._lock:
            return self._aliases.get(cid, cid)

    def get(
        self,
        convention_id: str,
        version: str | None = None,
        *,
        on: date | None = None,
        kind: type | tuple[type, ...] | None = None,
    ) -> Any:
        """Return one definition by id (or alias), pinned by version and/or date.

        ``kind`` restricts the match to one or more convention classes.
        """
        cid = self._canonical(convention_id)
        day = None if on is None else exact_date(on, "on")
        with self._lock:
            matches = [
                conv for (k_id, k_ver), conv in sorted(self._entries.items())
                if k_id == cid
                and (version is None or k_ver == str(ConventionVersion(version)))
                and (kind is None or isinstance(conv, kind))
                and (day is None or _in_force(conv, day))
            ]
            available = sorted(k[1] for k in self._entries if k[0] == cid)
        if not matches:
            raise ConventionNotFoundError(
                f"No settlement convention {cid!r} matches"
                + (f" version {version!r}" if version else "")
                + (f" in force on {day.isoformat()}" if day else ""),
                convention_id=cid, requested_version=version, available_versions=available,
            )
        if len(matches) > 1:
            raise AmbiguousConventionError(
                f"{len(matches)} versions of {cid!r} match; pass version or on",
                convention_id=cid,
                candidates=[f"{cid}@{m.version}" for m in matches],
                available_versions=available,
            )
        return matches[0]

    def resolve(self, reference: SettlementReference, *, on: date | None = None) -> Any:
        """Look up a :class:`SettlementReference`, e.g. one carried by an obligation."""
        if not isinstance(reference, SettlementReference):
            raise TypeError("Expected a SettlementReference")
        return self.get(
            str(reference.convention_id),
            None if reference.version is None else str(reference.version),
            on=on,
        )

    def contains(self, convention_id: str, version: str | None = None) -> bool:
        cid = self._canonical(convention_id)
        with self._lock:
            return any(k[0] == cid and (version is None or k[1] == version) for k in self._entries)

    __contains__ = contains

    def versions(self, convention_id: str) -> tuple[str, ...]:
        """Registered version labels, sorted for display only."""
        cid = self._canonical(convention_id)
        with self._lock:
            return tuple(sorted(k[1] for k in self._entries if k[0] == cid))

    def list_conventions(self, *, kind: type | tuple[type, ...] | None = None) -> tuple[Any, ...]:
        """All definitions in ``(id, version)`` order, optionally of one type."""
        with self._lock:
            items = [conv for _, conv in sorted(self._entries.items())]
        return tuple(c for c in items if kind is None or isinstance(c, kind))

    def aliases(self) -> MappingProxyType[str, str]:
        with self._lock:
            return MappingProxyType(dict(self._aliases))

    def copy(self) -> SettlementConventionRegistry:
        """Independent registry with the same entries and aliases."""
        clone = SettlementConventionRegistry()
        with self._lock:
            clone._entries = dict(self._entries)
            clone._aliases = dict(self._aliases)
        return clone

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)
