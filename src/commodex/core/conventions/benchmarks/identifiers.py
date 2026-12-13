"""Arbitrary user-defined benchmark, provider, and methodology identifiers.

Supports data-provider sockets without requiring Commodex to bundle commercial
benchmark series registries.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import cast

from ...calendar.provenance import freeze_audit_value

__all__ = [
    "BenchmarkId",
    "BenchmarkIdentifierSet",
    "MethodologyId",
    "ProviderId",
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


@dataclass(frozen=True, slots=True, order=True)
class BenchmarkId:
    """Arbitrary user-defined unique benchmark identifier."""

    value: str

    def __post_init__(self) -> None:
        if isinstance(self.value, BenchmarkId):
            object.__setattr__(self, "value", self.value.value)
        else:
            object.__setattr__(self, "value", _text(self.value, "BenchmarkId.value"))

    @classmethod
    def coerce(cls, value: BenchmarkId | str) -> BenchmarkId:
        return value if isinstance(value, cls) else cls(value)

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True, order=True)
class ProviderId:
    """Arbitrary external benchmark provider identifier."""

    value: str

    def __post_init__(self) -> None:
        if isinstance(self.value, ProviderId):
            object.__setattr__(self, "value", self.value.value)
        else:
            object.__setattr__(self, "value", _text(self.value, "ProviderId.value"))

    @classmethod
    def coerce(cls, value: ProviderId | str) -> ProviderId:
        return value if isinstance(value, cls) else cls(value)

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True, order=True)
class MethodologyId:
    """Arbitrary benchmark methodology identifier."""

    value: str

    def __post_init__(self) -> None:
        if isinstance(self.value, MethodologyId):
            object.__setattr__(self, "value", self.value.value)
        else:
            object.__setattr__(self, "value", _text(self.value, "MethodologyId.value"))

    @classmethod
    def coerce(cls, value: MethodologyId | str) -> MethodologyId:
        return value if isinstance(value, cls) else cls(value)

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True)
class BenchmarkIdentifierSet:
    """Extensible mapping between a canonical benchmark ID and external data-provider codes."""

    benchmark_id: BenchmarkId | str
    provider_id: ProviderId | str
    external_codes: Mapping[str, str] = field(default_factory=dict)
    aliases: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "benchmark_id", BenchmarkId.coerce(self.benchmark_id))
        object.__setattr__(self, "provider_id", ProviderId.coerce(self.provider_id))
        if not isinstance(self.external_codes, Mapping):
            raise TypeError("external_codes must be a mapping")
        cleaned_codes = {
            _text(k, "external_codes key"): _text(v, "external_codes value")
            for k, v in self.external_codes.items()
        }
        object.__setattr__(
            self, "external_codes", cast(Mapping[str, str], freeze_audit_value(cleaned_codes))
        )
        aliases = tuple(dict.fromkeys(_text(a, "aliases[]") for a in self.aliases))
        object.__setattr__(self, "aliases", aliases)

    def code_for(self, namespace: str) -> str | None:
        """Look up an external provider symbol/code by namespace key."""
        return self.external_codes.get(_text(namespace, "namespace"))
