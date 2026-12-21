"""Registration and discovery of cashflow generators and calculation policies with snapshot support."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from ..specifications.identifiers import _text
from .protocols import CashFlowGenerator

__all__ = (
    "CashFlowGeneratorRegistration",
    "CalculationPolicyRegistration",
    "CashFlowRegistrySnapshot",
    "CashFlowRegistry",
    "DEFAULT_CASHFLOW_REGISTRY",
    "register_cashflow_generator",
    "get_cashflow_generator",
    "discover_cashflow_generators",
    "register_calculation_policy",
    "get_calculation_policy",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class CashFlowGeneratorRegistration:
    """Registered cashflow generator metadata and priority for instrument-type discovery."""

    name: str
    generator: CashFlowGenerator
    instrument_types: tuple[str, ...] = ()
    version: str = "1.0.0"
    priority: int = 100
    description: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _text(self.name, "name"))
        if not isinstance(self.generator, CashFlowGenerator):
            raise TypeError(
                f"generator must implement CashFlowGenerator protocol, got {type(self.generator).__name__}"
            )
        object.__setattr__(self, "instrument_types", tuple(_text(str(t), "instrument_type") for t in self.instrument_types))
        object.__setattr__(self, "version", _text(self.version, "version"))
        if not isinstance(self.priority, int) or isinstance(self.priority, bool):
            raise TypeError("priority must be an int")


@dataclass(frozen=True, slots=True, kw_only=True)
class CalculationPolicyRegistration:
    """Registered calculation policy (rounding, netting, allocation, charge, reconciliation, or custom)."""

    name: str
    policy_kind: str
    policy: Any
    version: str = "1.0.0"
    description: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _text(self.name, "name"))
        object.__setattr__(self, "policy_kind", _text(self.policy_kind, "policy_kind"))
        object.__setattr__(self, "version", _text(self.version, "version"))


@dataclass(frozen=True, kw_only=True)
class CashFlowRegistrySnapshot:
    """Immutable snapshot of a :class:`CashFlowRegistry` for reproducible environments and rollback."""

    generators: Mapping[str, CashFlowGeneratorRegistration] = field(default_factory=lambda: MappingProxyType({}))
    policies: Mapping[str, CalculationPolicyRegistration] = field(default_factory=lambda: MappingProxyType({}))
    aliases: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))


class CashFlowRegistry:
    """Registry for discovering cashflow generators and named calculation policies."""

    def __init__(self) -> None:
        self._generators: dict[str, CashFlowGeneratorRegistration] = {}
        self._policies: dict[str, CalculationPolicyRegistration] = {}
        self._aliases: dict[str, str] = {}

    def register_generator(
        self,
        name: str,
        generator: CashFlowGenerator,
        *,
        instrument_types: tuple[str, ...] = (),
        version: str = "1.0.0",
        priority: int = 100,
        description: str | None = None,
        overwrite: bool = False,
    ) -> CashFlowGeneratorRegistration:
        reg = CashFlowGeneratorRegistration(
            name=name,
            generator=generator,
            instrument_types=instrument_types,
            version=version,
            priority=priority,
            description=description,
        )
        if reg.name in self._generators and not overwrite:
            raise ValueError(f"CashFlowGenerator {reg.name!r} is already registered; pass overwrite=True to replace")
        self._generators[reg.name] = reg
        return reg

    def register_alias(self, alias: str, target_name: str) -> None:
        a = _text(alias, "alias")
        t = _text(target_name, "target_name")
        if t not in self._generators and t not in self._policies:
            raise KeyError(f"Cannot alias unknown registration {t!r}")
        self._aliases[a] = t

    def resolve_alias(self, name: str) -> str:
        seen: set[str] = set()
        curr = name
        while curr in self._aliases:
            if curr in seen:
                raise ValueError(f"Circular registry alias detected involving {curr!r}")
            seen.add(curr)
            curr = self._aliases[curr]
        return curr

    def get_generator(self, name: str) -> CashFlowGenerator:
        canonical = self.resolve_alias(name)
        if canonical not in self._generators:
            raise KeyError(f"Unknown cashflow generator: {name!r}")
        return self._generators[canonical].generator

    def list_generators(self) -> tuple[CashFlowGeneratorRegistration, ...]:
        return tuple(self._generators.values())

    def discover_generators(self, *, instrument_type: str | None = None) -> tuple[CashFlowGeneratorRegistration, ...]:
        """Return matching generator registrations ordered by ascending priority (lower = preferred)."""
        if instrument_type is None:
            matches = list(self._generators.values())
        else:
            matches = [
                reg
                for reg in self._generators.values()
                if not reg.instrument_types or instrument_type in reg.instrument_types
            ]
        return tuple(sorted(matches, key=lambda r: (r.priority, r.name)))

    def resolve_generator_for(self, instrument_type: str) -> CashFlowGenerator:
        """Select the uniquely highest-priority generator for `instrument_type`, rejecting ambiguous ties."""
        matches = self.discover_generators(instrument_type=instrument_type)
        if not matches:
            raise KeyError(f"No cashflow generator registered for instrument_type={instrument_type!r}")
        top_priority = matches[0].priority
        tied = [m for m in matches if m.priority == top_priority]
        if len(tied) > 1:
            names = ", ".join(m.name for m in tied)
            raise ValueError(
                f"Ambiguous cashflow generators for instrument_type={instrument_type!r} at priority "
                f"{top_priority}: {names}"
            )
        return tied[0].generator

    def register_policy(
        self,
        name: str,
        policy: Any,
        *,
        policy_kind: str = "custom",
        version: str = "1.0.0",
        description: str | None = None,
        overwrite: bool = False,
    ) -> CalculationPolicyRegistration:
        reg = CalculationPolicyRegistration(
            name=name,
            policy_kind=policy_kind,
            policy=policy,
            version=version,
            description=description,
        )
        if reg.name in self._policies and not overwrite:
            raise ValueError(f"Calculation policy {reg.name!r} is already registered; pass overwrite=True to replace")
        self._policies[reg.name] = reg
        return reg

    def get_policy(self, name: str) -> Any:
        canonical = self.resolve_alias(name)
        if canonical not in self._policies:
            raise KeyError(f"Unknown calculation policy: {name!r}")
        return self._policies[canonical].policy

    def list_policies(self, *, policy_kind: str | None = None) -> tuple[CalculationPolicyRegistration, ...]:
        if policy_kind is None:
            return tuple(self._policies.values())
        return tuple(p for p in self._policies.values() if p.policy_kind == policy_kind)

    def create_snapshot(self) -> CashFlowRegistrySnapshot:
        return CashFlowRegistrySnapshot(
            generators=MappingProxyType(dict(self._generators)),
            policies=MappingProxyType(dict(self._policies)),
            aliases=MappingProxyType(dict(self._aliases)),
        )

    def restore_snapshot(self, snapshot: CashFlowRegistrySnapshot) -> None:
        if not isinstance(snapshot, CashFlowRegistrySnapshot):
            raise TypeError(f"Expected CashFlowRegistrySnapshot, got {type(snapshot).__name__}")
        self._generators = dict(snapshot.generators)
        self._policies = dict(snapshot.policies)
        self._aliases = dict(snapshot.aliases)


DEFAULT_CASHFLOW_REGISTRY = CashFlowRegistry()


def register_cashflow_generator(
    name: str,
    generator: CashFlowGenerator,
    *,
    instrument_types: tuple[str, ...] = (),
    version: str = "1.0.0",
    priority: int = 100,
    description: str | None = None,
    overwrite: bool = False,
) -> CashFlowGeneratorRegistration:
    return DEFAULT_CASHFLOW_REGISTRY.register_generator(
        name,
        generator,
        instrument_types=instrument_types,
        version=version,
        priority=priority,
        description=description,
        overwrite=overwrite,
    )


def get_cashflow_generator(name: str) -> CashFlowGenerator:
    return DEFAULT_CASHFLOW_REGISTRY.get_generator(name)


def discover_cashflow_generators(*, instrument_type: str | None = None) -> tuple[CashFlowGeneratorRegistration, ...]:
    return DEFAULT_CASHFLOW_REGISTRY.discover_generators(instrument_type=instrument_type)


def register_calculation_policy(
    name: str,
    policy: Any,
    *,
    policy_kind: str = "custom",
    version: str = "1.0.0",
    description: str | None = None,
    overwrite: bool = False,
) -> CalculationPolicyRegistration:
    return DEFAULT_CASHFLOW_REGISTRY.register_policy(
        name,
        policy,
        policy_kind=policy_kind,
        version=version,
        description=description,
        overwrite=overwrite,
    )


def get_calculation_policy(name: str) -> Any:
    return DEFAULT_CASHFLOW_REGISTRY.get_policy(name)
