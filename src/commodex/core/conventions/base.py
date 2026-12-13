"""Lightweight abstract base classes and behavioural guarantees for conventions.

This module intentionally stays thin and avoids embedding family-specific
settlement, pricing, delivery, or day-count calculation engines. Core types
such as :class:`ConventionSpec` and :class:`ConventionReference` are reused
directly from :mod:`commodex.core.conventions.types`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from datetime import date, datetime
from types import MappingProxyType
from typing import Any, Self, cast

from ..calendar.provenance import freeze_audit_value
from ..calendar.types import UTCTimestamp
from ..units.registry import parse_unit
from .enums import ConventionFamily, ConventionStatus
from .overrides import (
    ConventionOverride as RichConventionOverride,
    OverridePolicyConfig,
    apply_override,
)
from .serialisation import (
    fingerprint as compute_fingerprint,
    from_dict as _deserialise_dict,
    to_dict as _serialise_dict,
)
from .types import (
    ConventionContext,
    ConventionId,
    ConventionMetadata,
    ConventionOverride as CoreConventionOverride,
    ConventionReference,
    ConventionSpec,
    ConventionVersion,
    EffectivePeriod,
)
from .validation import validate_convention

__all__ = [
    "BaseConvention",
    "CalendarDependentConvention",
    "CompositeConvention",
    "ContextualConvention",
    "ConventionDependencies",
    "ConventionReference",
    "ConventionResult",
    "ConventionSpec",
    "ParameterizedConvention",
    "UnitAwareConvention",
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class ConventionDependencies:
    """Declarative dependency manifest for calendars, units, and referenced conventions."""

    calendar_ids: tuple[str, ...] = ()
    unit_expressions: tuple[str, ...] = ()
    references: tuple[ConventionReference, ...] = ()

    def __post_init__(self) -> None:
        cals = tuple(dict.fromkeys(_text(c, "calendar_ids[]") for c in self.calendar_ids))
        units = tuple(dict.fromkeys(_text(u, "unit_expressions[]") for u in self.unit_expressions))
        refs = tuple(self.references)
        if any(not isinstance(r, ConventionReference) for r in refs):
            raise TypeError("references must contain ConventionReference instances")
        object.__setattr__(self, "calendar_ids", cals)
        object.__setattr__(self, "unit_expressions", units)
        object.__setattr__(self, "references", refs)

    def merge(self, other: ConventionDependencies) -> ConventionDependencies:
        if not isinstance(other, ConventionDependencies):
            raise TypeError("Expected ConventionDependencies")
        return ConventionDependencies(
            calendar_ids=(*self.calendar_ids, *other.calendar_ids),
            unit_expressions=(*self.unit_expressions, *other.unit_expressions),
            references=tuple(dict.fromkeys((*self.references, *other.references))),
        )


@dataclass(frozen=True, kw_only=True)
class BaseConvention(ABC):
    """Common immutable interface for commodity market conventions.

    Effective periods follow the half-open convention ``[effective_from, effective_to)``.
    Subclasses declare validation logic via :meth:`validate` and are never forced to
    implement a generic ``calculate()`` method.
    """

    convention_id: str
    version: str
    family: ConventionFamily
    effective_from: date | None = None
    effective_to: date | None = None
    status: ConventionStatus = ConventionStatus.ACTIVE
    metadata: ConventionMetadata = field(default_factory=ConventionMetadata)
    parameters: Mapping[str, object] = field(default_factory=dict)
    required_context: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", str(ConventionId(self.convention_id)))
        object.__setattr__(self, "version", str(ConventionVersion(self.version)))
        object.__setattr__(self, "family", ConventionFamily(self.family))
        if self.effective_from is not None and type(self.effective_from) is not date:
            raise TypeError("effective_from must be an exact date")
        if self.effective_to is not None and type(self.effective_to) is not date:
            raise TypeError("effective_to must be an exact date")
        if (
            self.effective_from is not None
            and self.effective_to is not None
            and self.effective_from >= self.effective_to
        ):
            raise ValueError(
                "Half-open effective period [effective_from, effective_to) requires effective_from < effective_to"
            )
        object.__setattr__(self, "status", ConventionStatus(self.status))
        if not isinstance(self.metadata, ConventionMetadata):
            raise TypeError("metadata must be ConventionMetadata")
        object.__setattr__(self, "parameters", _freeze(self.parameters))
        if isinstance(self.required_context, str):
            raise TypeError("required_context must be a collection of field names, not str")
        object.__setattr__(
            self,
            "required_context",
            frozenset(_text(k, "required_context[]") for k in self.required_context),
        )

    @property
    def reference(self) -> ConventionReference:
        return ConventionReference(self.convention_id, self.version)

    @abstractmethod
    def validate(self, context: ConventionContext | None = None) -> None:
        """Validate the convention definition and optional execution context."""

    def is_effective(self, effective_date: date | None) -> bool:
        """Check half-open effectivity ``[effective_from, effective_to)``."""
        if effective_date is None:
            return self.effective_from is None and self.effective_to is None
        if type(effective_date) is not date:
            raise TypeError("effective_date must be an exact date")
        if self.effective_from is not None and effective_date < self.effective_from:
            return False
        if self.effective_to is not None and effective_date >= self.effective_to:
            return False
        return True

    def is_applicable(self, context: ConventionContext) -> bool:
        """Determine whether this convention applies to ``context``."""
        if not isinstance(context, ConventionContext):
            raise TypeError("context must be a ConventionContext")
        if self.status is ConventionStatus.WITHDRAWN:
            return False
        if not self.is_effective(context.effective_date):
            return False
        for field_name in self.get_required_context():
            if not getattr(context, field_name, None):
                return False
        return True

    def is_deprecated(self) -> bool:
        """Return True if this convention is deprecated, superseded, or withdrawn."""
        return self.status in (
            ConventionStatus.DEPRECATED,
            ConventionStatus.SUPERSEDED,
            ConventionStatus.WITHDRAWN,
        )

    def get_dependencies(self) -> ConventionDependencies:
        """Declare required calendars, unit expressions, and referenced conventions."""
        cal_id = self.parameters.get("calendar_id")
        cals = (str(cal_id),) if isinstance(cal_id, str) and cal_id.strip() else ()
        return ConventionDependencies(calendar_ids=cals)

    def get_required_context(self) -> frozenset[str]:
        """Return the set of :class:`ConventionContext` field names required by this convention."""
        return self.required_context

    def get_metadata(self) -> ConventionMetadata:
        """Return immutable provenance metadata for this convention."""
        return self.metadata

    def to_spec(self) -> ConventionSpec:
        """Project this convention into an immutable :class:`ConventionSpec` for registry storage."""
        return ConventionSpec(
            convention_id=self.convention_id,
            family=self.family,
            version=self.version,
            parameters=dict(self.parameters),
            effective_period=EffectivePeriod(start=self.effective_from, end=self.effective_to),
            required_context=self.get_required_context(),
            metadata=self.metadata,
        )

    def with_parameters(self, **updates: object) -> Self:
        """Return a validated immutable copy with merged parameter updates."""
        merged = {**self.parameters, **updates}
        updated = replace(self, parameters=merged)
        updated.validate()
        return updated

    def with_override(
        self,
        override: RichConventionOverride | CoreConventionOverride,
        *,
        policy: OverridePolicyConfig | None = None,
        effective_date: date | None = None,
        as_of: datetime | UTCTimestamp | None = None,
    ) -> Self:
        """Apply a controlled override non-destructively and return a new validated instance."""
        if isinstance(override, CoreConventionOverride):
            if override.target not in (
                self.reference,
                ConventionReference(self.convention_id),
            ):
                raise ValueError("Override targets a different convention")
            unknown = set(override.changes.keys()) - set(self.parameters.keys())
            if unknown:
                raise ValueError(f"Unknown override parameters: {sorted(unknown)}")
            return self.with_parameters(**override.changes)
        if isinstance(override, RichConventionOverride):
            res = apply_override(
                self.to_spec(),
                override,
                policy=policy,
                effective_date=effective_date,
                as_of=as_of,
            )
            updated = replace(self, parameters=dict(res.resolved_convention.parameters))
            updated.validate()
            return updated
        raise TypeError("Expected ConventionOverride")

    def to_dict(self) -> dict[str, Any]:
        """Serialise this convention into a portable lossless dictionary."""
        return {
            "convention_type": f"{type(self).__module__}.{type(self).__qualname__}",
            "fields": {
                f.name: _serialise_dict(getattr(self, f.name))
                for f in fields(self)
                if f.init
            },
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Reconstruct an instance of ``cls`` losslessly from a dictionary."""
        if not isinstance(data, Mapping):
            raise TypeError("data must be a Mapping")
        raw_fields = data.get("fields", data)
        if not isinstance(raw_fields, Mapping):
            raise TypeError("Expected a mapping of fields")
        init_names = {f.name for f in fields(cls) if f.init}
        unknown = set(raw_fields.keys()) - init_names
        if unknown:
            raise ValueError(f"Unknown fields {sorted(unknown)} for {cls.__name__}")
        kwargs = {name: _deserialise_dict(val) for name, val in raw_fields.items()}
        instance = cls(**kwargs)
        instance.validate()
        return instance

    def fingerprint(self) -> str:
        """Return a deterministic SHA-256 content fingerprint."""
        return compute_fingerprint(self.to_dict())

    def equivalent_to(self, other: object) -> bool:
        """Return True iff ``other`` is the same convention type with identical canonical fingerprint."""
        if type(other) is not type(self):
            return False
        assert isinstance(other, BaseConvention)
        return self.fingerprint() == other.fingerprint()


@dataclass(frozen=True, kw_only=True)
class ParameterizedConvention(BaseConvention):
    """Parameter-driven declarative convention enforcing required parameter keys."""

    required_parameters: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        super().__post_init__()
        if isinstance(self.required_parameters, str):
            raise TypeError("required_parameters must be a collection of names, not str")
        object.__setattr__(
            self,
            "required_parameters",
            frozenset(_text(k, "required_parameters[]") for k in self.required_parameters),
        )

    def validate(self, context: ConventionContext | None = None) -> None:
        missing = sorted(k for k in self.required_parameters if k not in self.parameters)
        if missing:
            raise ValueError(
                f"{self.convention_id}: missing required parameters {', '.join(missing)}"
            )
        validate_convention(self.to_spec(), context=context)


@dataclass(frozen=True, kw_only=True)
class CompositeConvention(BaseConvention):
    """Convention composed of named child conventions or references (no deep inheritance)."""

    components: Mapping[str, BaseConvention | ConventionReference] = field(default_factory=dict)

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.components, Mapping):
            raise TypeError("components must be a Mapping")
        cleaned: dict[str, BaseConvention | ConventionReference] = {}
        for role, comp in self.components.items():
            key = _text(role, "components key")
            if not isinstance(comp, (BaseConvention, ConventionReference)):
                raise TypeError(
                    f"Component {key!r} must be BaseConvention or ConventionReference, got {type(comp).__name__}"
                )
            cleaned[key] = comp
        object.__setattr__(self, "components", MappingProxyType(cleaned))

    def get_dependencies(self) -> ConventionDependencies:
        deps = super().get_dependencies()
        refs: list[ConventionReference] = list(deps.references)
        for comp in self.components.values():
            if isinstance(comp, ConventionReference):
                refs.append(comp)
            else:
                refs.append(comp.reference)
                deps = deps.merge(comp.get_dependencies())
        return deps.merge(ConventionDependencies(references=tuple(refs)))

    def validate(self, context: ConventionContext | None = None) -> None:
        if not self.components:
            raise ValueError(f"{self.convention_id}: CompositeConvention requires at least one component")
        for role, comp in self.components.items():
            if isinstance(comp, BaseConvention):
                if comp.convention_id == self.convention_id:
                    raise ValueError(f"Self-referential component {role!r} in {self.convention_id}")
                comp.validate(context)


@dataclass(frozen=True, kw_only=True)
class ContextualConvention(BaseConvention):
    """Convention requiring explicit :class:`ConventionContext` fields for evaluation."""

    require_context_on_validate: bool = False

    def __post_init__(self) -> None:
        super().__post_init__()
        if type(self.require_context_on_validate) is not bool:
            raise TypeError("require_context_on_validate must be bool")
        if not self.required_context:
            raise ValueError(
                f"{self.convention_id}: ContextualConvention must declare at least one required_context field"
            )

    def validate(self, context: ConventionContext | None = None) -> None:
        if context is None:
            if self.require_context_on_validate:
                raise ValueError(
                    f"{self.convention_id}: ConventionContext is required ({sorted(self.required_context)})"
                )
            return
        if not isinstance(context, ConventionContext):
            raise TypeError("context must be a ConventionContext")
        missing = sorted(k for k in self.required_context if not getattr(context, k, None))
        if missing:
            raise ValueError(
                f"{self.convention_id}: missing required context fields {', '.join(missing)}"
            )


@dataclass(frozen=True, kw_only=True)
class CalendarDependentConvention(BaseConvention):
    """Convention declaring explicit references to Commodex Calendar infrastructure."""

    calendar_ids: tuple[str, ...] = ()
    calendar_version: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        cals = tuple(dict.fromkeys(_text(c, "calendar_ids[]") for c in self.calendar_ids))
        object.__setattr__(self, "calendar_ids", cals)
        object.__setattr__(
            self, "calendar_version", _opt_text(self.calendar_version, "calendar_version")
        )

    def get_dependencies(self) -> ConventionDependencies:
        return super().get_dependencies().merge(
            ConventionDependencies(calendar_ids=self.calendar_ids)
        )

    def validate(self, context: ConventionContext | None = None) -> None:
        if not self.calendar_ids:
            raise ValueError(
                f"{self.convention_id}: CalendarDependentConvention requires at least one calendar_id"
            )


@dataclass(frozen=True, kw_only=True)
class UnitAwareConvention(BaseConvention):
    """Convention declaring explicit references to Commodex Units expressions."""

    unit_expressions: tuple[str, ...] = ()
    currency: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        units = tuple(dict.fromkeys(_text(u, "unit_expressions[]") for u in self.unit_expressions))
        object.__setattr__(self, "unit_expressions", units)
        ccy = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", ccy.upper() if ccy is not None else None)

    def get_dependencies(self) -> ConventionDependencies:
        return super().get_dependencies().merge(
            ConventionDependencies(unit_expressions=self.unit_expressions)
        )

    def validate(self, context: ConventionContext | None = None) -> None:
        if not self.unit_expressions:
            raise ValueError(
                f"{self.convention_id}: UnitAwareConvention requires at least one unit_expression"
            )
        for expr in self.unit_expressions:
            parse_unit(expr)


@dataclass(frozen=True, slots=True)
class ConventionResult:
    """Common immutable result envelope carrying calculation value and convention provenance."""

    convention_id: str
    convention_version: str
    family: ConventionFamily
    value: Any
    unit: str | None = None
    currency: str | None = None
    effective_date: date | None = None
    as_of: datetime | None = None
    fingerprint: str | None = None
    warnings: tuple[str, ...] = ()
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", str(ConventionId(self.convention_id)))
        object.__setattr__(self, "convention_version", str(ConventionVersion(self.convention_version)))
        object.__setattr__(self, "family", ConventionFamily(self.family))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        ccy = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", ccy.upper() if ccy is not None else None)
        if self.effective_date is not None and type(self.effective_date) is not date:
            raise TypeError("effective_date must be an exact date")
        if self.as_of is not None:
            if isinstance(self.as_of, UTCTimestamp):
                object.__setattr__(self, "as_of", self.as_of.value)
            elif type(self.as_of) is datetime:
                object.__setattr__(self, "as_of", UTCTimestamp(self.as_of).value)
            else:
                raise TypeError("as_of must be timezone-aware datetime or UTCTimestamp")
        object.__setattr__(self, "fingerprint", _opt_text(self.fingerprint, "fingerprint"))
        object.__setattr__(self, "warnings", tuple(str(w) for w in self.warnings))
        object.__setattr__(self, "metadata", _freeze(self.metadata))
