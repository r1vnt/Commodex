"""Versioned Payoff Registry separating payoff types, configured definitions, and evaluations.

Distinguishes three separate objects:
1. Registered mathematical payoff type / trusted implementation (:class:`RegisteredPayoffImplementation`)
2. Configured payoff definition (:class:`RegisteredPayoffRecord` wrapping :class:`PayoffDefinition`)
3. Individual evaluations (produced independently by evaluators, never stored as mutable registry state)

All executable implementations must be explicitly trusted application code. External config
files may reference allowlisted implementation IDs or declarative expressions only.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from types import MappingProxyType
from typing import Any

from ...core.conventions.types import EffectivePeriod
from ..specifications.identifiers import _text
from .enums import PayoffType
from .exceptions import (
    AmbiguousPayoffResolutionError,
    PayoffAliasCycleError,
    PayoffNotFoundError,
    PayoffRegistrationError,
    UntrustedImplementationError,
)
from .expressions.functions import FunctionRegistry, RegisteredFunctionSpec
from .protocols import PayoffDefinitionProvider, PayoffResolutionContext
from .types import PayoffDefinition, _freeze_mapping, _opt_text, _opt_utc

__all__ = (
    "RegisteredPayoffRecord",
    "RegisteredPayoffImplementation",
    "RegisteredEvaluatorEntry",
    "PayoffRegistrySnapshot",
    "PayoffRegistry",
    "DEFAULT_PAYOFF_REGISTRY",
    "register_payoff",
    "register_payoffs",
    "get_payoff",
    "contains_payoff",
    "list_payoffs",
    "register_payoff_alias",
    "resolve_payoff_alias",
    "register_implementation",
    "register_expression_function",
    "register_evaluator",
    "register_provider",
    "get_effective_version",
    "create_snapshot",
    "restore_snapshot",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RegisteredPayoffRecord:
    """Versioned registration of a configured :class:`PayoffDefinition` (distinct from payoff type & evaluation)."""

    definition: PayoffDefinition
    published_at: datetime | None = None
    specification_references: tuple[str, ...] = ()
    capabilities: frozenset[str] = frozenset()
    is_custom: bool = False
    implementation_id: str | None = None
    provider_id: str = "registry"

    def __post_init__(self) -> None:
        if not isinstance(self.definition, PayoffDefinition):
            raise TypeError("definition must be a PayoffDefinition")
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(
            self, "specification_references", tuple(_text(s, "specification_reference") for s in self.specification_references)
        )
        object.__setattr__(self, "capabilities", frozenset(str(c) for c in self.capabilities))
        object.__setattr__(self, "implementation_id", _opt_text(self.implementation_id, "implementation_id"))
        object.__setattr__(self, "provider_id", _text(self.provider_id, "provider_id"))

    @property
    def payoff_id(self) -> str:
        return str(self.definition.payoff_id)

    @property
    def version(self) -> str:
        return self.definition.version

    @property
    def effective_period(self) -> EffectivePeriod | None:
        return self.definition.effective_period


@dataclass(frozen=True, slots=True, kw_only=True)
class RegisteredPayoffImplementation:
    """Trusted application-code mathematical payoff type / implementation factory."""

    implementation_id: str
    payoff_type: PayoffType
    implementation: Callable[..., Any]
    version: str = "1.0"
    capabilities: frozenset[str] = frozenset()
    specification_references: tuple[str, ...] = ()
    effective_period: EffectivePeriod | None = None
    published_at: datetime | None = None
    priority: int = 0
    trusted: bool = True
    parameter_constraints: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "implementation_id", _text(self.implementation_id, "implementation_id"))
        pt = self.payoff_type if isinstance(self.payoff_type, PayoffType) else PayoffType(str(self.payoff_type))
        object.__setattr__(self, "payoff_type", pt)
        if self.trusted is not True:
            raise UntrustedImplementationError(
                f"Implementation {self.implementation_id!r} cannot be registered with trusted=False; "
                "registered executable implementations must be trusted application code"
            )
        if not callable(self.implementation):
            raise TypeError(f"Implementation {self.implementation_id!r} must be callable")
        object.__setattr__(self, "version", _text(self.version, "version"))
        object.__setattr__(self, "capabilities", frozenset(str(c) for c in self.capabilities))
        object.__setattr__(
            self, "specification_references", tuple(_text(s, "specification_reference") for s in self.specification_references)
        )
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(
            self, "parameter_constraints", _freeze_mapping(self.parameter_constraints, "parameter_constraints")
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class RegisteredEvaluatorEntry:
    """Registered custom evaluator keyed by evaluator_id / target payoff_type."""

    evaluator_id: str
    evaluator: Any
    payoff_types: tuple[PayoffType, ...] = ()
    capabilities: frozenset[str] = frozenset()
    trusted: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "evaluator_id", _text(self.evaluator_id, "evaluator_id"))
        if self.trusted is not True:
            raise UntrustedImplementationError(
                f"Evaluator {self.evaluator_id!r} must be trusted application code"
            )
        pts = tuple(p if isinstance(p, PayoffType) else PayoffType(str(p)) for p in self.payoff_types)
        object.__setattr__(self, "payoff_types", pts)
        object.__setattr__(self, "capabilities", frozenset(str(c) for c in self.capabilities))


@dataclass(frozen=True, kw_only=True)
class PayoffRegistrySnapshot:
    """Immutable point-in-time snapshot of a :class:`PayoffRegistry` for deterministic restore/replay."""

    snapshot_id: str
    created_at: datetime | None = None
    definitions: tuple[RegisteredPayoffRecord, ...] = ()
    aliases: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    implementations: tuple[RegisteredPayoffImplementation, ...] = ()
    expression_functions: Mapping[str, Callable[..., Any]] = field(default_factory=lambda: MappingProxyType({}))
    evaluators: tuple[RegisteredEvaluatorEntry, ...] = ()
    providers: tuple[PayoffDefinitionProvider, ...] = ()
    function_specs: tuple[RegisteredFunctionSpec, ...] | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "snapshot_id", _text(self.snapshot_id, "snapshot_id"))
        object.__setattr__(self, "created_at", _opt_utc(self.created_at, "created_at"))
        object.__setattr__(self, "definitions", tuple(self.definitions))
        object.__setattr__(self, "aliases", MappingProxyType(dict(self.aliases)))
        object.__setattr__(self, "implementations", tuple(self.implementations))
        object.__setattr__(self, "expression_functions", MappingProxyType(dict(self.expression_functions)))
        object.__setattr__(self, "evaluators", tuple(self.evaluators))
        object.__setattr__(self, "providers", tuple(self.providers))
        if self.function_specs is not None:
            object.__setattr__(self, "function_specs", tuple(self.function_specs))


class PayoffRegistry:
    """Versioned registry managing payoff definitions, aliases, trusted implementations, evaluators, and providers."""

    def __init__(self, *, function_registry: FunctionRegistry | None = None) -> None:
        self._definitions: dict[str, dict[str, RegisteredPayoffRecord]] = {}
        self._aliases: dict[str, str] = {}
        self._implementations: dict[tuple[str, str], RegisteredPayoffImplementation] = {}
        self._evaluators: dict[str, RegisteredEvaluatorEntry] = {}
        self._providers: dict[str, PayoffDefinitionProvider] = {}
        self._expression_functions: dict[str, Callable[..., Any]] = {}
        self._function_registry: FunctionRegistry = (
            function_registry if function_registry is not None else FunctionRegistry(include_defaults=True)
        )

    # ------------------------------------------------------------------
    # Definitions
    # ------------------------------------------------------------------
    def register_payoff(
        self,
        definition: PayoffDefinition,
        *,
        published_at: datetime | None = None,
        specification_references: Iterable[str] = (),
        capabilities: Iterable[str] = (),
        is_custom: bool = False,
        implementation_id: str | None = None,
        overwrite: bool = False,
    ) -> RegisteredPayoffRecord:
        """Register a versioned :class:`PayoffDefinition`."""
        if not isinstance(definition, PayoffDefinition):
            raise TypeError(f"Expected PayoffDefinition, got {type(definition).__name__}")
        configured = definition.parameters.get("implementation_id")
        if configured is not None and implementation_id not in (None, configured):
            raise PayoffRegistrationError("Conflicting implementation IDs")
        implementation_id = configured if implementation_id is None else implementation_id
        if implementation_id is not None and not self.is_implementation_allowlisted(implementation_id):
            raise UntrustedImplementationError(
                f"Payoff definition {definition.payoff_id!r} references un-allowlisted implementation_id {implementation_id!r}"
            )
        pid = str(definition.payoff_id)
        ver = definition.version
        if pid in self._aliases:
            raise PayoffRegistrationError(f"Canonical ID {pid!r} already names an alias")
        versions = self._definitions.get(pid, {})
        if ver in versions and not overwrite:
            raise PayoffRegistrationError(f"Payoff {pid!r} version {ver!r} is already registered")
        rec = RegisteredPayoffRecord(
            definition=definition,
            published_at=published_at,
            specification_references=tuple(specification_references),
            capabilities=frozenset(capabilities),
            is_custom=is_custom,
            implementation_id=implementation_id,
        )
        if implementation_id is not None and not any(
            impl.implementation_id == implementation_id and impl.payoff_type == definition.payoff_type
            for impl in self._implementations.values()
        ):
            raise PayoffRegistrationError("Implementation and definition have different payoff types")
        self._definitions.setdefault(pid, {})[ver] = rec
        return rec

    def register_payoffs(
        self,
        definitions: Iterable[PayoffDefinition],
        *,
        published_at: datetime | None = None,
        is_custom: bool = False,
        overwrite: bool = False,
    ) -> tuple[RegisteredPayoffRecord, ...]:
        """Register multiple :class:`PayoffDefinition` entries atomically-validated."""
        staged = PayoffRegistry()
        staged._aliases = self._aliases
        staged._implementations = self._implementations
        staged._definitions = {pid: versions.copy() for pid, versions in self._definitions.items()}
        records = tuple(staged.register_payoff(d, published_at=published_at, is_custom=is_custom,
                                               overwrite=overwrite) for d in definitions)
        self._definitions = staged._definitions
        return records

    def get_payoff(
        self,
        payoff_id: str,
        *,
        version: str | None = None,
        effective_date: date | None = None,
        knowledge_time: datetime | None = None,
        context: PayoffResolutionContext | None = None,
    ) -> PayoffDefinition:
        """Retrieve a registered or provider-supplied :class:`PayoffDefinition`."""
        from .resolution import resolve_payoff_definition

        ctx = context or PayoffResolutionContext()
        if ctx.payoff_id and self.resolve_payoff_alias(ctx.payoff_id) != self.resolve_payoff_alias(payoff_id):
            raise PayoffNotFoundError("Conflicting payoff IDs")
        filters = dict(version=version, effective_date=effective_date, knowledge_time=knowledge_time)
        for key, value in filters.items():
            if value is not None and getattr(ctx, key) not in (None, value):
                raise PayoffNotFoundError(f"Conflicting {key} criteria")
        ctx = replace(ctx, payoff_id=payoff_id, **{k: v for k, v in filters.items() if v is not None})
        return resolve_payoff_definition(ctx, registry=self).definition

    def contains_payoff(self, payoff_id: str, *, version: str | None = None) -> bool:
        """Return ``True`` if ``payoff_id`` (or its alias) is registered (optionally at ``version``)."""
        try:
            canonical = self.resolve_payoff_alias(payoff_id)
        except PayoffAliasCycleError:
            return False
        if canonical not in self._definitions:
            return False
        if version is None:
            return bool(self._definitions[canonical])
        return version in self._definitions[canonical]

    def list_payoffs(
        self,
        *,
        payoff_type: PayoffType | str | None = None,
        include_versions: bool = False,
    ) -> tuple[str, ...]:
        """List registered canonical payoff IDs (or ``payoff_id@version`` strings)."""
        pt = None if payoff_type is None else (payoff_type if isinstance(payoff_type, PayoffType) else PayoffType(str(payoff_type)))
        out: list[str] = []
        for pid in sorted(self._definitions.keys()):
            recs = self._definitions[pid]
            if pt is not None:
                matching = [v for v, r in recs.items() if r.definition.payoff_type is pt]
                if not matching:
                    continue
                if include_versions:
                    for v in sorted(matching):
                        out.append(f"{pid}@{v}")
                else:
                    out.append(pid)
            else:
                if include_versions:
                    for v in sorted(recs.keys()):
                        out.append(f"{pid}@{v}")
                else:
                    out.append(pid)
        return tuple(out)

    def get_records(self, payoff_id: str | None = None) -> tuple[RegisteredPayoffRecord, ...]:
        """Return all registered :class:`RegisteredPayoffRecord` entries (optionally for one canonical ID)."""
        if payoff_id is not None:
            canonical = self.resolve_payoff_alias(payoff_id)
            return tuple(self._definitions.get(canonical, {}).values())
        return tuple(rec for vers in self._definitions.values() for rec in vers.values())

    # ------------------------------------------------------------------
    # Aliases
    # ------------------------------------------------------------------
    def register_payoff_alias(self, alias: str, target_payoff_id: str, *, overwrite: bool = False) -> None:
        """Register an alias pointing to a canonical payoff ID (rejects immediate self-cycles)."""
        a = _text(alias, "alias")
        t = _text(target_payoff_id, "target_payoff_id")
        if a == t:
            raise PayoffAliasCycleError(f"Payoff alias {a!r} cannot target itself")
        if a in self._aliases and not overwrite:
            raise PayoffRegistrationError(f"Payoff alias {a!r} is already registered")
        # Check for cycle before committing
        cur = t
        visited = {a}
        while cur in self._aliases:
            if cur in visited:
                raise PayoffAliasCycleError(f"Registering alias {a!r} -> {t!r} introduces a cycle")
            visited.add(cur)
            cur = self._aliases[cur]
        if cur in visited:
            raise PayoffAliasCycleError(f"Registering alias {a!r} -> {t!r} introduces a cycle")
        if a in self._definitions:
            raise PayoffRegistrationError(f"Alias {a!r} shadows a canonical ID")
        self._aliases[a] = t

    def resolve_payoff_alias(self, payoff_id_or_alias: str) -> str:
        """Resolve an alias chain to its canonical payoff ID, detecting cycles."""
        cur = _text(payoff_id_or_alias, "payoff_id")
        visited: set[str] = set()
        while cur in self._aliases:
            if cur in visited:
                raise PayoffAliasCycleError(f"Cyclic payoff alias detected at {cur!r}")
            visited.add(cur)
            cur = self._aliases[cur]
        return cur

    # ------------------------------------------------------------------
    # Version / Effective-Date / Knowledge-Time Resolution
    # ------------------------------------------------------------------
    def get_effective_version(
        self,
        payoff_id: str,
        *,
        effective_date: date | None = None,
        knowledge_time: datetime | None = None,
    ) -> RegisteredPayoffRecord:
        """Select the unique effective version of ``payoff_id`` for ``effective_date`` and ``knowledge_time``.

        Rejects ambiguity if multiple equally applicable versions cover the same effective date!
        """
        canonical = self.resolve_payoff_alias(payoff_id)
        from .resolution import select_version

        ctx = PayoffResolutionContext(effective_date=effective_date, knowledge_time=knowledge_time)
        return select_version(self.get_records(canonical), replace(ctx, payoff_id=canonical))

    # ------------------------------------------------------------------
    # Trusted Implementations, Expression Functions, Evaluators, Providers
    # ------------------------------------------------------------------
    def register_implementation(
        self,
        implementation_id: str,
        payoff_type: PayoffType | str,
        implementation: Callable[..., Any],
        *,
        version: str = "1.0",
        capabilities: Iterable[str] = (),
        specification_references: Iterable[str] = (),
        effective_period: EffectivePeriod | None = None,
        published_at: datetime | None = None,
        priority: int = 0,
        trusted: bool = True,
        parameter_constraints: Mapping[str, Any] | None = None,
        overwrite: bool = False,
    ) -> RegisteredPayoffImplementation:
        """Register a trusted application-code mathematical payoff implementation."""
        entry = RegisteredPayoffImplementation(
            implementation_id=implementation_id,
            payoff_type=payoff_type,  # type: ignore[arg-type]
            implementation=implementation,
            version=version,
            capabilities=frozenset(capabilities),
            specification_references=tuple(specification_references),
            effective_period=effective_period,
            published_at=published_at,
            priority=priority,
            trusted=trusted,
            parameter_constraints=parameter_constraints or {},
        )
        key = (entry.implementation_id, entry.version)
        if key in self._implementations and not overwrite:
            raise PayoffRegistrationError(f"Implementation {key!r} is already registered")
        self._implementations[key] = entry
        return entry

    def get_implementation(self, implementation_id: str, *, version: str | None = None) -> RegisteredPayoffImplementation:
        key = _text(implementation_id, "implementation_id")
        if not self.is_implementation_allowlisted(key):
            raise PayoffNotFoundError(f"Implementation {key!r} is not registered")
        from .resolution import resolve_payoff_implementation
        return resolve_payoff_implementation(key, registry=self, context=PayoffResolutionContext(version=version)).entry

    def resolve_implementation(
        self, context: PayoffResolutionContext, *, implementation_version: str | None = None,
    ) -> RegisteredPayoffImplementation:
        """Bind a configured definition to trusted code without selecting a numerical backend.

        The definition and implementation have independent version namespaces.
        Registered factories retain their own application-defined calling conventions.
        """
        from .resolution import resolve_payoff_definition, resolve_payoff_implementation

        resolved = resolve_payoff_definition(context, registry=self)
        definition = resolved.definition
        name = resolved.implementation_id
        if name is not None and not self.is_implementation_allowlisted(name):
            raise UntrustedImplementationError(f"Implementation {name!r} is not allowlisted")
        criteria = replace(context, version=implementation_version, payoff_type=definition.payoff_type,
                           contractual_parameters=definition.parameters, required_capabilities=frozenset())
        return resolve_payoff_implementation(name or definition.payoff_type,
                                             context=criteria, registry=self).entry

    def list_implementations(self, *, payoff_type: PayoffType | str | None = None) -> tuple[RegisteredPayoffImplementation, ...]:
        if payoff_type is None:
            return tuple(self._implementations.values())
        pt = payoff_type if isinstance(payoff_type, PayoffType) else PayoffType(str(payoff_type))
        return tuple(impl for impl in self._implementations.values() if impl.payoff_type is pt)

    def is_implementation_allowlisted(self, implementation_id: str) -> bool:
        return any(name == implementation_id for name, _ in self._implementations)

    def register_expression_function(
        self,
        name: str,
        func: Callable[..., Any],
        *,
        min_args: int = 0,
        max_args: int | None = None,
        trusted: bool = True,
        overwrite: bool = False,
    ) -> None:
        """Register a trusted pure mathematical function for declarative payoff expressions."""
        if trusted is not True:
            raise UntrustedImplementationError(f"Expression function {name!r} must be trusted application code")
        key = _text(name, "name")
        if key in self._expression_functions and not overwrite:
            raise PayoffRegistrationError(f"Expression function {key!r} is already registered")
        spec = RegisteredFunctionSpec(name=key, fn=func, min_args=min_args, max_args=max_args)
        self._function_registry.register(spec, overwrite=overwrite)
        self._expression_functions[key] = func

    @property
    def function_registry(self) -> FunctionRegistry:
        return self._function_registry

    def register_evaluator(
        self,
        evaluator_id: str,
        evaluator: Any,
        *,
        payoff_types: Iterable[PayoffType | str] = (),
        capabilities: Iterable[str] = (),
        trusted: bool = True,
        overwrite: bool = False,
    ) -> RegisteredEvaluatorEntry:
        """Register a trusted custom evaluator."""
        entry = RegisteredEvaluatorEntry(
            evaluator_id=evaluator_id,
            evaluator=evaluator,
            payoff_types=tuple(payoff_types),  # type: ignore[arg-type]
            capabilities=frozenset(capabilities),
            trusted=trusted,
        )
        if entry.evaluator_id in self._evaluators and not overwrite:
            raise PayoffRegistrationError(f"Evaluator {entry.evaluator_id!r} is already registered")
        self._evaluators[entry.evaluator_id] = entry
        return entry

    def get_evaluator(self, evaluator_id: str) -> RegisteredEvaluatorEntry:
        key = _text(evaluator_id, "evaluator_id")
        if key not in self._evaluators:
            raise PayoffNotFoundError(f"Evaluator {key!r} is not registered")
        return self._evaluators[key]

    def register_provider(
        self,
        provider: PayoffDefinitionProvider,
        *,
        overwrite: bool = False,
    ) -> str:
        """Register an external :class:`PayoffDefinitionProvider` socket."""
        if not isinstance(provider, PayoffDefinitionProvider) or not callable(provider.get_payoff_definition):
            raise TypeError(f"Provider must satisfy PayoffDefinitionProvider protocol (got {type(provider).__name__})")
        pid = _text(provider.provider_id, "provider_id")
        if pid == "registry" or getattr(provider, "_registry", None) is self:
            raise PayoffRegistrationError("Reserved provider ID or self-referencing registry")
        if pid in self._providers and not overwrite:
            raise PayoffRegistrationError(f"Provider {pid!r} is already registered")
        self._providers[pid] = provider
        return pid

    def get_providers(self) -> tuple[PayoffDefinitionProvider, ...]:
        return tuple(self._providers.values())

    # ------------------------------------------------------------------
    # Snapshots
    # ------------------------------------------------------------------
    def create_snapshot(
        self,
        *,
        snapshot_id: str = "registry_snapshot",
        created_at: datetime | None = None,
    ) -> PayoffRegistrySnapshot:
        """Create an immutable snapshot of all definitions, aliases, implementations, evaluators, and providers."""
        return PayoffRegistrySnapshot(
            snapshot_id=snapshot_id,
            created_at=created_at,
            definitions=self.get_records(),
            aliases=dict(self._aliases),
            implementations=tuple(self._implementations.values()),
            expression_functions=dict(self._expression_functions),
            function_specs=tuple(self._function_registry.get(name) for name in self._function_registry.list_names()),
            evaluators=tuple(self._evaluators.values()),
            providers=tuple(self._providers.values()),
        )

    def restore_snapshot(self, snapshot: PayoffRegistrySnapshot) -> None:
        """Restore this registry cleanly to the exact state captured in ``snapshot``."""
        if not isinstance(snapshot, PayoffRegistrySnapshot):
            raise TypeError(f"Expected PayoffRegistrySnapshot, got {type(snapshot).__name__}")
        functions = FunctionRegistry(include_defaults=snapshot.function_specs is None)
        if snapshot.function_specs is None:
            for name, fn in snapshot.expression_functions.items():
                functions.register(RegisteredFunctionSpec(name=name, fn=fn, min_args=0), overwrite=True)
        else:
            for spec in snapshot.function_specs:
                functions.register(spec)
        staged = PayoffRegistry(function_registry=functions)
        staged._expression_functions = dict(snapshot.expression_functions)
        for impl in snapshot.implementations:
            staged._implementations[impl.implementation_id, impl.version] = impl
        for rec in snapshot.definitions:
            staged.register_payoff(rec.definition, published_at=rec.published_at,
                                   specification_references=rec.specification_references,
                                   capabilities=rec.capabilities, is_custom=rec.is_custom,
                                   implementation_id=rec.implementation_id)
        for alias, target in snapshot.aliases.items():
            staged.register_payoff_alias(alias, target)
        for ev in snapshot.evaluators:
            staged._evaluators[ev.evaluator_id] = ev
        for prov in snapshot.providers:
            staged.register_provider(prov)
        self.__dict__.update(vars(staged))


DEFAULT_PAYOFF_REGISTRY = PayoffRegistry()


def register_payoff(
    definition: PayoffDefinition,
    *,
    registry: PayoffRegistry | None = None,
    **kwargs: Any,
) -> RegisteredPayoffRecord:
    return (registry or DEFAULT_PAYOFF_REGISTRY).register_payoff(definition, **kwargs)


def register_payoffs(
    definitions: Iterable[PayoffDefinition],
    *,
    registry: PayoffRegistry | None = None,
    **kwargs: Any,
) -> tuple[RegisteredPayoffRecord, ...]:
    return (registry or DEFAULT_PAYOFF_REGISTRY).register_payoffs(definitions, **kwargs)


def get_payoff(
    payoff_id: str,
    *,
    registry: PayoffRegistry | None = None,
    **kwargs: Any,
) -> PayoffDefinition:
    return (registry or DEFAULT_PAYOFF_REGISTRY).get_payoff(payoff_id, **kwargs)


def contains_payoff(
    payoff_id: str,
    *,
    version: str | None = None,
    registry: PayoffRegistry | None = None,
) -> bool:
    return (registry or DEFAULT_PAYOFF_REGISTRY).contains_payoff(payoff_id, version=version)


def list_payoffs(
    *,
    payoff_type: PayoffType | str | None = None,
    include_versions: bool = False,
    registry: PayoffRegistry | None = None,
) -> tuple[str, ...]:
    return (registry or DEFAULT_PAYOFF_REGISTRY).list_payoffs(
        payoff_type=payoff_type,
        include_versions=include_versions,
    )


def register_payoff_alias(
    alias: str,
    target_payoff_id: str,
    *,
    overwrite: bool = False,
    registry: PayoffRegistry | None = None,
) -> None:
    (registry or DEFAULT_PAYOFF_REGISTRY).register_payoff_alias(alias, target_payoff_id, overwrite=overwrite)


def resolve_payoff_alias(
    payoff_id_or_alias: str,
    *,
    registry: PayoffRegistry | None = None,
) -> str:
    return (registry or DEFAULT_PAYOFF_REGISTRY).resolve_payoff_alias(payoff_id_or_alias)


def register_implementation(
    implementation_id: str,
    payoff_type: PayoffType | str,
    implementation: Callable[..., Any],
    *,
    registry: PayoffRegistry | None = None,
    **kwargs: Any,
) -> RegisteredPayoffImplementation:
    return (registry or DEFAULT_PAYOFF_REGISTRY).register_implementation(
        implementation_id, payoff_type, implementation, **kwargs
    )


def register_expression_function(
    name: str,
    func: Callable[..., Any],
    *,
    trusted: bool = True,
    min_args: int = 0,
    max_args: int | None = None,
    overwrite: bool = False,
    registry: PayoffRegistry | None = None,
) -> None:
    (registry or DEFAULT_PAYOFF_REGISTRY).register_expression_function(
        name, func, min_args=min_args, max_args=max_args, trusted=trusted, overwrite=overwrite
    )


def register_evaluator(
    evaluator_id: str,
    evaluator: Any,
    *,
    registry: PayoffRegistry | None = None,
    **kwargs: Any,
) -> RegisteredEvaluatorEntry:
    return (registry or DEFAULT_PAYOFF_REGISTRY).register_evaluator(evaluator_id, evaluator, **kwargs)


def register_provider(
    provider: PayoffDefinitionProvider,
    *,
    overwrite: bool = False,
    registry: PayoffRegistry | None = None,
) -> str:
    return (registry or DEFAULT_PAYOFF_REGISTRY).register_provider(provider, overwrite=overwrite)


def get_effective_version(
    payoff_id: str,
    *,
    effective_date: date | None = None,
    knowledge_time: datetime | None = None,
    registry: PayoffRegistry | None = None,
) -> RegisteredPayoffRecord:
    return (registry or DEFAULT_PAYOFF_REGISTRY).get_effective_version(
        payoff_id, effective_date=effective_date, knowledge_time=knowledge_time
    )


def create_snapshot(
    *,
    snapshot_id: str = "registry_snapshot",
    created_at: datetime | None = None,
    registry: PayoffRegistry | None = None,
) -> PayoffRegistrySnapshot:
    return (registry or DEFAULT_PAYOFF_REGISTRY).create_snapshot(
        snapshot_id=snapshot_id, created_at=created_at
    )


def restore_snapshot(
    snapshot: PayoffRegistrySnapshot,
    *,
    registry: PayoffRegistry | None = None,
) -> None:
    (registry or DEFAULT_PAYOFF_REGISTRY).restore_snapshot(snapshot)
