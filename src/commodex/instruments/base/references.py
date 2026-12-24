"""Typed immutable references and versioned resolution policies for Commodex instruments (Section 9).

Allows instruments to reference products, specifications, underlyings, calendars,
conventions, lifecycles, benchmarks, indices, observations, payoffs, cash flows,
locations, quality grades, and parties without duplicating their definitions,
while preserving sufficient version and temporal provenance to reproduce
historical calculations deterministically.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Any, Self

from ...core.calendar.types import UTCTimestamp
from ...core.conventions.types import ConventionReference, ConventionVersion
from ..lifecycle.types import LifecycleReference
from ..specifications.enums import MarketType
from ..specifications.identifiers import (
    CommodityId,
    GradeId,
    LocationId,
    ProductId,
    SpecificationId,
    SpecificationVersion,
    VenueId,
    _text,
)
from ..specifications.types import SpecificationReference
from .context import (
    InstrumentContext,
    InstrumentHistoricalContext,
    InstrumentObservationContext,
    InstrumentResolutionContext,
    _coerce_date,
    _coerce_utc,
    _opt_text,
)
from .enums import ReferencePolicy, ValidationSeverity
from .exceptions import (
    IncompatibleReferenceVersionError, InstrumentReferenceError, InstrumentValidationError,
    UnresolvedInstrumentReferenceError, _chain_errors,
)
from .types import (
    CalendarReference,
    CashFlowReference,
    InstrumentReference,
    InstrumentValidationIssue,
    InstrumentValidationResult,
    InstrumentVersion,
    ObservationReference,
    PartyReference,
    PayoffReference,
    UnderlyingReference,
)

__all__ = (
    # Section 9.1 — All 15 reference categories
    "InstrumentReference",
    "ProductReference",
    "SpecificationReference",
    "UnderlyingReference",
    "CalendarReference",
    "ConventionReference",
    "LifecycleReference",
    "BenchmarkReference",
    "IndexReference",
    "ObservationReference",
    "PayoffReference",
    "CashFlowReference",
    "LocationReference",
    "GradeReference",
    "PartyReference",
    "MarketReference",
    "ReferenceType",
    # Section 9.2 — Policy enum & resolution records
    "ReferencePolicy",
    "ResolvedReference",
    "ReferenceComparison",
    "ReferenceChainResult",
    # Section 9.3 — Required public functions
    "validate_reference",
    "resolve_reference",
    "pin_reference",
    "unpin_reference",
    "get_reference_version",
    "get_reference_target",
    "get_reference_category",
    "compare_references",
    "resolve_reference_chain",
    "detect_reference_cycle",
)


# ---------------------------------------------------------------------------
# Section 9.1 — Additional immutable reference categories (reusing the other 10)
# ---------------------------------------------------------------------------


def _coerce_policy(value: ReferencePolicy | str) -> ReferencePolicy:
    if isinstance(value, ReferencePolicy):
        return value
    return ReferencePolicy(str(value).strip().lower())


@dataclass(frozen=True, slots=True, kw_only=True)
class ProductReference:
    """Immutable reference to a reusable commodity product definition."""

    product_id: ProductId
    version: str | None = None
    policy: ReferencePolicy = ReferencePolicy.EFFECTIVE_DATED
    provider_id: str | None = None
    effective_date: date | None = None
    as_of: UTCTimestamp | None = None
    selection_rule: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "product_id", ProductId(self.product_id))
        object.__setattr__(self, "version", _opt_text(self.version, "version"))
        object.__setattr__(self, "policy", _coerce_policy(self.policy))
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "effective_date", _coerce_date(self.effective_date, "effective_date"))
        object.__setattr__(self, "as_of", _coerce_utc(self.as_of, "as_of"))
        object.__setattr__(self, "selection_rule", _opt_text(self.selection_rule, "selection_rule"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "product_id": str(self.product_id),
            "version": self.version,
            "policy": self.policy.value,
            "provider_id": self.provider_id,
            "effective_date": self.effective_date.isoformat() if self.effective_date is not None else None,
            "as_of": self.as_of.isoformat() if self.as_of is not None else None,
            "selection_rule": self.selection_rule,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            product_id=ProductId(str(data["product_id"])),
            version=data.get("version"),
            policy=ReferencePolicy(str(data.get("policy") or "effective_dated")),
            provider_id=data.get("provider_id"),
            effective_date=_coerce_date(data.get("effective_date"), "effective_date"),
            as_of=_coerce_utc(data.get("as_of"), "as_of"),
            selection_rule=data.get("selection_rule"),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class BenchmarkReference:
    """Immutable reference to an external price assessment or benchmark series."""

    benchmark_id: str
    provider_id: str | None = None
    methodology_id: str | None = None
    version: str | None = None
    commodity_id: CommodityId | None = None
    unit: str | None = None
    currency: str | None = None
    calendar_id: str | None = None
    policy: ReferencePolicy = ReferencePolicy.EFFECTIVE_DATED
    effective_date: date | None = None
    as_of: UTCTimestamp | None = None
    selection_rule: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "benchmark_id", _text(self.benchmark_id, "benchmark_id"))
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "methodology_id", _opt_text(self.methodology_id, "methodology_id"))
        object.__setattr__(self, "version", _opt_text(self.version, "version"))
        if self.commodity_id is not None:
            object.__setattr__(self, "commodity_id", CommodityId(self.commodity_id))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        cur = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", cur.upper() if cur is not None else None)
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        object.__setattr__(self, "policy", _coerce_policy(self.policy))
        object.__setattr__(self, "effective_date", _coerce_date(self.effective_date, "effective_date"))
        object.__setattr__(self, "as_of", _coerce_utc(self.as_of, "as_of"))
        object.__setattr__(self, "selection_rule", _opt_text(self.selection_rule, "selection_rule"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "benchmark_id": self.benchmark_id,
            "provider_id": self.provider_id,
            "methodology_id": self.methodology_id,
            "version": self.version,
            "commodity_id": str(self.commodity_id) if self.commodity_id is not None else None,
            "unit": self.unit,
            "currency": self.currency,
            "calendar_id": self.calendar_id,
            "policy": self.policy.value,
            "effective_date": self.effective_date.isoformat() if self.effective_date is not None else None,
            "as_of": self.as_of.isoformat() if self.as_of is not None else None,
            "selection_rule": self.selection_rule,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            benchmark_id=str(data["benchmark_id"]),
            provider_id=data.get("provider_id"),
            methodology_id=data.get("methodology_id"),
            version=data.get("version"),
            commodity_id=CommodityId(str(data["commodity_id"])) if data.get("commodity_id") is not None else None,
            unit=data.get("unit"),
            currency=data.get("currency"),
            calendar_id=data.get("calendar_id"),
            policy=ReferencePolicy(str(data.get("policy") or "effective_dated")),
            effective_date=_coerce_date(data.get("effective_date"), "effective_date"),
            as_of=_coerce_utc(data.get("as_of"), "as_of"),
            selection_rule=data.get("selection_rule"),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class IndexReference:
    """Immutable reference to a commodity index definition."""

    index_id: str
    provider_id: str | None = None
    version: str | None = None
    currency: str | None = None
    calendar_id: str | None = None
    policy: ReferencePolicy = ReferencePolicy.EFFECTIVE_DATED
    effective_date: date | None = None
    as_of: UTCTimestamp | None = None
    selection_rule: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "index_id", _text(self.index_id, "index_id"))
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "version", _opt_text(self.version, "version"))
        cur = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", cur.upper() if cur is not None else None)
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        object.__setattr__(self, "policy", _coerce_policy(self.policy))
        object.__setattr__(self, "effective_date", _coerce_date(self.effective_date, "effective_date"))
        object.__setattr__(self, "as_of", _coerce_utc(self.as_of, "as_of"))
        object.__setattr__(self, "selection_rule", _opt_text(self.selection_rule, "selection_rule"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "index_id": self.index_id,
            "provider_id": self.provider_id,
            "version": self.version,
            "currency": self.currency,
            "calendar_id": self.calendar_id,
            "policy": self.policy.value,
            "effective_date": self.effective_date.isoformat() if self.effective_date is not None else None,
            "as_of": self.as_of.isoformat() if self.as_of is not None else None,
            "selection_rule": self.selection_rule,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            index_id=str(data["index_id"]),
            provider_id=data.get("provider_id"),
            version=data.get("version"),
            currency=data.get("currency"),
            calendar_id=data.get("calendar_id"),
            policy=ReferencePolicy(str(data.get("policy") or "effective_dated")),
            effective_date=_coerce_date(data.get("effective_date"), "effective_date"),
            as_of=_coerce_utc(data.get("as_of"), "as_of"),
            selection_rule=data.get("selection_rule"),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class LocationReference:
    """Immutable reference to a physical delivery or pricing hub/warehouse/terminal location."""

    location_id: LocationId
    location_type: str | None = None
    jurisdiction: str | None = None
    timezone: str | None = None
    version: str | None = None
    policy: ReferencePolicy = ReferencePolicy.EFFECTIVE_DATED
    effective_date: date | None = None
    as_of: UTCTimestamp | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "location_id", LocationId(self.location_id))
        object.__setattr__(self, "location_type", _opt_text(self.location_type, "location_type"))
        object.__setattr__(self, "jurisdiction", _opt_text(self.jurisdiction, "jurisdiction"))
        object.__setattr__(self, "timezone", _opt_text(self.timezone, "timezone"))
        object.__setattr__(self, "version", _opt_text(self.version, "version"))
        object.__setattr__(self, "policy", _coerce_policy(self.policy))
        object.__setattr__(self, "effective_date", _coerce_date(self.effective_date, "effective_date"))
        object.__setattr__(self, "as_of", _coerce_utc(self.as_of, "as_of"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "location_id": str(self.location_id),
            "location_type": self.location_type,
            "jurisdiction": self.jurisdiction,
            "timezone": self.timezone,
            "version": self.version,
            "policy": self.policy.value,
            "effective_date": self.effective_date.isoformat() if self.effective_date is not None else None,
            "as_of": self.as_of.isoformat() if self.as_of is not None else None,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            location_id=LocationId(str(data["location_id"])),
            location_type=data.get("location_type"),
            jurisdiction=data.get("jurisdiction"),
            timezone=data.get("timezone"),
            version=data.get("version"),
            policy=ReferencePolicy(str(data.get("policy") or "effective_dated")),
            effective_date=_coerce_date(data.get("effective_date"), "effective_date"),
            as_of=_coerce_utc(data.get("as_of"), "as_of"),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class GradeReference:
    """Immutable reference to a commodity quality specification or deliverable grade."""

    grade_id: GradeId
    commodity_id: CommodityId | None = None
    specification_id: SpecificationId | None = None
    version: str | None = None
    policy: ReferencePolicy = ReferencePolicy.EFFECTIVE_DATED
    effective_date: date | None = None
    as_of: UTCTimestamp | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "grade_id", GradeId(self.grade_id))
        if self.commodity_id is not None:
            object.__setattr__(self, "commodity_id", CommodityId(self.commodity_id))
        if self.specification_id is not None:
            object.__setattr__(self, "specification_id", SpecificationId(self.specification_id))
        object.__setattr__(self, "version", _opt_text(self.version, "version"))
        object.__setattr__(self, "policy", _coerce_policy(self.policy))
        object.__setattr__(self, "effective_date", _coerce_date(self.effective_date, "effective_date"))
        object.__setattr__(self, "as_of", _coerce_utc(self.as_of, "as_of"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "grade_id": str(self.grade_id),
            "commodity_id": str(self.commodity_id) if self.commodity_id is not None else None,
            "specification_id": str(self.specification_id) if self.specification_id is not None else None,
            "version": self.version,
            "policy": self.policy.value,
            "effective_date": self.effective_date.isoformat() if self.effective_date is not None else None,
            "as_of": self.as_of.isoformat() if self.as_of is not None else None,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            grade_id=GradeId(str(data["grade_id"])),
            commodity_id=CommodityId(str(data["commodity_id"])) if data.get("commodity_id") is not None else None,
            specification_id=(
                SpecificationId(str(data["specification_id"])) if data.get("specification_id") is not None else None
            ),
            version=data.get("version"),
            policy=ReferencePolicy(str(data.get("policy") or "effective_dated")),
            effective_date=_coerce_date(data.get("effective_date"), "effective_date"),
            as_of=_coerce_utc(data.get("as_of"), "as_of"),
        )


ReferenceType = (
    InstrumentReference
    | ProductReference
    | SpecificationReference
    | UnderlyingReference
    | CalendarReference
    | ConventionReference
    | LifecycleReference
    | BenchmarkReference
    | IndexReference
    | ObservationReference
    | PayoffReference
    | CashFlowReference
    | LocationReference
    | GradeReference
    | PartyReference
)

_ALL_REFERENCE_TYPES: tuple[type, ...] = (
    InstrumentReference,
    ProductReference,
    SpecificationReference,
    UnderlyingReference,
    CalendarReference,
    ConventionReference,
    LifecycleReference,
    BenchmarkReference,
    IndexReference,
    ObservationReference,
    PayoffReference,
    CashFlowReference,
    LocationReference,
    GradeReference,
    PartyReference,
)


# ---------------------------------------------------------------------------
# Resolution & comparison result records
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedReference:
    """Reproducible outcome of resolving a typed reference under a declared policy."""

    reference: Any
    category: str
    target_id: str
    policy: ReferencePolicy
    resolved_version: str | None = None
    effective_date: date | None = None
    as_of: UTCTimestamp | None = None
    value: Any = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ReferenceComparison:
    """Structured comparison of two typed references."""

    left_category: str
    right_category: str
    left_target: str
    right_target: str
    left_version: str | None
    right_version: str | None
    same_category: bool
    same_target: bool
    same_version: bool
    equal: bool
    relationship: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ReferenceChainResult:
    """Ordered resolution outcome of traversing a multi-hop reference chain."""

    root: Any
    chain: tuple[Any, ...]
    visited_targets: tuple[str, ...]
    resolved_leaf: Any


# ---------------------------------------------------------------------------
# Section 9.3 — Required public reference functions
# ---------------------------------------------------------------------------


def _ensure_reference(reference: Any) -> None:
    if not isinstance(reference, _ALL_REFERENCE_TYPES):
        raise TypeError(f"Expected a Commodex reference object, got {type(reference).__name__}")


def get_reference_category(reference: ReferenceType) -> str:
    """Return the canonical category name for any of the 15 reference types."""
    _ensure_reference(reference)
    mapping: tuple[tuple[type, str], ...] = (
        (InstrumentReference, "instrument"),
        (ProductReference, "product"),
        (SpecificationReference, "specification"),
        (UnderlyingReference, "underlying"),
        (CalendarReference, "calendar"),
        (ConventionReference, "convention"),
        (LifecycleReference, "lifecycle"),
        (BenchmarkReference, "benchmark"),
        (IndexReference, "index"),
        (ObservationReference, "observation"),
        (PayoffReference, "payoff"),
        (CashFlowReference, "cashflow"),
        (LocationReference, "location"),
        (GradeReference, "grade"),
        (PartyReference, "party"),
    )
    for cls, name in mapping:
        if isinstance(reference, cls):
            return name
    raise TypeError(f"Unsupported reference type {type(reference).__name__}")


def get_reference_target(reference: ReferenceType) -> str:
    """Return the canonical target identifier string pointed to by ``reference``."""
    _ensure_reference(reference)
    if isinstance(reference, InstrumentReference):
        return str(reference.instrument_id)
    if isinstance(reference, ProductReference):
        return str(reference.product_id)
    if isinstance(reference, SpecificationReference):
        return str(reference.specification_id)
    if isinstance(reference, UnderlyingReference):
        return reference.reference_id
    if isinstance(reference, CalendarReference):
        return reference.calendar_id
    if isinstance(reference, ConventionReference):
        return str(reference.convention_id)
    if isinstance(reference, LifecycleReference):
        return str(reference.lifecycle_id)
    if isinstance(reference, BenchmarkReference):
        return reference.benchmark_id
    if isinstance(reference, IndexReference):
        return reference.index_id
    if isinstance(reference, ObservationReference):
        return reference.observation_id
    if isinstance(reference, PayoffReference):
        return reference.payoff_id
    if isinstance(reference, CashFlowReference):
        return reference.cashflow_id
    if isinstance(reference, LocationReference):
        return str(reference.location_id)
    if isinstance(reference, GradeReference):
        return str(reference.grade_id)
    if isinstance(reference, PartyReference):
        return reference.party_id
    raise TypeError(f"Unsupported reference type {type(reference).__name__}")


def get_reference_version(reference: ReferenceType) -> str | None:
    """Return the explicit version label carried by ``reference``, or ``None`` if unpinned."""
    _ensure_reference(reference)
    ver = getattr(reference, "version", None)
    return str(ver) if ver is not None else None


def _effective_policy(
    reference: ReferenceType,
    policy: ReferencePolicy | str | None = None,
    context: InstrumentContext | None = None,
) -> ReferencePolicy:
    if policy is not None:
        return _coerce_policy(policy)
    ref_pol = getattr(reference, "policy", None)
    if isinstance(ref_pol, ReferencePolicy):
        return ref_pol
    if context is not None:
        if isinstance(context, InstrumentHistoricalContext):
            return ReferencePolicy.POINT_IN_TIME
        return context.reference_policy
    if get_reference_version(reference) is not None:
        return ReferencePolicy.PINNED
    return ReferencePolicy.EFFECTIVE_DATED


def _selection_rule_of(reference: ReferenceType) -> str | None:
    rule = getattr(reference, "selection_rule", None)
    if rule:
        return str(rule)
    if isinstance(reference, UnderlyingReference):
        meta_rule = reference.metadata.get("selection_rule")
        return str(meta_rule) if meta_rule else None
    return None


def pin_reference[R](
    reference: R,
    version: str,
    *,
    effective_date: date | None = None,
    as_of: datetime | UTCTimestamp | None = None,
) -> R:
    """Return an immutable copy of ``reference`` pinned to exact ``version``."""
    _ensure_reference(reference)
    ver_str = _text(str(version), "version")
    if not hasattr(reference, "version"):
        raise TypeError(f"{type(reference).__name__} does not support version pinning")

    updates: dict[str, Any] = {}
    if isinstance(reference, SpecificationReference):
        updates["version"] = SpecificationVersion(ver_str)
    elif isinstance(reference, ConventionReference):
        updates["version"] = ConventionVersion(ver_str)
    elif isinstance(reference, InstrumentReference):
        updates["version"] = InstrumentVersion(ver_str)
    else:
        updates["version"] = ver_str

    if hasattr(reference, "policy"):
        updates["policy"] = ReferencePolicy.PINNED
    if effective_date is not None and hasattr(reference, "effective_date"):
        updates["effective_date"] = _coerce_date(effective_date, "effective_date")
    if as_of is not None and hasattr(reference, "as_of"):
        updates["as_of"] = _coerce_utc(as_of, "as_of")
    return replace(reference, **updates)  # type: ignore[type-var]


def unpin_reference[R](
    reference: R,
    *,
    policy: ReferencePolicy | str = ReferencePolicy.EFFECTIVE_DATED,
) -> R:
    """Return an immutable copy of ``reference`` with its explicit version cleared."""
    _ensure_reference(reference)
    pol = _coerce_policy(policy)
    if pol is ReferencePolicy.PINNED:
        raise ValueError("Cannot unpin a reference while keeping policy=PINNED")
    if not hasattr(reference, "version"):
        raise TypeError(f"{type(reference).__name__} does not carry a version attribute")
    updates: dict[str, Any] = {"version": None}
    if hasattr(reference, "policy"):
        updates["policy"] = pol
    return replace(reference, **updates)  # type: ignore[type-var]


def validate_reference(
    reference: ReferenceType,
    *,
    policy: ReferencePolicy | str | None = None,
    context: InstrumentContext | None = None,
    require_version: bool = False,
) -> InstrumentValidationResult:
    """Validate reference target identity, version pinning, and policy requirements."""
    _ensure_reference(reference)
    issues: list[InstrumentValidationIssue] = []
    category = get_reference_category(reference)
    target = get_reference_target(reference)
    ver = get_reference_version(reference)
    pol = _effective_policy(reference, policy=policy, context=context)
    sel_rule = _selection_rule_of(reference)

    if require_version and ver is None:
        issues.append(
            InstrumentValidationIssue(
                code="REF_VERSION_REQUIRED",
                severity=ValidationSeverity.ERROR,
                message=f"{category} reference {target!r} requires an explicit version",
                field_path="version",
            )
        )

    if pol is ReferencePolicy.PINNED and ver is None:
        issues.append(
            InstrumentValidationIssue(
                code="REF_PINNED_WITHOUT_VERSION",
                severity=ValidationSeverity.ERROR,
                message=f"PINNED {category} reference {target!r} must specify an exact version",
                field_path="version",
            )
        )

    if pol is ReferencePolicy.DYNAMIC and sel_rule is None:
        issues.append(
            InstrumentValidationIssue(
                code="REF_DYNAMIC_WITHOUT_RULE",
                severity=ValidationSeverity.ERROR,
                message=f"DYNAMIC {category} reference {target!r} requires an explicit selection_rule",
                field_path="selection_rule",
            )
        )

    if pol is ReferencePolicy.POINT_IN_TIME:
        eff_as_of = getattr(reference, "as_of", None) or (context.as_of if context is not None else None)
        if eff_as_of is None:
            issues.append(
                InstrumentValidationIssue(
                    code="REF_PIT_WITHOUT_AS_OF",
                    severity=ValidationSeverity.ERROR,
                    message=f"POINT_IN_TIME {category} reference {target!r} requires an explicit as_of timestamp",
                    field_path="as_of",
                )
            )

    has_errors = any(i.severity is ValidationSeverity.ERROR for i in issues)
    return InstrumentValidationResult(is_valid=not has_errors, issues=tuple(issues))


def _select_resolver_from_context(
    category: str,
    context: InstrumentContext | None,
) -> Any | None:
    if context is None:
        return None
    if category == "specification":
        return getattr(context, "specification_resolver", None)
    if category == "calendar":
        return getattr(context, "calendar_resolver", None)
    if category == "convention":
        return getattr(context, "convention_resolver", None)
    if category == "instrument":
        return getattr(context, "instrument_resolver", None)
    if category == "lifecycle":
        return getattr(context, "lifecycle_resolver", None)
    if category in {"observation", "benchmark", "index"}:
        return getattr(context, "observation_provider", None)
    return None


@_chain_errors(UnresolvedInstrumentReferenceError)
def resolve_reference(
    reference: ReferenceType,
    *,
    context: InstrumentContext | None = None,
    resolver: Any | None = None,
    policy: ReferencePolicy | str | None = None,
    selection_fn: Callable[[ReferenceType, InstrumentContext | None], Any] | None = None,
) -> ResolvedReference:
    """Resolve ``reference`` offline using injected resolvers and the active reference policy."""
    _ensure_reference(reference)
    category = get_reference_category(reference)
    target = get_reference_target(reference)
    pol = _effective_policy(reference, policy=policy, context=context)

    eff_date = getattr(reference, "effective_date", None) or (context.effective_date if context is not None else None)
    eff_as_of = getattr(reference, "as_of", None) or (context.as_of if context is not None else None)

    # Check pinned version from reference or context
    requested_version = get_reference_version(reference)
    if requested_version is None and context is not None:
        requested_version = context.get_pinned_version(target) or context.get_pinned_version(category)

    # Validate policy preconditions
    val = validate_reference(
        pin_reference(reference, requested_version)
        if (pol is ReferencePolicy.PINNED and requested_version is not None and get_reference_version(reference) is None and hasattr(reference, "version"))
        else reference,
        policy=pol,
        context=context,
    )
    val.raise_for_errors()

    # Dynamic selection path (e.g., front-month futures rule)
    if pol is ReferencePolicy.DYNAMIC and selection_fn is not None:
        selected = selection_fn(reference, context)
        resolved_ver = str(getattr(selected, "version", requested_version)) if getattr(selected, "version", requested_version) is not None else None
        return ResolvedReference(
            reference=reference,
            category=category,
            target_id=target,
            policy=pol,
            resolved_version=resolved_ver,
            effective_date=eff_date,
            as_of=eff_as_of,
            value=selected,
        )

    eff_resolver = resolver if resolver is not None else _select_resolver_from_context(category, context)
    if eff_resolver is None:
        raise UnresolvedInstrumentReferenceError(
            f"No offline resolver or selection_fn supplied for {category} reference {target!r}"
        )

    # Invoke injected resolver cleanly
    if callable(eff_resolver) and not hasattr(eff_resolver, "resolve") and not hasattr(eff_resolver, "get_observation"):
        value = eff_resolver(
            reference,
            version=requested_version,
            effective_date=eff_date,
            as_of=eff_as_of,
            policy=pol,
        )
    elif isinstance(context, InstrumentObservationContext) or (
        hasattr(eff_resolver, "get_observation") and category in {"observation", "benchmark", "index"}
    ):
        value = eff_resolver.get_observation(
            target,
            observation_date=eff_date,
            as_of=eff_as_of,
        )
    elif category == "specification":
        spec_arg = (
            pin_reference(reference, requested_version)
            if (requested_version is not None and isinstance(reference, SpecificationReference) and reference.version is None)
            else reference
        )
        value = eff_resolver.resolve(spec_arg, effective_date=eff_date, as_of=eff_as_of)
    else:
        value = eff_resolver.resolve(
            target,
            version=requested_version,
            effective_date=eff_date,
            as_of=eff_as_of,
        )

    # Point-in-time knowledge cutoff guard when resolved object exposes published_at / recorded_at
    if pol is ReferencePolicy.POINT_IN_TIME and eff_as_of is not None:
        pub = getattr(value, "published_at", None)
        rec = getattr(value, "recorded_at", None)
        if context is not None and not context.is_known_at_cutoff(published_at=pub, recorded_at=rec):
            raise UnresolvedInstrumentReferenceError(
                f"Resolved {category} reference {target!r} is not yet known at knowledge timestamp {eff_as_of.isoformat()}"
            )

    resolved_ver_raw = getattr(value, "version", None)
    resolved_ver = str(resolved_ver_raw) if resolved_ver_raw is not None else requested_version

    # Exact version verification for PINNED references
    if pol is ReferencePolicy.PINNED and requested_version is not None and resolved_ver is not None:
        if str(resolved_ver) != str(requested_version):
            raise IncompatibleReferenceVersionError(
                f"PINNED {category} reference {target!r} requested version {requested_version!r}, "
                f"but resolver returned version {resolved_ver!r}",
                expected=requested_version, actual=resolved_ver, field_path="version",
            )

    return ResolvedReference(
        reference=reference,
        category=category,
        target_id=target,
        policy=pol,
        resolved_version=resolved_ver,
        effective_date=eff_date,
        as_of=eff_as_of,
        value=value,
    )


def compare_references(left: ReferenceType, right: ReferenceType) -> ReferenceComparison:
    """Compare two references across category, target identifier, and version."""
    l_cat = get_reference_category(left)
    r_cat = get_reference_category(right)
    l_tgt = get_reference_target(left)
    r_tgt = get_reference_target(right)
    l_ver = get_reference_version(left)
    r_ver = get_reference_version(right)

    same_cat = l_cat == r_cat
    same_tgt = same_cat and l_tgt == r_tgt
    same_ver = l_ver == r_ver
    equal = same_tgt and same_ver

    if equal:
        rel = "identical"
    elif same_tgt and (l_ver is None) != (r_ver is None):
        rel = "same_target_pinned_vs_unpinned"
    elif same_tgt:
        rel = "same_target_different_version"
    elif same_cat:
        rel = "different_target"
    else:
        rel = "different_category"

    return ReferenceComparison(
        left_category=l_cat,
        right_category=r_cat,
        left_target=l_tgt,
        right_target=r_tgt,
        left_version=l_ver,
        right_version=r_ver,
        same_category=same_cat,
        same_target=same_tgt,
        same_version=same_ver,
        equal=equal,
        relationship=rel,
    )


def _node_key(item: Any) -> str:
    if isinstance(item, _ALL_REFERENCE_TYPES):
        return f"{get_reference_category(item)}:{get_reference_target(item)}"
    return _text(str(item), "reference_node")


def detect_reference_cycle(
    graph_or_root: Mapping[Any, Iterable[Any]] | Iterable[tuple[Any, Any]] | ReferenceType,
    *,
    next_references_fn: Callable[[Any], Iterable[Any]] | None = None,
) -> tuple[str, ...] | None:
    """Detect circular reference chains and return the cycle path, or ``None`` if acyclic."""
    if next_references_fn is not None:
        start_key = _node_key(graph_or_root)
        visited: set[str] = set()
        stack: list[str] = []
        in_stack: set[str] = set()

        def _dfs_fn(node: Any) -> tuple[str, ...] | None:
            k = _node_key(node)
            if k in in_stack:
                idx = stack.index(k)
                return tuple(stack[idx:]) + (k,)
            if k in visited:
                return None
            visited.add(k)
            stack.append(k)
            in_stack.add(k)
            for nxt in next_references_fn(node):
                cyc = _dfs_fn(nxt)
                if cyc is not None:
                    return cyc
            stack.pop()
            in_stack.remove(k)
            return None

        return _dfs_fn(graph_or_root)

    adj: dict[str, list[str]] = {}
    nodes: list[str] = []
    seen_nodes: set[str] = set()

    if isinstance(graph_or_root, Mapping):
        for src, targets in graph_or_root.items():
            sk = _node_key(src)
            if sk not in seen_nodes:
                seen_nodes.add(sk)
                nodes.append(sk)
            for tgt in targets:
                tk = _node_key(tgt)
                if tk not in seen_nodes:
                    seen_nodes.add(tk)
                    nodes.append(tk)
                adj.setdefault(sk, []).append(tk)
    else:
        for src, tgt in graph_or_root:  # type: ignore[union-attr]
            sk = _node_key(src)
            tk = _node_key(tgt)
            for k in (sk, tk):
                if k not in seen_nodes:
                    seen_nodes.add(k)
                    nodes.append(k)
            adj.setdefault(sk, []).append(tk)

    state: dict[str, int] = {}
    stack_nodes: list[str] = []

    def _dfs(node: str) -> tuple[str, ...] | None:
        state[node] = 1
        stack_nodes.append(node)
        for nxt in adj.get(node, ()):
            st = state.get(nxt, 0)
            if st == 1:
                idx = stack_nodes.index(nxt)
                return tuple(stack_nodes[idx:]) + (nxt,)
            if st == 0:
                cyc = _dfs(nxt)
                if cyc is not None:
                    return cyc
        stack_nodes.pop()
        state[node] = 2
        return None

    for n in nodes:
        if state.get(n, 0) == 0:
            cyc = _dfs(n)
            if cyc is not None:
                return cyc
    return None


def resolve_reference_chain(
    root_reference: ReferenceType,
    *,
    next_reference_fn: Callable[[Any, InstrumentContext | None], Any | None],
    context: InstrumentContext | None = None,
    max_depth: int = 64,
) -> ReferenceChainResult:
    """Follow a single-path reference chain from ``root_reference``, rejecting cycles and excessive depth."""
    _ensure_reference(root_reference)
    if max_depth < 1:
        raise ValueError("max_depth must be >= 1")

    chain: list[Any] = [root_reference]
    visited_keys: list[str] = [_node_key(root_reference)]
    visited_set: set[str] = {visited_keys[0]}
    current: Any = root_reference

    for _ in range(max_depth):
        nxt = next_reference_fn(current, context)
        if nxt is None:
            return ReferenceChainResult(
                root=root_reference,
                chain=tuple(chain),
                visited_targets=tuple(visited_keys),
                resolved_leaf=current,
            )
        if isinstance(nxt, _ALL_REFERENCE_TYPES):
            nk = _node_key(nxt)
            if nk in visited_set:
                raise InstrumentReferenceError(f"Circular reference chain detected at {nk!r}")
            visited_set.add(nk)
            visited_keys.append(nk)
            chain.append(nxt)
            current = nxt
        else:
            # Terminal resolved domain object
            return ReferenceChainResult(
                root=root_reference,
                chain=tuple(chain),
                visited_targets=tuple(visited_keys),
                resolved_leaf=nxt,
            )

    raise ValueError(f"Reference chain exceeded max_depth={max_depth}")


@dataclass(frozen=True, slots=True, kw_only=True)
class MarketReference:
    """The market (and optionally the venue) an instrument trades on.

    Shared by every instrument family; Spot re-exports it.
    """

    market_id: str
    market_type: MarketType
    venue_id: VenueId | None = None

    def __post_init__(self):
        if not isinstance(self.market_id, str) or not self.market_id.strip():
            raise InstrumentValidationError("A market identifier is required")
        object.__setattr__(self, "market_id", self.market_id.strip())
        object.__setattr__(self, "market_type", MarketType(self.market_type))
        if self.venue_id is not None:
            object.__setattr__(self, "venue_id", VenueId(self.venue_id))
