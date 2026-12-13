"""Shared immutable definitions and resolution inputs for market conventions."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from datetime import date, datetime
from types import MappingProxyType
from typing import Self, cast

from ..calendar.provenance import freeze_audit_value
from ..calendar.types import UTCTimestamp
from .enums import ConventionFamily

__all__ = [
    "ConventionId", "ConventionFamily", "ConventionVersion", "ConventionSpec",
    "ConventionContext", "ConventionSource", "ConventionReference",
    "ConventionOverride", "ConventionResolution", "EffectivePeriod",
    "ConventionMetadata", "MarketConventionProfile",
]


def _text(value: str, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    if not value.strip():
        raise ValueError(f"{name} cannot be blank")
    return value.strip()


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


class ConventionId(str):
    """Case-sensitive registry identifier, e.g. ACT/360."""

    __slots__ = ()

    def __new__(cls, value: str) -> Self:
        return super().__new__(cls, _text(value, "convention_id"))


class ConventionVersion(str):
    """Opaque version label. Ordering has no business meaning."""

    __slots__ = ()

    def __new__(cls, value: str) -> Self:
        return super().__new__(cls, _text(value, "version"))


@dataclass(frozen=True, slots=True)
class EffectivePeriod:
    """Half-open [start, end) date range with optional unbounded endpoints."""

    start: date | None = None
    end: date | None = None

    def __post_init__(self) -> None:
        for bound in (self.start, self.end):
            if bound is not None and type(bound) is not date:
                raise TypeError("Effective boundaries must be dates")
        if self.start and self.end and self.start >= self.end:
            raise ValueError("Effective end must follow start")

    def contains(self, day: date) -> bool:
        if type(day) is not date:
            raise TypeError("Expected a date")
        return (self.start is None or self.start <= day) and (
            self.end is None or day < self.end
        )


@dataclass(frozen=True, slots=True)
class ConventionContext:
    """Business date and knowledge timestamp are independent and optional."""

    commodity_id: str | None = None
    product_id: str | None = None
    instrument_type: str | None = None
    exchange_id: str | None = None
    market_id: str | None = None
    location_id: str | None = None
    jurisdiction: str | None = None
    currency: str | None = None
    effective_date: date | None = None
    as_of: datetime | None = None
    calendar_id: str | None = None
    delivery_terms: str | None = None
    contract_spec: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for item in fields(self):
            if item.name in {"effective_date", "as_of", "contract_spec"}:
                continue
            value = getattr(self, item.name)
            if value is not None:
                object.__setattr__(self, item.name, _text(value, item.name))
        if self.effective_date is not None and type(self.effective_date) is not date:
            raise TypeError("effective_date must be a date")
        if self.as_of is not None:
            object.__setattr__(self, "as_of", UTCTimestamp(self.as_of).value)
        object.__setattr__(self, "contract_spec", _freeze(self.contract_spec))


_CONTEXT_FIELDS = frozenset(item.name for item in fields(ConventionContext))


@dataclass(frozen=True, slots=True)
class ConventionSource:
    provider: str
    source_id: str | None = None
    url: str | None = None
    retrieved_at: datetime | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "provider", _text(self.provider, "provider"))
        for name in ("source_id", "url"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, _text(value, name))
        if self.retrieved_at is not None:
            object.__setattr__(self, "retrieved_at", UTCTimestamp(self.retrieved_at).value)


@dataclass(frozen=True, slots=True)
class ConventionMetadata:
    description: str = ""
    sources: tuple[ConventionSource, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        sources = tuple(self.sources)
        if not all(isinstance(source, ConventionSource) for source in sources):
            raise TypeError("Expected ConventionSource records")
        object.__setattr__(self, "sources", sources)


@dataclass(frozen=True, slots=True)
class ConventionReference:
    """Omit version to request an unambiguous applicable definition."""

    convention_id: ConventionId | str
    version: ConventionVersion | str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        if self.version is not None:
            object.__setattr__(self, "version", ConventionVersion(self.version))


@dataclass(frozen=True, slots=True)
class ConventionSpec:
    convention_id: ConventionId | str
    family: ConventionFamily | str
    version: ConventionVersion | str
    parameters: Mapping[str, object] = field(default_factory=dict)
    effective_period: EffectivePeriod = EffectivePeriod()
    published_at: datetime | None = None
    required_context: frozenset[str] = frozenset()
    metadata: ConventionMetadata = ConventionMetadata()

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        object.__setattr__(self, "family", ConventionFamily(self.family))
        object.__setattr__(self, "version", ConventionVersion(self.version))
        object.__setattr__(self, "parameters", _freeze(self.parameters))
        if not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("Expected an EffectivePeriod")
        if not isinstance(self.metadata, ConventionMetadata):
            raise TypeError("Expected ConventionMetadata")
        if self.published_at is not None:
            object.__setattr__(self, "published_at", UTCTimestamp(self.published_at).value)
        if isinstance(self.required_context, str):
            raise TypeError("required_context must be a collection of field names")
        required = frozenset(self.required_context)
        if not required <= _CONTEXT_FIELDS:
            raise ValueError(f"Unknown context fields {required - _CONTEXT_FIELDS}")
        object.__setattr__(self, "required_context", required)

    @property
    def reference(self) -> ConventionReference:
        return ConventionReference(self.convention_id, self.version)

    def validate_context(self, context: ConventionContext) -> None:
        if not isinstance(context, ConventionContext):
            raise TypeError("Expected ConventionContext")
        missing = sorted(k for k in self.required_context if not getattr(context, k))
        if missing:
            raise ValueError(f"Missing context fields {', '.join(missing)}")
        self.validate_effectivity(context)

    def validate_effectivity(self, context: ConventionContext) -> None:
        """Check effective and publication dates independently of market inputs."""
        if context.effective_date is None:
            if self.effective_period != EffectivePeriod():
                raise ValueError("A bounded definition requires effective_date")
        elif not self.effective_period.contains(context.effective_date):
            raise ValueError("Outside effective period")
        if context.as_of is not None and self.published_at is not None:
            if self.published_at > context.as_of:
                raise ValueError("Definition was unpublished at as_of")


@dataclass(frozen=True, slots=True)
class ConventionOverride:
    """Explicit top-level parameter replacements for a referenced definition."""

    target: ConventionReference
    changes: Mapping[str, object]
    reason: str

    def __post_init__(self) -> None:
        if not isinstance(self.target, ConventionReference):
            raise TypeError("Expected a ConventionReference")
        object.__setattr__(self, "changes", _freeze(self.changes))
        if not self.changes:
            raise ValueError("Override must supply changes")
        object.__setattr__(self, "reason", _text(self.reason, "reason"))


@dataclass(frozen=True, slots=True)
class ConventionResolution:
    """Keep the registered definition and any applied override separately."""

    spec: ConventionSpec
    context: ConventionContext
    override: ConventionOverride | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.spec, ConventionSpec):
            raise TypeError("Expected ConventionSpec")
        self.spec.validate_context(self.context)
        if self.override is not None:
            if not isinstance(self.override, ConventionOverride):
                raise TypeError("Expected ConventionOverride")
            if self.override.target not in (
                self.spec.reference, ConventionReference(self.spec.convention_id)
            ):
                raise ValueError("Override targets a different definition")
            if self.override.changes.keys() - self.spec.parameters.keys():
                raise ValueError("Unknown override parameter")

    @property
    def parameters(self) -> Mapping[str, object]:
        if self.override is None:
            return self.spec.parameters
        return MappingProxyType({**self.spec.parameters, **self.override.changes})


@dataclass(frozen=True, slots=True)
class MarketConventionProfile:
    """Named roles allow several references from the same family."""

    market_id: str
    conventions: Mapping[str, ConventionReference]
    metadata: ConventionMetadata = ConventionMetadata()

    def __post_init__(self) -> None:
        object.__setattr__(self, "market_id", _text(self.market_id, "market_id"))
        if not isinstance(self.metadata, ConventionMetadata):
            raise TypeError("Expected ConventionMetadata")
        if not isinstance(self.conventions, Mapping):
            raise TypeError("Expected a mapping of roles to references")
        roles: dict[str, ConventionReference] = {}
        for role, ref in self.conventions.items():
            key = _text(role, "role")
            if key in roles:
                raise ValueError(f"Duplicate role {key}")
            if not isinstance(ref, ConventionReference):
                raise TypeError("Expected a ConventionReference")
            roles[key] = ref
        object.__setattr__(self, "conventions", MappingProxyType(roles))
