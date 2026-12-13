"""Deterministic, auditable convention resolution engine for Commodex.

Determines which convention applies to a specific commodity, instrument, market,
contract, or transaction using configurable scope hierarchies, effective-date and
point-in-time knowledge filtering, provider priority, mandatory-convention
protection, cross-family dimensional compatibility checks, and snapshot-keyed caching.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from enum import StrEnum
from threading import RLock
from types import MappingProxyType
from typing import Any, Final, cast

from ..calendar.provenance import freeze_audit_value
from ..calendar.types import UTCTimestamp
from ..units.registry import is_currency, parse_unit
from .enums import ConventionFamily, ConventionScope, OverridePolicy, SourceType
from .registry import ConventionRegistry, ConventionRegistrySnapshot
from .serialisation import fingerprint as compute_fingerprint
from .types import (
    ConventionContext,
    ConventionId,
    ConventionOverride,
    ConventionReference,
    ConventionSpec,
    ConventionVersion,
    EffectivePeriod,
    MarketConventionProfile as CoreMarketConventionProfile,
)
from .validation import validate_applicability, validate_convention

__all__ = [
    "AmbiguousResolutionError",
    "CandidateEvaluation",
    "CompatibilityIssue",
    "ConflictReport",
    "ConventionCompatibilityError",
    "ConventionNotFoundError",
    "ConventionResolution",
    "DEFAULT_RESOLUTION_HIERARCHY",
    "FamilyPrecedenceRule",
    "MandatoryConventionError",
    "ProfileResolution",
    "ReferenceCycleError",
    "ResolutionCache",
    "ResolutionConfig",
    "ResolutionContext",
    "ResolutionError",
    "ResolutionLevel",
    "ResolutionPolicyMode",
    "ResolutionStep",
    "ResolutionTrace",
    "check_applicability",
    "check_compatibility",
    "detect_conflicts",
    "explain_resolution",
    "filter_candidates",
    "find_candidates",
    "rank_candidates",
    "resolve",
    "resolve_alias",
    "resolve_benchmark",
    "resolve_collateral",
    "resolve_contract",
    "resolve_day_count",
    "resolve_delivery",
    "resolve_family",
    "resolve_many",
    "resolve_payment",
    "resolve_pricing",
    "resolve_profile",
    "resolve_quality",
    "resolve_quantity",
    "resolve_quotation",
    "resolve_reference",
    "resolve_settlement",
    "resolve_trade",
    "resolve_version",
    "trace_resolution",
]


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


from .exceptions import (
    AmbiguousConventionError as _ExcAmbiguousConventionError,
    CircularConventionReferenceError as _ExcCircularConventionReferenceError,
    ConventionNotFoundError as _ExcConventionNotFoundError,
    ConventionResolutionError as _ExcConventionResolutionError,
    IncompatibleConventionError as _ExcIncompatibleConventionError,
    OverrideNotPermittedError as _ExcOverrideNotPermittedError,
)


class ResolutionError(_ExcConventionResolutionError):
    """Base error raised when convention resolution cannot produce a valid unique result."""


class ConventionNotFoundError(ResolutionError, _ExcConventionNotFoundError):
    """Raised when no applicable convention candidate exists for the supplied context."""


class AmbiguousResolutionError(ResolutionError, _ExcAmbiguousConventionError):
    """Raised when two or more equally ranked candidates conflict without a tie-breaker."""

    def __init__(self, message: str, candidates: tuple[ConventionSpec, ...] = ()) -> None:
        super().__init__(message, candidates=[c.convention_id for c in candidates])
        self.candidates = candidates


class MandatoryConventionError(ResolutionError, _ExcOverrideNotPermittedError):
    """Raised when an override or lower-authority convention attempts to bypass a mandatory rule."""


class ReferenceCycleError(ResolutionError, _ExcCircularConventionReferenceError):
    """Raised when an alias or convention reference chain forms a cycle."""


class ConventionCompatibilityError(ResolutionError, _ExcIncompatibleConventionError):
    """Raised when resolved conventions fail cross-family compatibility checks."""

    def __init__(self, issues: tuple[CompatibilityIssue, ...]) -> None:
        self.issues = issues
        super().__init__("; ".join(issue.message for issue in issues))


# ---------------------------------------------------------------------------
# Hierarchy, policies, and family precedence (Sections 2.1 & 2.4)
# ---------------------------------------------------------------------------


class ResolutionLevel(StrEnum):
    """10-level default resolution hierarchy (highest to lowest precedence)."""

    EXPLICIT_OVERRIDE = "explicit_override"
    CONTRACT = "contract"
    INSTRUMENT = "instrument"
    PRODUCT = "product"
    PRODUCT_GROUP = "product_group"
    MARKET_SEGMENT = "market_segment"
    EXCHANGE = "exchange"
    COMMODITY = "commodity"
    JURISDICTION = "jurisdiction"
    GLOBAL = "global"

    @property
    def convention_scope(self) -> ConventionScope:
        """Map this resolution level to the core :class:`ConventionScope`."""
        return _LEVEL_TO_SCOPE[self]


_LEVEL_TO_SCOPE: Final[dict[ResolutionLevel, ConventionScope]] = {
    ResolutionLevel.EXPLICIT_OVERRIDE: ConventionScope.CONTRACT,
    ResolutionLevel.CONTRACT: ConventionScope.CONTRACT,
    ResolutionLevel.INSTRUMENT: ConventionScope.PRODUCT,
    ResolutionLevel.PRODUCT: ConventionScope.PRODUCT,
    ResolutionLevel.PRODUCT_GROUP: ConventionScope.PRODUCT,
    ResolutionLevel.MARKET_SEGMENT: ConventionScope.MARKET,
    ResolutionLevel.EXCHANGE: ConventionScope.EXCHANGE,
    ResolutionLevel.COMMODITY: ConventionScope.MARKET,
    ResolutionLevel.JURISDICTION: ConventionScope.JURISDICTION,
    ResolutionLevel.GLOBAL: ConventionScope.GLOBAL,
}

DEFAULT_RESOLUTION_HIERARCHY: Final[tuple[ResolutionLevel, ...]] = (
    ResolutionLevel.EXPLICIT_OVERRIDE,
    ResolutionLevel.CONTRACT,
    ResolutionLevel.INSTRUMENT,
    ResolutionLevel.PRODUCT,
    ResolutionLevel.PRODUCT_GROUP,
    ResolutionLevel.MARKET_SEGMENT,
    ResolutionLevel.EXCHANGE,
    ResolutionLevel.COMMODITY,
    ResolutionLevel.JURISDICTION,
    ResolutionLevel.GLOBAL,
)


class ResolutionPolicyMode(StrEnum):
    """Behavioural resolution policies (Section 2.4)."""

    STRICT = "strict"
    EXPLICIT_ONLY = "explicit_only"
    INHERITED = "inherited"
    PERMISSIVE = "permissive"
    USER_PREFERRED = "user_preferred"
    PROVIDER_PREFERRED = "provider_preferred"
    PINNED_VERSION = "pinned_version"
    POINT_IN_TIME = "point_in_time"


@dataclass(frozen=True, slots=True)
class FamilyPrecedenceRule:
    """Family-specific resolution hierarchy, mandatory scopes, and global-default rules."""

    family: ConventionFamily
    hierarchy: tuple[ResolutionLevel, ...] = DEFAULT_RESOLUTION_HIERARCHY
    mandatory_scopes: frozenset[ResolutionLevel] = frozenset()
    allow_global_default: bool = False
    allow_override_of_mandatory: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "family", ConventionFamily(self.family))
        levels = tuple(ResolutionLevel(lvl) for lvl in self.hierarchy)
        if not levels or len(set(levels)) != len(levels):
            raise ValueError("hierarchy must contain unique ResolutionLevel entries")
        object.__setattr__(self, "hierarchy", levels)
        object.__setattr__(
            self,
            "mandatory_scopes",
            frozenset(ResolutionLevel(lvl) for lvl in self.mandatory_scopes),
        )
        if type(self.allow_global_default) is not bool:
            raise TypeError("allow_global_default must be bool")
        if type(self.allow_override_of_mandatory) is not bool:
            raise TypeError("allow_override_of_mandatory must be bool")

    def level_rank(self, level: ResolutionLevel) -> int:
        try:
            return self.hierarchy.index(level)
        except ValueError:
            return len(self.hierarchy) + 1


# ---------------------------------------------------------------------------
# Resolution context & configuration (Sections 2.2 & 2.4)
# ---------------------------------------------------------------------------


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


@dataclass(frozen=True, slots=True)
class ResolutionContext:
    """Rich contextual inputs for convention resolution (Section 2.2)."""

    commodity: str | None = None
    commodity_group: str | None = None
    product: str | None = None
    product_group: str | None = None
    instrument_type: str | None = None
    contract_id: str | None = None
    exchange: str | None = None
    market_segment: str | None = None
    location: str | None = None
    jurisdiction: str | None = None
    currency: str | None = None
    counterparty_agreement: str | None = None
    effective_date: date | None = None
    as_of: datetime | UTCTimestamp | None = None
    provider_id: str | None = None
    convention_version: str | None = None
    explicit_convention_id: str | None = None
    calendar_id: str | None = None
    delivery_terms: str | None = None
    overrides: tuple[ConventionOverride, ...] = ()
    attributes: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for attr in (
            "commodity",
            "commodity_group",
            "product",
            "product_group",
            "instrument_type",
            "contract_id",
            "exchange",
            "market_segment",
            "location",
            "jurisdiction",
            "counterparty_agreement",
            "provider_id",
            "convention_version",
            "explicit_convention_id",
            "calendar_id",
            "delivery_terms",
        ):
            object.__setattr__(self, attr, _opt_text(getattr(self, attr), attr))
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
        ov = tuple(self.overrides)
        if any(not isinstance(item, ConventionOverride) for item in ov):
            raise TypeError("overrides must contain ConventionOverride instances")
        object.__setattr__(self, "overrides", ov)
        if not isinstance(self.attributes, Mapping):
            raise TypeError("attributes must be a Mapping")
        object.__setattr__(
            self, "attributes", cast(Mapping[str, object], freeze_audit_value(self.attributes))
        )

    @classmethod
    def coerce(cls, context: ResolutionContext | ConventionContext | None) -> ResolutionContext:
        if context is None:
            return cls()
        if isinstance(context, ResolutionContext):
            return context
        if isinstance(context, ConventionContext):
            spec_attrs = dict(context.contract_spec)
            return cls(
                commodity=context.commodity_id,
                product=context.product_id,
                instrument_type=context.instrument_type,
                exchange=context.exchange_id,
                market_segment=context.market_id,
                location=context.location_id,
                jurisdiction=context.jurisdiction,
                currency=context.currency,
                effective_date=context.effective_date,
                as_of=context.as_of,
                calendar_id=context.calendar_id,
                delivery_terms=context.delivery_terms,
                contract_id=str(spec_attrs["contract_id"])
                if "contract_id" in spec_attrs and spec_attrs["contract_id"] is not None
                else None,
                attributes=spec_attrs,
            )
        raise TypeError("Expected ResolutionContext, ConventionContext, or None")

    def to_convention_context(self) -> ConventionContext:
        spec_map: dict[str, object] = dict(self.attributes)
        if self.contract_id is not None:
            spec_map["contract_id"] = self.contract_id
        if self.commodity_group is not None:
            spec_map["commodity_group"] = self.commodity_group
        if self.product_group is not None:
            spec_map["product_group"] = self.product_group
        if self.counterparty_agreement is not None:
            spec_map["counterparty_agreement"] = self.counterparty_agreement
        as_of_dt = self.as_of.value if isinstance(self.as_of, UTCTimestamp) else self.as_of
        return ConventionContext(
            commodity_id=self.commodity,
            product_id=self.product,
            instrument_type=self.instrument_type,
            exchange_id=self.exchange,
            market_id=self.market_segment,
            location_id=self.location,
            jurisdiction=self.jurisdiction,
            currency=self.currency,
            effective_date=self.effective_date,
            as_of=as_of_dt,
            calendar_id=self.calendar_id,
            delivery_terms=self.delivery_terms,
            contract_spec=spec_map,
        )


@dataclass(frozen=True, slots=True)
class ResolutionConfig:
    """Configurable policy, provider priority, version pinning, and knowledge-time controls."""

    policy: ResolutionPolicyMode = ResolutionPolicyMode.INHERITED
    preferred_providers: tuple[str, ...] = ()
    pinned_version: str | None = None
    require_point_in_time: bool = False
    allow_global_default: bool = False
    confirm_override: bool = False
    family_rules: Mapping[ConventionFamily, FamilyPrecedenceRule] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "policy", ResolutionPolicyMode(self.policy))
        providers = tuple(
            dict.fromkeys(_opt_text(p, "preferred_providers[]") for p in self.preferred_providers if p)
        )
        object.__setattr__(self, "preferred_providers", providers)
        object.__setattr__(
            self, "pinned_version", _opt_text(self.pinned_version, "pinned_version")
        )
        for flag in ("require_point_in_time", "allow_global_default", "confirm_override"):
            if type(getattr(self, flag)) is not bool:
                raise TypeError(f"{flag} must be bool")
        rules: dict[ConventionFamily, FamilyPrecedenceRule] = {}
        for k, v in self.family_rules.items():
            fam = ConventionFamily(k)
            if not isinstance(v, FamilyPrecedenceRule):
                raise TypeError("family_rules values must be FamilyPrecedenceRule instances")
            rules[fam] = v
        object.__setattr__(self, "family_rules", MappingProxyType(rules))

    def rule_for(self, family: ConventionFamily | None) -> FamilyPrecedenceRule:
        if family is not None and family in self.family_rules:
            return self.family_rules[family]
        return FamilyPrecedenceRule(
            family=family or ConventionFamily.SETTLEMENT,
            allow_global_default=(
                self.allow_global_default or self.policy is ResolutionPolicyMode.PERMISSIVE
            ),
        )


# ---------------------------------------------------------------------------
# Resolution Result, Trace, Compatibility, and Conflict models (2.5 & 2.6)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ResolutionStep:
    """Single auditable step in the convention resolution path."""

    stage: str
    detail: str
    convention_id: str | None = None
    convention_version: str | None = None
    level: ResolutionLevel | None = None


@dataclass(frozen=True, slots=True)
class CandidateEvaluation:
    """Evaluation outcome for a single candidate during resolution."""

    spec: ConventionSpec
    provider_id: str | None
    level: ResolutionLevel
    applicable: bool
    reasons: tuple[str, ...] = ()
    mandatory: bool = False
    source_type: SourceType | None = None
    specificity: int = 0


@dataclass(frozen=True, slots=True)
class CompatibilityIssue:
    """Cross-family compatibility error or warning between resolved conventions."""

    left_id: str
    right_id: str
    category: str
    message: str
    severity: str = "error"


@dataclass(frozen=True, slots=True)
class ConflictReport:
    """Explicit description of conflicting candidates or mandatory-scope collisions."""

    conflict_type: str
    message: str
    candidates: tuple[ConventionSpec, ...] = ()


@dataclass(frozen=True, slots=True)
class ConventionResolution:
    """Auditable convention resolution outcome preserving full provenance (Section 2.5)."""

    convention_id: str
    convention_version: str
    resolved_convention: ConventionSpec
    matched_scope: ConventionScope
    provider_id: str | None
    effective_date: date | None
    as_of: datetime | None
    applied_overrides: tuple[ConventionOverride, ...]
    resolution_path: tuple[ResolutionStep, ...]
    warnings: tuple[str, ...]
    fingerprint: str

    @property
    def spec(self) -> ConventionSpec:
        """Alias to ``resolved_convention``."""
        return self.resolved_convention

    @property
    def parameters(self) -> Mapping[str, object]:
        """Effective parameter mapping with all applied overrides merged."""
        if not self.applied_overrides:
            return self.resolved_convention.parameters
        merged = dict(self.resolved_convention.parameters)
        for ov in self.applied_overrides:
            merged.update(ov.changes)
        return MappingProxyType(merged)


@dataclass(frozen=True, slots=True)
class ResolutionTrace:
    """Full machine-readable trace of candidate discovery, filtering, ranking, and selection."""

    family: ConventionFamily | None
    context: ResolutionContext
    config: ResolutionConfig
    discovered: tuple[CandidateEvaluation, ...]
    eligible: tuple[CandidateEvaluation, ...]
    rejected: tuple[CandidateEvaluation, ...]
    conflicts: tuple[ConflictReport, ...]
    selected: ConventionResolution | None
    steps: tuple[ResolutionStep, ...]


@dataclass(frozen=True, slots=True)
class ProfileResolution:
    """Atomic multi-family market profile resolution with cross-family compatibility verification."""

    profile_id: str
    conventions: Mapping[str, ConventionResolution]
    compatibility_issues: tuple[CompatibilityIssue, ...]
    warnings: tuple[str, ...]
    fingerprint: str


# ---------------------------------------------------------------------------
# Snapshot-keyed cache (automatically invalidated on any registry write!)
# ---------------------------------------------------------------------------


class ResolutionCache:
    """Thread-safe cache keyed by immutable :class:`ConventionRegistrySnapshot` identity."""

    def __init__(self, max_entries: int = 2048) -> None:
        self._lock = RLock()
        self._max_entries = max_entries
        self._snapshot_id: int | None = None
        self._entries: dict[tuple[Any, ...], ConventionResolution] = {}

    def get(
        self, snapshot: ConventionRegistrySnapshot, key: tuple[Any, ...]
    ) -> ConventionResolution | None:
        sid = id(snapshot)
        with self._lock:
            if self._snapshot_id != sid:
                self._entries.clear()
                self._snapshot_id = sid
                return None
            return self._entries.get(key)

    def put(
        self,
        snapshot: ConventionRegistrySnapshot,
        key: tuple[Any, ...],
        value: ConventionResolution,
    ) -> None:
        sid = id(snapshot)
        with self._lock:
            if self._snapshot_id != sid:
                self._entries.clear()
                self._snapshot_id = sid
            if len(self._entries) >= self._max_entries:
                self._entries.clear()
            self._entries[key] = value

    def invalidate(self) -> None:
        with self._lock:
            self._entries.clear()
            self._snapshot_id = None

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)


# ---------------------------------------------------------------------------
# Version constraint matching
# ---------------------------------------------------------------------------


def _parse_version_tuple(version: str) -> tuple[int, ...]:
    cleaned = version.strip().lstrip("vV")
    parts = cleaned.split(".")
    nums: list[int] = []
    for p in parts:
        if not p.isdigit():
            raise ValueError(f"Non-numeric version segment in {version!r}")
        nums.append(int(p))
    return tuple(nums)


def _version_matches_constraint(candidate_version: str, constraint: str) -> bool:
    """Evaluate exact version labels or comparator constraints (e.g. ``'>=1.0.0,<2.0.0'``)."""
    clauses = [c.strip() for c in constraint.split(",") if c.strip()]
    if not clauses:
        return True
    for clause in clauses:
        matched_op = None
        for op in (">=", "<=", "==", "!=", ">", "<"):
            if clause.startswith(op):
                matched_op = op
                rhs = clause[len(op) :].strip()
                break
        if matched_op is None:
            if str(candidate_version) != clause:
                return False
            continue
        if matched_op == "==":
            if str(candidate_version) != rhs:
                return False
            continue
        if matched_op == "!=":
            if str(candidate_version) == rhs:
                return False
            continue
        try:
            lhs_t = _parse_version_tuple(str(candidate_version))
            rhs_t = _parse_version_tuple(rhs)
        except ValueError:
            # Lexical fallback for non-numeric version tags
            lhs_s, rhs_s = str(candidate_version), rhs
            ok = (
                (lhs_s >= rhs_s)
                if matched_op == ">="
                else (lhs_s <= rhs_s)
                if matched_op == "<="
                else (lhs_s > rhs_s)
                if matched_op == ">"
                else (lhs_s < rhs_s)
            )
            if not ok:
                return False
            continue
        max_len = max(len(lhs_t), len(rhs_t))
        lhs_pad = lhs_t + (0,) * (max_len - len(lhs_t))
        rhs_pad = rhs_t + (0,) * (max_len - len(rhs_t))
        ok = (
            (lhs_pad >= rhs_pad)
            if matched_op == ">="
            else (lhs_pad <= rhs_pad)
            if matched_op == "<="
            else (lhs_pad > rhs_pad)
            if matched_op == ">"
            else (lhs_pad < rhs_pad)
        )
        if not ok:
            return False
    return True


# ---------------------------------------------------------------------------
# Candidate inspection, scope inference, applicability, and ranking
# ---------------------------------------------------------------------------

# Mapping from ConventionSpec.parameters keys to ResolutionContext attribute names
_SCOPE_MATCH_FIELDS: Final[tuple[tuple[str, str, ResolutionLevel], ...]] = (
    ("contract_id", "contract_id", ResolutionLevel.CONTRACT),
    ("counterparty_agreement", "counterparty_agreement", ResolutionLevel.CONTRACT),
    ("instrument_type", "instrument_type", ResolutionLevel.INSTRUMENT),
    ("product", "product", ResolutionLevel.PRODUCT),
    ("product_id", "product", ResolutionLevel.PRODUCT),
    ("product_group", "product_group", ResolutionLevel.PRODUCT_GROUP),
    ("market_segment", "market_segment", ResolutionLevel.MARKET_SEGMENT),
    ("market_id", "market_segment", ResolutionLevel.MARKET_SEGMENT),
    ("exchange", "exchange", ResolutionLevel.EXCHANGE),
    ("exchange_id", "exchange", ResolutionLevel.EXCHANGE),
    ("commodity", "commodity", ResolutionLevel.COMMODITY),
    ("commodity_id", "commodity", ResolutionLevel.COMMODITY),
    ("commodity_group", "commodity_group", ResolutionLevel.COMMODITY),
    ("jurisdiction", "jurisdiction", ResolutionLevel.JURISDICTION),
    ("location", "location", ResolutionLevel.MARKET_SEGMENT),
    ("location_id", "location", ResolutionLevel.MARKET_SEGMENT),
)


def _snapshot(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
) -> ConventionRegistrySnapshot:
    if isinstance(registry, ConventionRegistrySnapshot):
        return registry
    if isinstance(registry, ConventionRegistry):
        return registry.snapshot()
    raise TypeError("Expected ConventionRegistry or ConventionRegistrySnapshot")


def _infer_level(spec: ConventionSpec) -> ResolutionLevel:
    raw_scope = spec.parameters.get("scope")
    if isinstance(raw_scope, ResolutionLevel):
        return raw_scope
    if isinstance(raw_scope, str):
        norm = raw_scope.strip().lower()
        for lvl in ResolutionLevel:
            if lvl.value == norm:
                return lvl
    for param_key, _, lvl in _SCOPE_MATCH_FIELDS:
        if spec.parameters.get(param_key) is not None:
            return lvl
    return ResolutionLevel.GLOBAL


def _infer_source_type(spec: ConventionSpec) -> SourceType | None:
    raw = spec.parameters.get("source_type")
    if isinstance(raw, SourceType):
        return raw
    if isinstance(raw, str):
        try:
            return SourceType(raw.strip().lower())
        except ValueError:
            return None
    return None


def _is_mandatory_candidate(
    spec: ConventionSpec,
    level: ResolutionLevel,
    family_rule: FamilyPrecedenceRule,
) -> bool:
    if spec.parameters.get("mandatory") is True:
        return True
    return level in family_rule.mandatory_scopes


def _spec_matches_value(expected: object, actual: str | None) -> bool:
    if actual is None:
        return False
    if isinstance(expected, (tuple, list, frozenset, set)):
        return any(str(item).strip().upper() == actual.strip().upper() for item in expected)
    return str(expected).strip().upper() == actual.strip().upper()


def check_applicability(
    spec: ConventionSpec,
    context: ResolutionContext | ConventionContext | None = None,
    *,
    config: ResolutionConfig | None = None,
    provider_id: str | None = None,
) -> CandidateEvaluation:
    """Evaluate whether ``spec`` is applicable to ``context`` under ``config``."""
    ctx = ResolutionContext.coerce(context)
    cfg = config or ResolutionConfig()
    family_rule = cfg.rule_for(ConventionFamily(spec.family))
    level = _infer_level(spec)
    mandatory = _is_mandatory_candidate(spec, level, family_rule)
    source_type = _infer_source_type(spec)
    reasons: list[str] = []

    # 1. Point-in-time knowledge-time enforcement
    enforce_pit = cfg.require_point_in_time or cfg.policy is ResolutionPolicyMode.POINT_IN_TIME
    if enforce_pit and ctx.as_of is None:
        reasons.append("POINT_IN_TIME resolution requires context.as_of knowledge timestamp")
    if ctx.as_of is not None and spec.published_at is not None:
        as_of_dt = ctx.as_of.value if isinstance(ctx.as_of, UTCTimestamp) else ctx.as_of
        if spec.published_at > as_of_dt:
            reasons.append(
                f"published_at ({spec.published_at.isoformat()}) is after as_of ({as_of_dt.isoformat()})"
            )

    # 2. Effective-date filtering
    if ctx.effective_date is None:
        if spec.effective_period != EffectivePeriod():
            reasons.append("Bounded effective_period requires context.effective_date")
    elif not spec.effective_period.contains(ctx.effective_date):
        reasons.append(
            f"effective_date {ctx.effective_date} outside effective_period "
            f"[{spec.effective_period.start}, {spec.effective_period.end}]"
        )

    # 3. Version constraint enforcement (independent of policy!)
    version_constraint = cfg.pinned_version or ctx.convention_version
    if cfg.policy is ResolutionPolicyMode.PINNED_VERSION and version_constraint is None:
        reasons.append("PINNED_VERSION policy requires convention_version or config.pinned_version")
    if version_constraint is not None and not _version_matches_constraint(
        str(spec.version), version_constraint
    ):
        reasons.append(
            f"version {spec.version!r} does not satisfy constraint {version_constraint!r}"
        )

    # 4. Explicit provider filter on context
    if ctx.provider_id is not None and provider_id != ctx.provider_id:
        reasons.append(f"provider {provider_id!r} != requested provider {ctx.provider_id!r}")

    # 5. Global default permission check
    if level is ResolutionLevel.GLOBAL and not (
        family_rule.allow_global_default
        or cfg.allow_global_default
        or cfg.policy is ResolutionPolicyMode.PERMISSIVE
        or ctx.explicit_convention_id == str(spec.convention_id)
    ):
        reasons.append("Global default convention is not permitted by current policy/family rule")

    # 6. Core ConventionContext applicability check (required_context + dimensional/currency)
    try:
        validate_applicability(spec, ctx.to_convention_context())
    except ValueError as exc:
        reasons.append(str(exc))

    # 7. Scope-dimension matching
    specificity = 0
    for param_key, ctx_attr, _ in _SCOPE_MATCH_FIELDS:
        if param_key in spec.parameters and spec.parameters[param_key] is not None:
            expected = spec.parameters[param_key]
            actual = getattr(ctx, ctx_attr)
            if not _spec_matches_value(expected, actual):
                reasons.append(
                    f"scope parameter {param_key}={expected!r} does not match context.{ctx_attr}={actual!r}"
                )
            else:
                specificity += 1

    # Explicit currency match if convention restricts currency
    if (
        "currency" in spec.parameters
        and spec.parameters["currency"] is not None
        and ctx.currency is not None
    ):
        if not _spec_matches_value(spec.parameters["currency"], ctx.currency):
            reasons.append(
                f"currency {spec.parameters['currency']!r} does not match context.currency={ctx.currency!r}"
            )
        else:
            specificity += 1

    return CandidateEvaluation(
        spec=spec,
        provider_id=provider_id,
        level=level,
        applicable=(len(reasons) == 0),
        reasons=tuple(reasons),
        mandatory=mandatory,
        source_type=source_type,
        specificity=specificity,
    )


def resolve_alias(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    alias: str,
) -> ConventionId:
    """Resolve an alias chain to its canonical :class:`ConventionId` with cycle detection."""
    snap = _snapshot(registry)
    current = ConventionId(alias)
    visited: set[str] = set()
    while current in snap.aliases:
        if current in visited:
            raise ReferenceCycleError(f"Alias cycle detected involving {current!r}")
        visited.add(current)
        current = snap.aliases[current]
    if current not in snap.definitions:
        raise ConventionNotFoundError(f"Unknown convention or alias {alias!r}")
    return current


def resolve_reference(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    reference: ConventionReference | str,
    *,
    context: ResolutionContext | ConventionContext | None = None,
    config: ResolutionConfig | None = None,
) -> ConventionResolution:
    """Resolve an explicit :class:`ConventionReference`, following ``refers_to`` chains safely."""
    snap = _snapshot(registry)
    ctx = ResolutionContext.coerce(context)
    cfg = config or ResolutionConfig()

    ref = (
        reference
        if isinstance(reference, ConventionReference)
        else ConventionReference(reference)
    )
    visited: set[tuple[str, str | None]] = set()
    current_id = str(ref.convention_id)
    current_ver = str(ref.version) if ref.version is not None else None
    path: list[ResolutionStep] = []

    while True:
        canonical = str(resolve_alias(snap, current_id))
        visit_key = (canonical, current_ver)
        if visit_key in visited:
            raise ReferenceCycleError(
                f"Convention reference cycle detected at {canonical!r}@{current_ver!r}"
            )
        visited.add(visit_key)
        path.append(
            ResolutionStep(
                stage="reference",
                detail=f"Following reference to {canonical}"
                + (f"@{current_ver}" if current_ver else ""),
                convention_id=canonical,
                convention_version=current_ver,
            )
        )

        scoped_ctx = replace(
            ctx,
            explicit_convention_id=canonical,
            convention_version=current_ver or ctx.convention_version,
        )
        res = resolve(snap, context=scoped_ctx, config=cfg, reference=ConventionReference(canonical, current_ver))
        next_ref = res.resolved_convention.parameters.get("refers_to")
        if next_ref is None:
            return replace(res, resolution_path=tuple(path) + res.resolution_path)
        if isinstance(next_ref, ConventionReference):
            current_id = str(next_ref.convention_id)
            current_ver = str(next_ref.version) if next_ref.version is not None else None
        elif isinstance(next_ref, str):
            current_id = next_ref
            current_ver = None
        else:
            raise ResolutionError(f"Invalid refers_to target in {canonical!r}: {next_ref!r}")


def resolve_version(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    convention_id: str,
    *,
    version_constraint: str | None = None,
    context: ResolutionContext | ConventionContext | None = None,
    config: ResolutionConfig | None = None,
) -> ConventionSpec:
    """Select the unique applicable version of ``convention_id`` matching ``version_constraint``."""
    snap = _snapshot(registry)
    canonical = str(resolve_alias(snap, convention_id))
    ctx = ResolutionContext.coerce(context)
    if version_constraint is not None:
        ctx = replace(ctx, convention_version=version_constraint)
    cfg = config or ResolutionConfig()

    entries = snap.definitions[canonical]
    evals = [
        check_applicability(entry.spec, ctx, config=cfg, provider_id=entry.provider_id)
        for ver in sorted(entries)
        for entry in (entries[ver],)
    ]
    eligible = [ev.spec for ev in evals if ev.applicable]
    if not eligible:
        details = "; ".join(f"{ev.spec.version}: {', '.join(ev.reasons)}" for ev in evals)
        raise ConventionNotFoundError(f"No applicable version for {canonical!r}: {details}")
    if len(eligible) > 1:
        raise AmbiguousResolutionError(
            f"Multiple applicable versions for {canonical!r}: {[str(s.version) for s in eligible]}",
            candidates=tuple(eligible),
        )
    return eligible[0]


def find_candidates(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    *,
    family: ConventionFamily | str | None = None,
    convention_id: str | None = None,
) -> tuple[CandidateEvaluation, ...]:
    """Enumerate all candidate definitions from an immutable registry snapshot in canonical order."""
    snap = _snapshot(registry)
    target_family = ConventionFamily(family) if family is not None else None
    target_id = str(resolve_alias(snap, convention_id)) if convention_id is not None else None

    found: list[CandidateEvaluation] = []
    for key in sorted(snap.definitions):
        if target_id is not None and key != target_id:
            continue
        versions = snap.definitions[key]
        for ver in sorted(versions):
            entry = versions[ver]
            spec = entry.spec
            if target_family is not None and spec.family != target_family:
                continue
            level = _infer_level(spec)
            found.append(
                CandidateEvaluation(
                    spec=spec,
                    provider_id=entry.provider_id,
                    level=level,
                    applicable=True,
                    mandatory=bool(spec.parameters.get("mandatory", False)),
                    source_type=_infer_source_type(spec),
                )
            )
    return tuple(found)


def filter_candidates(
    candidates: Iterable[CandidateEvaluation | ConventionSpec],
    context: ResolutionContext | ConventionContext | None = None,
    *,
    config: ResolutionConfig | None = None,
) -> tuple[tuple[CandidateEvaluation, ...], tuple[CandidateEvaluation, ...]]:
    """Split candidates into ``(eligible, rejected)`` with auditable rejection reasons."""
    ctx = ResolutionContext.coerce(context)
    cfg = config or ResolutionConfig()
    eligible: list[CandidateEvaluation] = []
    rejected: list[CandidateEvaluation] = []

    for item in candidates:
        if isinstance(item, CandidateEvaluation):
            ev = check_applicability(item.spec, ctx, config=cfg, provider_id=item.provider_id)
        else:
            ev = check_applicability(item, ctx, config=cfg)
        if ev.applicable:
            eligible.append(ev)
        else:
            rejected.append(ev)

    return (tuple(eligible), tuple(rejected))


def _rank_key(
    ev: CandidateEvaluation,
    *,
    family_rule: FamilyPrecedenceRule,
    config: ResolutionConfig,
    context: ResolutionContext,
) -> tuple[int, int, int, int, int]:
    """Deterministic precedence key (lower tuple sorts first).

    Excludes ``convention_id``/``version`` so true ties are detected explicitly
    rather than silently broken by alphabetical order!
    """
    # 0. Mandatory conventions take absolute precedence over non-mandatory overrides
    mandatory_rank = 0 if ev.mandatory else 1

    # 1. Explicit match on convention_id
    explicit_rank = (
        0
        if context.explicit_convention_id is not None
        and str(ev.spec.convention_id) == context.explicit_convention_id
        else 1
    )

    # 2. Scope hierarchy position (family-specific precedence)
    level_rank = family_rule.level_rank(ev.level)

    # 3. Specificity (more matching context dimensions wins within the same scope level)
    specificity_rank = -ev.specificity

    # 4. Provider / user preference policy
    provider_rank = 1000
    if config.policy is ResolutionPolicyMode.USER_PREFERRED:
        if ev.source_type is SourceType.USER_DEFINED or ev.provider_id is None:
            provider_rank = 0
        else:
            provider_rank = 1
    elif config.preferred_providers:
        if ev.provider_id in config.preferred_providers:
            provider_rank = config.preferred_providers.index(ev.provider_id)
    elif config.policy is ResolutionPolicyMode.PROVIDER_PREFERRED and context.provider_id:
        provider_rank = 0 if ev.provider_id == context.provider_id else 1

    return (mandatory_rank, explicit_rank, level_rank, specificity_rank, provider_rank)


def rank_candidates(
    candidates: Iterable[CandidateEvaluation],
    *,
    family: ConventionFamily | str | None = None,
    config: ResolutionConfig | None = None,
    context: ResolutionContext | ConventionContext | None = None,
) -> tuple[CandidateEvaluation, ...]:
    """Deterministically rank eligible candidates irrespective of registration order."""
    cfg = config or ResolutionConfig()
    ctx = ResolutionContext.coerce(context)
    cand_list = list(candidates)
    if not cand_list:
        return ()
    fam = (
        ConventionFamily(family)
        if family is not None
        else ConventionFamily(cand_list[0].spec.family)
    )
    family_rule = cfg.rule_for(fam)
    return tuple(
        sorted(
            cand_list,
            key=lambda ev: (
                _rank_key(ev, family_rule=family_rule, config=cfg, context=ctx),
                str(ev.spec.convention_id),
                str(ev.spec.version),
            ),
        )
    )


def detect_conflicts(
    ranked_candidates: Sequence[CandidateEvaluation],
    *,
    family: ConventionFamily | str | None = None,
    config: ResolutionConfig | None = None,
    context: ResolutionContext | ConventionContext | None = None,
) -> tuple[ConflictReport, ...]:
    """Detect tied equally-applicable candidates and mandatory-convention collisions."""
    if not ranked_candidates:
        return ()
    cfg = config or ResolutionConfig()
    ctx = ResolutionContext.coerce(context)
    fam = (
        ConventionFamily(family)
        if family is not None
        else ConventionFamily(ranked_candidates[0].spec.family)
    )
    family_rule = cfg.rule_for(fam)
    conflicts: list[ConflictReport] = []

    top_key = _rank_key(ranked_candidates[0], family_rule=family_rule, config=cfg, context=ctx)
    tied = [
        ev
        for ev in ranked_candidates
        if _rank_key(ev, family_rule=family_rule, config=cfg, context=ctx) == top_key
    ]
    if len(tied) > 1:
        ids = ", ".join(f"{ev.spec.convention_id}@{ev.spec.version}" for ev in tied)
        conflicts.append(
            ConflictReport(
                conflict_type="ambiguous_tie",
                message=f"Equally applicable conflicting conventions for {fam.value}: {ids}",
                candidates=tuple(ev.spec for ev in tied),
            )
        )

    # Check if a mandatory candidate conflicts with a higher-scope non-mandatory bilateral candidate
    mandatory_cands = [ev for ev in ranked_candidates if ev.mandatory]
    non_mandatory_higher = [
        ev
        for ev in ranked_candidates
        if not ev.mandatory
        and any(
            family_rule.level_rank(ev.level) < family_rule.level_rank(m.level)
            for m in mandatory_cands
        )
    ]
    if mandatory_cands and non_mandatory_higher and not family_rule.allow_override_of_mandatory:
        conflicts.append(
            ConflictReport(
                conflict_type="mandatory_override_conflict",
                message=(
                    f"Mandatory convention {mandatory_cands[0].spec.convention_id!r} "
                    f"cannot be overridden by lower-authority candidate "
                    f"{non_mandatory_higher[0].spec.convention_id!r}"
                ),
                candidates=(mandatory_cands[0].spec, non_mandatory_higher[0].spec),
            )
        )

    return tuple(conflicts)


# ---------------------------------------------------------------------------
# Cross-family compatibility verification (Section 2.6)
# ---------------------------------------------------------------------------


def check_compatibility(
    resolved: Mapping[str, ConventionResolution] | Sequence[ConventionResolution],
) -> tuple[CompatibilityIssue, ...]:
    """Validate dimensional, currency, and settlement/delivery compatibility across families."""
    res_list = list(resolved.values()) if isinstance(resolved, Mapping) else list(resolved)
    by_family: dict[ConventionFamily, list[ConventionResolution]] = {}
    for item in res_list:
        fam = ConventionFamily(item.resolved_convention.family)
        by_family.setdefault(fam, []).append(item)

    issues: list[CompatibilityIssue] = []

    # 1. Pricing / Quotation vs Quantity dimensional compatibility via commodex.core.units
    price_holders = [
        *by_family.get(ConventionFamily.PRICING, ()),
        *by_family.get(ConventionFamily.QUOTATION, ()),
    ]
    qty_holders = by_family.get(ConventionFamily.QUANTITY, ())
    for p_res in price_holders:
        p_unit_str = p_res.parameters.get("price_unit")
        if not isinstance(p_unit_str, str) or not p_unit_str.strip():
            continue
        for q_res in qty_holders:
            q_unit_str = q_res.parameters.get("quantity_unit") or q_res.parameters.get("unit")
            if not isinstance(q_unit_str, str) or not q_unit_str.strip():
                continue
            try:
                p_u = parse_unit(p_unit_str)
                q_u = parse_unit(q_unit_str)
                product = (1 * p_u * (1 * q_u)).to_reduced_units()
                if not is_currency(product):
                    issues.append(
                        CompatibilityIssue(
                            left_id=p_res.convention_id,
                            right_id=q_res.convention_id,
                            category="dimensional",
                            message=(
                                f"Incompatible dimensions: price_unit={p_unit_str!r} "
                                f"and quantity_unit={q_unit_str!r} reduce to {product.units}, not currency"
                            ),
                        )
                    )
            except Exception as exc:
                issues.append(
                    CompatibilityIssue(
                        left_id=p_res.convention_id,
                        right_id=q_res.convention_id,
                        category="dimensional",
                        message=f"Failed dimensional compatibility check: {exc}",
                    )
                )

    # 2. Settlement vs Delivery consistency (pure cash settlement vs mandatory physical delivery)
    for s_res in by_family.get(ConventionFamily.SETTLEMENT, ()):
        s_method = str(s_res.parameters.get("method", "")).lower()
        for d_res in by_family.get(ConventionFamily.DELIVERY, ()):
            if s_method == "cash" and d_res.parameters.get("mandatory_physical") is True:
                issues.append(
                    CompatibilityIssue(
                        left_id=s_res.convention_id,
                        right_id=d_res.convention_id,
                        category="settlement_delivery",
                        message=(
                            f"Cash settlement {s_res.convention_id!r} is incompatible with "
                            f"mandatory physical delivery {d_res.convention_id!r}"
                        ),
                    )
                )

    # 3. Settlement vs Payment currency mismatch without FX rule
    for s_res in by_family.get(ConventionFamily.SETTLEMENT, ()):
        s_ccy = s_res.parameters.get("currency")
        if not isinstance(s_ccy, str):
            continue
        for pay_res in by_family.get(ConventionFamily.PAYMENT, ()):
            pay_ccy = pay_res.parameters.get("currency")
            has_fx = bool(
                s_res.parameters.get("fx_benchmark_id")
                or s_res.parameters.get("fx_reference")
                or pay_res.parameters.get("fx_reference")
            )
            if isinstance(pay_ccy, str) and s_ccy.upper() != pay_ccy.upper() and not has_fx:
                issues.append(
                    CompatibilityIssue(
                        left_id=s_res.convention_id,
                        right_id=pay_res.convention_id,
                        category="currency",
                        message=(
                            f"Settlement currency {s_ccy.upper()} conflicts with payment currency "
                            f"{pay_ccy.upper()} without an explicit FX conversion reference"
                        ),
                    )
                )

    return tuple(issues)


# ---------------------------------------------------------------------------
# Core resolution engine & tracing (Sections 2.3, 2.5, 2.6)
# ---------------------------------------------------------------------------


def _apply_overrides(
    selected: CandidateEvaluation,
    *,
    snapshot: ConventionRegistrySnapshot,
    context: ResolutionContext,
    config: ResolutionConfig,
    family_rule: FamilyPrecedenceRule,
    steps: list[ResolutionStep],
) -> tuple[ConventionSpec, tuple[ConventionOverride, ...]]:
    matching_overrides: list[ConventionOverride] = []
    spec = selected.spec
    for ov in context.overrides:
        target_id = str(ov.target.convention_id)
        if target_id in snapshot.aliases:
            target_id = str(resolve_alias(snapshot, target_id))
        if target_id != str(spec.convention_id):
            continue
        if ov.target.version is not None and str(ov.target.version) != str(spec.version):
            continue
        matching_overrides.append(ov)

    if not matching_overrides:
        return (spec, ())

    if selected.mandatory and not family_rule.allow_override_of_mandatory:
        raise MandatoryConventionError(
            f"Mandatory convention {spec.convention_id!r} cannot be overridden"
        )
    if snapshot.override_policy is OverridePolicy.DENY:
        raise PermissionError("Registry override_policy is DENY")
    if (
        snapshot.override_policy is OverridePolicy.REQUIRE_CONFIRMATION
        and not config.confirm_override
    ):
        raise PermissionError("Explicit confirm_override=True is required by registry policy")

    merged_params = dict(spec.parameters)
    for ov in matching_overrides:
        unknown_keys = set(ov.changes.keys()) - set(spec.parameters.keys())
        if unknown_keys:
            raise ResolutionError(
                f"Override targets unknown parameters {sorted(unknown_keys)} on {spec.convention_id!r}"
            )
        merged_params.update(ov.changes)
        steps.append(
            ResolutionStep(
                stage="override",
                detail=f"Applied override ({ov.reason}): {sorted(ov.changes.keys())}",
                convention_id=str(spec.convention_id),
                convention_version=str(spec.version),
                level=ResolutionLevel.EXPLICIT_OVERRIDE,
            )
        )

    effective_spec = replace(spec, parameters=merged_params)
    validate_convention(effective_spec, context=context.to_convention_context())
    return (effective_spec, tuple(matching_overrides))


def _resolve_core(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    *,
    family: ConventionFamily | str | None = None,
    reference: ConventionReference | str | None = None,
    context: ResolutionContext | ConventionContext | None = None,
    config: ResolutionConfig | None = None,
    cache: ResolutionCache | None = None,
) -> ResolutionTrace:
    snap = _snapshot(registry)
    ctx = ResolutionContext.coerce(context)
    cfg = config or ResolutionConfig()
    target_family = ConventionFamily(family) if family is not None else None
    steps: list[ResolutionStep] = []
    warnings: list[str] = []

    ref_id: str | None = None
    ref_ver: str | None = None
    if reference is not None:
        if isinstance(reference, ConventionReference):
            ref_id = str(reference.convention_id)
            ref_ver = str(reference.version) if reference.version is not None else None
        else:
            ref_id = str(reference)
    elif ctx.explicit_convention_id is not None:
        ref_id = ctx.explicit_convention_id

    if ref_ver is not None:
        ctx = replace(ctx, convention_version=ref_ver)
    if ref_id is not None:
        canonical_ref = str(resolve_alias(snap, ref_id))
        ctx = replace(ctx, explicit_convention_id=canonical_ref)
        ref_id = canonical_ref

    if cfg.policy is ResolutionPolicyMode.EXPLICIT_ONLY and ref_id is None:
        raise ConventionNotFoundError(
            "EXPLICIT_ONLY policy requires an explicit convention reference or explicit_convention_id"
        )

    cache_key: tuple[Any, ...] | None = None
    if cache is not None and not ctx.overrides:
        cache_key = (
            target_family,
            ref_id,
            ctx.commodity,
            ctx.commodity_group,
            ctx.product,
            ctx.product_group,
            ctx.instrument_type,
            ctx.contract_id,
            ctx.exchange,
            ctx.market_segment,
            ctx.location,
            ctx.jurisdiction,
            ctx.currency,
            ctx.counterparty_agreement,
            ctx.effective_date,
            ctx.as_of,
            ctx.provider_id,
            ctx.convention_version,
            ctx.explicit_convention_id,
            ctx.calendar_id,
            ctx.delivery_terms,
            compute_fingerprint(dict(ctx.attributes)) if ctx.attributes else "",
            cfg.policy,
            cfg.preferred_providers,
            cfg.pinned_version,
            cfg.require_point_in_time,
            cfg.allow_global_default,
        )
        cached = cache.get(snap, cache_key)
        if cached is not None:
            return ResolutionTrace(
                family=target_family,
                context=ctx,
                config=cfg,
                discovered=(),
                eligible=(),
                rejected=(),
                conflicts=(),
                selected=cached,
                steps=(
                    ResolutionStep(
                        stage="cache_hit",
                        detail=f"Returned cached resolution for {cached.convention_id}@{cached.convention_version}",
                        convention_id=cached.convention_id,
                        convention_version=cached.convention_version,
                    ),
                ),
            )

    discovered = find_candidates(snap, family=target_family, convention_id=ref_id)
    steps.append(
        ResolutionStep(
            stage="discover",
            detail=f"Discovered {len(discovered)} candidates"
            + (f" for family={target_family.value}" if target_family else ""),
        )
    )

    eligible, rejected = filter_candidates(discovered, ctx, config=cfg)
    steps.append(
        ResolutionStep(
            stage="filter",
            detail=f"{len(eligible)} eligible, {len(rejected)} rejected",
        )
    )

    ranked = rank_candidates(eligible, family=target_family, config=cfg, context=ctx)
    conflicts = detect_conflicts(ranked, family=target_family, config=cfg, context=ctx)

    if not ranked:
        return ResolutionTrace(
            family=target_family,
            context=ctx,
            config=cfg,
            discovered=discovered,
            eligible=eligible,
            rejected=rejected,
            conflicts=conflicts,
            selected=None,
            steps=tuple(steps),
        )

    winner = ranked[0]
    fam = ConventionFamily(winner.spec.family)
    family_rule = cfg.rule_for(fam)

    if winner.level is ResolutionLevel.GLOBAL and cfg.policy is ResolutionPolicyMode.PERMISSIVE:
        warnings.append(
            f"Fell back to GLOBAL default convention {winner.spec.convention_id}@{winner.spec.version}"
        )
        steps.append(
            ResolutionStep(
                stage="fallback",
                detail=f"Permissive fallback selected global default {winner.spec.convention_id}",
                convention_id=str(winner.spec.convention_id),
                convention_version=str(winner.spec.version),
                level=ResolutionLevel.GLOBAL,
            )
        )

    if conflicts:
        return ResolutionTrace(
            family=fam,
            context=ctx,
            config=cfg,
            discovered=discovered,
            eligible=ranked,
            rejected=rejected,
            conflicts=conflicts,
            selected=None,
            steps=tuple(steps),
        )

    effective_spec, applied_overrides = _apply_overrides(
        winner,
        snapshot=snap,
        context=ctx,
        config=cfg,
        family_rule=family_rule,
        steps=steps,
    )

    matched_scope = (
        ConventionScope.CONTRACT if applied_overrides else winner.level.convention_scope
    )
    steps.append(
        ResolutionStep(
            stage="select",
            detail=f"Selected {effective_spec.convention_id}@{effective_spec.version} at level={winner.level.value}",
            convention_id=str(effective_spec.convention_id),
            convention_version=str(effective_spec.version),
            level=winner.level,
        )
    )

    as_of_dt = ctx.as_of.value if isinstance(ctx.as_of, UTCTimestamp) else ctx.as_of
    fp = compute_fingerprint(
        {
            "convention_id": str(effective_spec.convention_id),
            "convention_version": str(effective_spec.version),
            "parameters": dict(effective_spec.parameters),
            "matched_scope": matched_scope.value,
            "provider_id": winner.provider_id,
        }
    )

    resolution = ConventionResolution(
        convention_id=str(effective_spec.convention_id),
        convention_version=str(effective_spec.version),
        resolved_convention=effective_spec,
        matched_scope=matched_scope,
        provider_id=winner.provider_id,
        effective_date=ctx.effective_date,
        as_of=as_of_dt,
        applied_overrides=applied_overrides,
        resolution_path=tuple(steps),
        warnings=tuple(warnings),
        fingerprint=fp,
    )

    if cache is not None and cache_key is not None:
        cache.put(snap, cache_key, resolution)

    return ResolutionTrace(
        family=fam,
        context=ctx,
        config=cfg,
        discovered=discovered,
        eligible=ranked,
        rejected=rejected,
        conflicts=(),
        selected=resolution,
        steps=tuple(steps),
    )


def trace_resolution(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    *,
    family: ConventionFamily | str | None = None,
    reference: ConventionReference | str | None = None,
    context: ResolutionContext | ConventionContext | None = None,
    config: ResolutionConfig | None = None,
) -> ResolutionTrace:
    """Run resolution and return the full :class:`ResolutionTrace` without raising on conflicts."""
    return _resolve_core(
        registry,
        family=family,
        reference=reference,
        context=context,
        config=config,
    )


def explain_resolution(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    *,
    family: ConventionFamily | str | None = None,
    reference: ConventionReference | str | None = None,
    context: ResolutionContext | ConventionContext | None = None,
    config: ResolutionConfig | None = None,
) -> str:
    """Produce a human-readable audit explanation of how resolution succeeded or failed."""
    trace = trace_resolution(
        registry,
        family=family,
        reference=reference,
        context=context,
        config=config,
    )
    lines: list[str] = []
    if trace.selected is not None:
        sel = trace.selected
        lines.append(
            f"RESOLVED: {sel.convention_id}@{sel.convention_version} "
            f"(scope={sel.matched_scope.value}, provider={sel.provider_id}, fingerprint={sel.fingerprint})"
        )
    elif trace.conflicts:
        lines.append("CONFLICT:")
        for c in trace.conflicts:
            lines.append(f"  - [{c.conflict_type}] {c.message}")
    else:
        lines.append("NOT FOUND: No applicable convention candidate.")

    lines.append(f"Discovered={len(trace.discovered)}, Eligible={len(trace.eligible)}, Rejected={len(trace.rejected)}")
    for step in trace.steps:
        lines.append(f"  [{step.stage}] {step.detail}")
    for rej in trace.rejected:
        lines.append(
            f"  [rejected] {rej.spec.convention_id}@{rej.spec.version}: {'; '.join(rej.reasons)}"
        )
    return "\n".join(lines)


def resolve(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    *,
    family: ConventionFamily | str | None = None,
    reference: ConventionReference | str | None = None,
    context: ResolutionContext | ConventionContext | None = None,
    config: ResolutionConfig | None = None,
    cache: ResolutionCache | None = None,
) -> ConventionResolution:
    """Resolve a single applicable convention deterministically against an immutable snapshot."""
    trace = _resolve_core(
        registry,
        family=family,
        reference=reference,
        context=context,
        config=config,
        cache=cache,
    )
    if trace.conflicts:
        for conflict in trace.conflicts:
            if conflict.conflict_type == "mandatory_override_conflict":
                raise MandatoryConventionError(conflict.message)
        raise AmbiguousResolutionError(
            trace.conflicts[0].message,
            candidates=trace.conflicts[0].candidates,
        )
    if trace.selected is None:
        rej_summary = "; ".join(
            f"{r.spec.convention_id}@{r.spec.version}: {', '.join(r.reasons)}"
            for r in trace.rejected[:5]
        )
        raise ConventionNotFoundError(
            f"No applicable convention found"
            + (f" for family={trace.family.value}" if trace.family else "")
            + (f" ({rej_summary})" if rej_summary else "")
        )
    return trace.selected


def resolve_family(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    family: ConventionFamily | str,
    context: ResolutionContext | ConventionContext | None = None,
    *,
    config: ResolutionConfig | None = None,
    cache: ResolutionCache | None = None,
) -> ConventionResolution:
    """Resolve the applicable convention for a specific :class:`ConventionFamily`."""
    return resolve(
        registry,
        family=ConventionFamily(family),
        context=context,
        config=config,
        cache=cache,
    )


def resolve_many(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    requests: Mapping[str, ConventionFamily | ConventionReference | str]
    | Iterable[ConventionFamily | ConventionReference | str],
    context: ResolutionContext | ConventionContext | None = None,
    *,
    config: ResolutionConfig | None = None,
    check_cross_family_compatibility: bool = True,
    cache: ResolutionCache | None = None,
) -> dict[str, ConventionResolution]:
    """Atomically resolve multiple conventions against a single consistent snapshot."""
    snap = _snapshot(registry)
    results: dict[str, ConventionResolution] = {}

    if isinstance(requests, Mapping):
        pairs = list(requests.items())
    else:
        pairs = [
            (req.value if isinstance(req, ConventionFamily) else str(req), req)
            for req in requests
        ]

    for role, target in pairs:
        if isinstance(target, ConventionFamily):
            res = resolve_family(snap, target, context=context, config=config, cache=cache)
        elif isinstance(target, ConventionReference):
            res = resolve_reference(snap, target, context=context, config=config)
        elif isinstance(target, str) and target in {f.value for f in ConventionFamily}:
            res = resolve_family(snap, ConventionFamily(target), context=context, config=config, cache=cache)
        else:
            res = resolve(snap, reference=target, context=context, config=config, cache=cache)
        results[role] = res

    if check_cross_family_compatibility:
        issues = check_compatibility(results)
        if issues:
            raise ConventionCompatibilityError(issues)

    return results


def resolve_profile(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    profile_or_families: CoreMarketConventionProfile | Iterable[ConventionFamily | str] | Mapping[str, ConventionFamily | ConventionReference | str],
    context: ResolutionContext | ConventionContext | None = None,
    *,
    profile_id: str | None = None,
    config: ResolutionConfig | None = None,
    cache: ResolutionCache | None = None,
) -> ProfileResolution:
    """Atomically resolve a complete market convention profile and verify cross-family compatibility."""
    snap = _snapshot(registry)
    if isinstance(profile_or_families, CoreMarketConventionProfile):
        pid = profile_id or profile_or_families.market_id
        resolved = resolve_many(
            snap,
            profile_or_families.conventions,
            context=context,
            config=config,
            check_cross_family_compatibility=True,
            cache=cache,
        )
    else:
        pid = profile_id or "resolved_profile"
        resolved = resolve_many(
            snap,
            profile_or_families,
            context=context,
            config=config,
            check_cross_family_compatibility=True,
            cache=cache,
        )

    warnings = tuple(w for res in resolved.values() for w in res.warnings)
    fp = compute_fingerprint(
        {
            "profile_id": pid,
            "conventions": {role: res.fingerprint for role, res in sorted(resolved.items())},
        }
    )
    return ProfileResolution(
        profile_id=pid,
        conventions=MappingProxyType(resolved),
        compatibility_issues=(),
        warnings=warnings,
        fingerprint=fp,
    )


# ---------------------------------------------------------------------------
# Family-specific convenience resolvers (Section 2.3)
# ---------------------------------------------------------------------------


def resolve_day_count(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    context: ResolutionContext | ConventionContext | None = None,
    *,
    config: ResolutionConfig | None = None,
    cache: ResolutionCache | None = None,
) -> ConventionResolution:
    return resolve_family(registry, ConventionFamily.DAY_COUNT, context, config=config, cache=cache)


def resolve_settlement(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    context: ResolutionContext | ConventionContext | None = None,
    *,
    config: ResolutionConfig | None = None,
    cache: ResolutionCache | None = None,
) -> ConventionResolution:
    return resolve_family(registry, ConventionFamily.SETTLEMENT, context, config=config, cache=cache)


def resolve_quotation(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    context: ResolutionContext | ConventionContext | None = None,
    *,
    config: ResolutionConfig | None = None,
    cache: ResolutionCache | None = None,
) -> ConventionResolution:
    return resolve_family(registry, ConventionFamily.QUOTATION, context, config=config, cache=cache)


def resolve_pricing(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    context: ResolutionContext | ConventionContext | None = None,
    *,
    config: ResolutionConfig | None = None,
    cache: ResolutionCache | None = None,
) -> ConventionResolution:
    return resolve_family(registry, ConventionFamily.PRICING, context, config=config, cache=cache)


def resolve_delivery(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    context: ResolutionContext | ConventionContext | None = None,
    *,
    config: ResolutionConfig | None = None,
    cache: ResolutionCache | None = None,
) -> ConventionResolution:
    return resolve_family(registry, ConventionFamily.DELIVERY, context, config=config, cache=cache)


def resolve_quantity(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    context: ResolutionContext | ConventionContext | None = None,
    *,
    config: ResolutionConfig | None = None,
    cache: ResolutionCache | None = None,
) -> ConventionResolution:
    return resolve_family(registry, ConventionFamily.QUANTITY, context, config=config, cache=cache)


def resolve_quality(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    context: ResolutionContext | ConventionContext | None = None,
    *,
    config: ResolutionConfig | None = None,
    cache: ResolutionCache | None = None,
) -> ConventionResolution:
    return resolve_family(registry, ConventionFamily.QUALITY, context, config=config, cache=cache)


def resolve_payment(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    context: ResolutionContext | ConventionContext | None = None,
    *,
    config: ResolutionConfig | None = None,
    cache: ResolutionCache | None = None,
) -> ConventionResolution:
    return resolve_family(registry, ConventionFamily.PAYMENT, context, config=config, cache=cache)


def resolve_contract(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    context: ResolutionContext | ConventionContext | None = None,
    *,
    config: ResolutionConfig | None = None,
    cache: ResolutionCache | None = None,
) -> ConventionResolution:
    return resolve_family(registry, ConventionFamily.CONTRACT, context, config=config, cache=cache)


def resolve_collateral(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    context: ResolutionContext | ConventionContext | None = None,
    *,
    config: ResolutionConfig | None = None,
    cache: ResolutionCache | None = None,
) -> ConventionResolution:
    return resolve_family(registry, ConventionFamily.COLLATERAL, context, config=config, cache=cache)


def resolve_trade(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    context: ResolutionContext | ConventionContext | None = None,
    *,
    config: ResolutionConfig | None = None,
    cache: ResolutionCache | None = None,
) -> ConventionResolution:
    return resolve_family(registry, ConventionFamily.TRADE, context, config=config, cache=cache)


def resolve_benchmark(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    context: ResolutionContext | ConventionContext | None = None,
    *,
    config: ResolutionConfig | None = None,
    cache: ResolutionCache | None = None,
) -> ConventionResolution:
    return resolve_family(registry, ConventionFamily.BENCHMARK, context, config=config, cache=cache)
