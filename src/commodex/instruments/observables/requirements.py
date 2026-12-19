"""Observable requirements model and resolution interface for commodity instruments (Section 42).

Primary interface consumed by futures, forwards, swaps, options, and physical
instrument classes to declare required observations *without* needing actual
observation values upfront (e.g. exposing all 22 fixing dates of a January
average-price swap before any market data has been supplied).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ...core.calendar.types import UTCTimestamp
from ..specifications.identifiers import _text
from .enums import (
    MissingObservationPolicy,
    ObservationAvailability,
    ObservationStatus,
    RevisionPolicy,
)
from .history.temporal import (
    KnowledgeTimeSource,
    MissingTimestampPolicy,
    get_observation_as_of,
)
from .types import (
    ObservableId,
    ObservableReference,
    Observation,
    ObservationKey,
    ObservationSchedule,
)

__all__ = (
    # Model & categories (Sections 42.1 & 42.2)
    "RequirementCategory",
    "RequirementResolutionStatus",
    "ObservationRequirement",
    "RequirementKeyOutcome",
    "RequirementResolutionResult",
    "RequirementsResolutionBatch",
    "RequirementCoverageReport",
    "RequirementDependencyEdge",
    "RequirementValidationIssue",
    "RequirementValidationReport",
    # Required functions (Section 42.3)
    "create_requirement",
    "resolve_requirement",
    "resolve_requirements",
    "validate_requirement",
    "get_required_observables",
    "get_required_observation_keys",
    "get_unresolved_requirements",
    "get_requirement_coverage",
    "get_required_dependencies",
    "merge_compatible_requirements",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


class RequirementCategory(StrEnum):
    """All nine contractual requirement categories (Section 42.2)."""

    SINGLE_OBSERVATION = "single_observation"
    SCHEDULED_OBSERVATIONS = "scheduled_observations"
    INTERVAL_OBSERVATIONS = "interval_observations"
    PATH_OBSERVATIONS = "path_observations"
    EVENT_OBSERVATION = "event_observation"
    CONDITIONAL_OBSERVATION = "conditional_observation"
    ALTERNATIVE_OBSERVATION = "alternative_observation"
    DERIVED_OBSERVATION = "derived_observation"
    COMPOSITE_OBSERVATION = "composite_observation"


class RequirementResolutionStatus(StrEnum):
    """Resolution outcome for an :class:`ObservationRequirement`."""

    RESOLVED = "resolved"
    PARTIALLY_RESOLVED = "partially_resolved"
    UNRESOLVED = "unresolved"
    RESOLVED_VIA_ALTERNATIVE = "resolved_via_alternative"
    NOT_APPLICABLE = "not_applicable"


def _opt_text(value: str | None, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _normalize_currency(code: str | None, name: str = "required_currency") -> str | None:
    if code is None:
        return None
    txt = _text(code, name).upper()
    if len(txt) != 3 or not txt.isalpha():
        raise ValueError(f"{name} must be a 3-letter ISO currency code (got {code!r})")
    return txt


def _req_utc(value: datetime | UTCTimestamp, name: str) -> datetime:
    if isinstance(value, UTCTimestamp):
        return value.value
    if isinstance(value, datetime):
        return UTCTimestamp(value).value
    raise TypeError(f"{name} must be a timezone-aware datetime or UTCTimestamp")


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


def _coerce_obs_ref(ref: ObservableReference | str) -> ObservableReference:
    if isinstance(ref, ObservableReference):
        return ref
    if isinstance(ref, str):
        return ObservableReference(observable_id=_text(ref, "observable_reference"))
    raise TypeError("observable_reference must be an ObservableReference or non-empty string")


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationRequirement:
    """Declarative contractual observation requirement (Section 42.1 & 42.2).

    Capable of declaring required observable identities, schedules/keys, units,
    currencies, statuses, revision policies, and missing-data policies before
    any actual observation values have been supplied.
    """

    requirement_id: str
    observable_reference: ObservableReference
    observation_key: ObservationKey | None = None
    observation_schedule_reference: str | None = None
    required_unit: str | None = None
    required_currency: str | None = None
    required_status: ObservationStatus | None = None
    revision_policy: RevisionPolicy = RevisionPolicy.LATEST_AVAILABLE
    missing_data_policy: MissingObservationPolicy = MissingObservationPolicy.ERROR
    required: bool = True
    category: RequirementCategory = RequirementCategory.SINGLE_OBSERVATION
    observation_keys: tuple[ObservationKey, ...] = ()
    condition_reference: str | None = None
    alternative_references: tuple[ObservableReference, ...] = ()
    dependency_references: tuple[ObservableReference, ...] = ()
    sub_requirements: tuple[ObservationRequirement, ...] = ()
    instrument_reference: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "requirement_id", _text(self.requirement_id, "requirement_id"))
        if not isinstance(self.observable_reference, ObservableReference):
            raise TypeError("observable_reference must be an ObservableReference")
        if self.observation_key is not None and not isinstance(self.observation_key, ObservationKey):
            raise TypeError("observation_key must be an ObservationKey or None")
        object.__setattr__(
            self,
            "observation_schedule_reference",
            _opt_text(self.observation_schedule_reference, "observation_schedule_reference"),
        )
        object.__setattr__(self, "required_unit", _opt_text(self.required_unit, "required_unit"))
        object.__setattr__(self, "required_currency", _normalize_currency(self.required_currency, "required_currency"))
        if self.required_status is not None:
            st = (
                self.required_status
                if isinstance(self.required_status, ObservationStatus)
                else ObservationStatus(str(self.required_status))
            )
            object.__setattr__(self, "required_status", st)
        rpol = (
            self.revision_policy
            if isinstance(self.revision_policy, RevisionPolicy)
            else RevisionPolicy(str(self.revision_policy))
        )
        mpol = (
            self.missing_data_policy
            if isinstance(self.missing_data_policy, MissingObservationPolicy)
            else MissingObservationPolicy(str(self.missing_data_policy))
        )
        cat = (
            self.category
            if isinstance(self.category, RequirementCategory)
            else RequirementCategory(str(self.category))
        )
        object.__setattr__(self, "revision_policy", rpol)
        object.__setattr__(self, "missing_data_policy", mpol)
        object.__setattr__(self, "category", cat)
        if not isinstance(self.required, bool):
            raise TypeError("required must be a bool")

        keys = tuple(self.observation_keys)
        for k in keys:
            if not isinstance(k, ObservationKey):
                raise TypeError("All observation_keys must be ObservationKey instances")
        object.__setattr__(self, "observation_keys", keys)

        object.__setattr__(self, "condition_reference", _opt_text(self.condition_reference, "condition_reference"))
        alts = tuple(self.alternative_references)
        for a in alts:
            if not isinstance(a, ObservableReference):
                raise TypeError("All alternative_references must be ObservableReference instances")
        object.__setattr__(self, "alternative_references", alts)

        deps = tuple(self.dependency_references)
        for d in deps:
            if not isinstance(d, ObservableReference):
                raise TypeError("All dependency_references must be ObservableReference instances")
        object.__setattr__(self, "dependency_references", deps)

        subs = tuple(self.sub_requirements)
        for s in subs:
            if not isinstance(s, ObservationRequirement):
                raise TypeError("All sub_requirements must be ObservationRequirement instances")
        object.__setattr__(self, "sub_requirements", subs)

        object.__setattr__(self, "instrument_reference", _opt_text(self.instrument_reference, "instrument_reference"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def observable_id(self) -> ObservableId:
        return self.observable_reference.observable_id

    @property
    def effective_keys(self) -> tuple[ObservationKey, ...]:
        """All explicit observation keys declared on this requirement (deduplicated, order-preserving)."""
        seen: set[ObservationKey] = set()
        out: list[ObservationKey] = []
        if self.observation_key is not None:
            seen.add(self.observation_key)
            out.append(self.observation_key)
        for k in self.observation_keys:
            if k not in seen:
                seen.add(k)
                out.append(k)
        return tuple(out)


@dataclass(frozen=True, slots=True, kw_only=True)
class RequirementKeyOutcome:
    """Resolution outcome for a single required :class:`ObservationKey`."""

    observation_key: ObservationKey
    resolved_observation: Observation | None
    used_alternative_observable: ObservableId | None = None
    is_resolved: bool
    reason: str


@dataclass(frozen=True, slots=True, kw_only=True)
class RequirementResolutionResult:
    """Immutable outcome of resolving one :class:`ObservationRequirement`."""

    requirement: ObservationRequirement
    status: RequirementResolutionStatus
    key_outcomes: tuple[RequirementKeyOutcome, ...] = ()
    resolved_observations: tuple[Observation, ...] = ()
    missing_keys: tuple[ObservationKey, ...] = ()
    sub_results: tuple[RequirementResolutionResult, ...] = ()
    as_of: datetime | None = None
    reason: str = ""

    @property
    def is_resolved(self) -> bool:
        return self.status in (
            RequirementResolutionStatus.RESOLVED,
            RequirementResolutionStatus.RESOLVED_VIA_ALTERNATIVE,
            RequirementResolutionStatus.NOT_APPLICABLE,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class RequirementsResolutionBatch:
    """Batch resolution output across multiple :class:`ObservationRequirement` objects."""

    as_of: datetime | None
    results: tuple[RequirementResolutionResult, ...]
    resolved_results: tuple[RequirementResolutionResult, ...]
    unresolved_results: tuple[RequirementResolutionResult, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class RequirementCoverageReport:
    """Aggregate requirement and key coverage metrics."""

    total_requirements: int
    required_count: int
    optional_count: int
    resolved_count: int
    partially_resolved_count: int
    unresolved_count: int
    not_applicable_count: int
    total_required_keys: int
    resolved_keys_count: int
    missing_keys_count: int
    requirement_coverage_ratio: Decimal
    key_coverage_ratio: Decimal
    is_complete: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class RequirementDependencyEdge:
    """Explicit dependency relationship exposed by an observation requirement."""

    requirement_id: str
    source_observable_id: ObservableId
    target_observable_id: ObservableId
    dependency_kind: str  # "primary", "derived_input", "alternative_fallback", "composite_child"


@dataclass(frozen=True, slots=True, kw_only=True)
class RequirementValidationIssue:
    """Single structural validation finding on an :class:`ObservationRequirement`."""

    code: str
    message: str
    severity: str = "error"
    requirement_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class RequirementValidationReport:
    """Structured validation outcome for an :class:`ObservationRequirement`."""

    is_valid: bool
    issues: tuple[RequirementValidationIssue, ...]

    @property
    def errors(self) -> tuple[RequirementValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity == "error")

    @property
    def warnings(self) -> tuple[RequirementValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity == "warning")


# ---------------------------------------------------------------------------
# Section 42.3 — Required Public Functions
# ---------------------------------------------------------------------------


def create_requirement(
    *,
    requirement_id: str,
    observable_reference: ObservableReference | str,
    observation_key: ObservationKey | None = None,
    observation_keys: Sequence[ObservationKey] | ObservationSchedule = (),
    observation_schedule_reference: str | None = None,
    required_unit: str | None = None,
    required_currency: str | None = None,
    required_status: ObservationStatus | str | None = None,
    revision_policy: RevisionPolicy | str = RevisionPolicy.LATEST_AVAILABLE,
    missing_data_policy: MissingObservationPolicy | str = MissingObservationPolicy.ERROR,
    required: bool = True,
    category: RequirementCategory | str | None = None,
    condition_reference: str | None = None,
    alternative_references: Sequence[ObservableReference | str] = (),
    dependency_references: Sequence[ObservableReference | str] = (),
    sub_requirements: Sequence[ObservationRequirement] = (),
    instrument_reference: str | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> ObservationRequirement:
    """Factory constructing a validated :class:`ObservationRequirement` (Section 42.3)."""
    obs_ref = _coerce_obs_ref(observable_reference)
    sched_ref = observation_schedule_reference
    if isinstance(observation_keys, ObservationSchedule):
        keys_tuple = observation_keys.keys
        if sched_ref is None and observation_keys.schedule_id is not None:
            sched_ref = observation_keys.schedule_id
    else:
        keys_tuple = tuple(observation_keys)

    alts = tuple(_coerce_obs_ref(a) for a in alternative_references)
    deps = tuple(_coerce_obs_ref(d) for d in dependency_references)
    subs = tuple(sub_requirements)

    if category is None:
        if subs:
            inferred_cat = RequirementCategory.COMPOSITE_OBSERVATION
        elif deps:
            inferred_cat = RequirementCategory.DERIVED_OBSERVATION
        elif alts:
            inferred_cat = RequirementCategory.ALTERNATIVE_OBSERVATION
        elif condition_reference is not None:
            inferred_cat = RequirementCategory.CONDITIONAL_OBSERVATION
        elif len(keys_tuple) > 1 or (observation_key is None and sched_ref is not None):
            if keys_tuple and all(k.window is not None for k in keys_tuple):
                inferred_cat = RequirementCategory.INTERVAL_OBSERVATIONS
            else:
                inferred_cat = RequirementCategory.SCHEDULED_OBSERVATIONS
        elif observation_key is not None and observation_key.window is not None:
            inferred_cat = RequirementCategory.INTERVAL_OBSERVATIONS
        else:
            inferred_cat = RequirementCategory.SINGLE_OBSERVATION
    else:
        inferred_cat = category if isinstance(category, RequirementCategory) else RequirementCategory(str(category))

    return ObservationRequirement(
        requirement_id=requirement_id,
        observable_reference=obs_ref,
        observation_key=observation_key,
        observation_schedule_reference=sched_ref,
        required_unit=required_unit,
        required_currency=required_currency,
        required_status=(
            None
            if required_status is None
            else (
                required_status
                if isinstance(required_status, ObservationStatus)
                else ObservationStatus(str(required_status))
            )
        ),
        revision_policy=revision_policy,  # type: ignore[arg-type]
        missing_data_policy=missing_data_policy,  # type: ignore[arg-type]
        required=required,
        category=inferred_cat,
        observation_keys=keys_tuple,
        condition_reference=condition_reference,
        alternative_references=alts,
        dependency_references=deps,
        sub_requirements=subs,
        instrument_reference=instrument_reference,
        metadata=metadata or {},
    )


def _matches_requirement_constraints(obs: Observation, req: ObservationRequirement) -> bool:
    if obs.availability is not ObservationAvailability.AVAILABLE or obs.value is None:
        return False
    if req.required_unit is not None and obs.value.unit != req.required_unit:
        return False
    if req.required_currency is not None and obs.value.currency != req.required_currency:
        return False
    if req.required_status is not None:
        if req.required_status is ObservationStatus.FINAL:
            if obs.status not in (ObservationStatus.FINAL, ObservationStatus.CORRECTED):
                return False
        elif obs.status is not req.required_status:
            return False
    return True


def _select_observation_for_key(
    observations: Sequence[Observation],
    *,
    observable_id: ObservableId,
    key: ObservationKey,
    req: ObservationRequirement,
    as_of: datetime | None,
    knowledge_source: KnowledgeTimeSource,
) -> Observation | None:
    matching = [
        o
        for o in observations
        if o.observable_id == observable_id
        and o.observation_key == key
        and _matches_requirement_constraints(o, req)
    ]
    if not matching:
        return None

    if as_of is not None:
        return get_observation_as_of(
            matching,
            as_of=as_of,
            observable_id=observable_id,
            key=key,
            revision_policy=req.revision_policy,
            knowledge_source=knowledge_source,
            missing_timestamp_policy=MissingTimestampPolicy.EXCLUDE,
        )

    # Without explicit as_of, select deterministically by revision policy
    if req.revision_policy is RevisionPolicy.FIRST_PUBLISHED:
        return min(
            matching,
            key=lambda o: (
                o.published_at or o.available_at or datetime.min.replace(tzinfo=None),  # type: ignore[operator]
                str(o.observation_id),
            ),
        )
    if req.revision_policy is RevisionPolicy.FINAL_ONLY:
        finals = [o for o in matching if o.status in (ObservationStatus.FINAL, ObservationStatus.CORRECTED)]
        if not finals:
            return None
        return finals[-1]
    return matching[-1]


def resolve_requirement(
    requirement: ObservationRequirement,
    observations: Sequence[Observation],
    *,
    as_of: datetime | UTCTimestamp | None = None,
    condition_satisfied: bool = True,
    knowledge_source: KnowledgeTimeSource = KnowledgeTimeSource.AVAILABLE_AT,
) -> RequirementResolutionResult:
    """Resolve one :class:`ObservationRequirement` against supplied ``observations`` (Section 42.3)."""
    if not isinstance(requirement, ObservationRequirement):
        raise TypeError("requirement must be an ObservationRequirement")
    eval_ts = _req_utc(as_of, "as_of") if as_of is not None else None
    obs_seq = tuple(observations)

    if requirement.category is RequirementCategory.CONDITIONAL_OBSERVATION and not condition_satisfied:
        return RequirementResolutionResult(
            requirement=requirement,
            status=RequirementResolutionStatus.NOT_APPLICABLE,
            as_of=eval_ts,
            reason=f"Condition {requirement.condition_reference!r} is not satisfied",
        )

    if requirement.category is RequirementCategory.COMPOSITE_OBSERVATION and requirement.sub_requirements:
        sub_res = tuple(
            resolve_requirement(
                sub,
                obs_seq,
                as_of=eval_ts,
                condition_satisfied=condition_satisfied,
                knowledge_source=knowledge_source,
            )
            for sub in requirement.sub_requirements
        )
        all_obs = tuple(o for sr in sub_res for o in sr.resolved_observations)
        all_missing = tuple(k for sr in sub_res for k in sr.missing_keys)
        resolved_cnt = sum(1 for sr in sub_res if sr.is_resolved)
        if resolved_cnt == len(sub_res):
            st = RequirementResolutionStatus.RESOLVED
        elif resolved_cnt > 0 or all_obs:
            st = RequirementResolutionStatus.PARTIALLY_RESOLVED
        else:
            st = RequirementResolutionStatus.UNRESOLVED
        return RequirementResolutionResult(
            requirement=requirement,
            status=st,
            resolved_observations=all_obs,
            missing_keys=all_missing,
            sub_results=sub_res,
            as_of=eval_ts,
            reason=f"Resolved {resolved_cnt}/{len(sub_res)} composite sub-requirements",
        )

    keys = requirement.effective_keys
    if not keys:
        # Unkeyed requirement (e.g. event-driven or schedule-reference-only): match any eligible observation for observable
        cands = [
            o
            for o in obs_seq
            if o.observable_id == requirement.observable_id and _matches_requirement_constraints(o, requirement)
        ]
        if eval_ts is not None:
            filtered: list[Observation] = []
            for o in cands:
                selected_obs = get_observation_as_of(
                    (o,),
                    as_of=eval_ts,
                    observable_id=o.observable_id,
                    key=o.observation_key,
                    revision_policy=requirement.revision_policy,
                    knowledge_source=knowledge_source,
                    missing_timestamp_policy=MissingTimestampPolicy.EXCLUDE,
                )
                if selected_obs is not None:
                    filtered.append(selected_obs)
            cands = filtered
        if cands:
            return RequirementResolutionResult(
                requirement=requirement,
                status=RequirementResolutionStatus.RESOLVED,
                resolved_observations=tuple(cands),
                as_of=eval_ts,
                reason=f"Matched {len(cands)} observation(s) for unkeyed requirement",
            )
        return RequirementResolutionResult(
            requirement=requirement,
            status=RequirementResolutionStatus.UNRESOLVED,
            as_of=eval_ts,
            reason="No eligible observations supplied for unkeyed requirement",
        )

    outcomes: list[RequirementKeyOutcome] = []
    resolved_obs: list[Observation] = []
    missing: list[ObservationKey] = []
    used_any_alternative = False

    for key in keys:
        chosen = _select_observation_for_key(
            obs_seq,
            observable_id=requirement.observable_id,
            key=key,
            req=requirement,
            as_of=eval_ts,
            knowledge_source=knowledge_source,
        )
        alt_used: ObservableId | None = None
        if chosen is None and requirement.alternative_references:
            for alt_ref in requirement.alternative_references:
                chosen = _select_observation_for_key(
                    obs_seq,
                    observable_id=alt_ref.observable_id,
                    key=key,
                    req=requirement,
                    as_of=eval_ts,
                    knowledge_source=knowledge_source,
                )
                if chosen is not None:
                    alt_used = alt_ref.observable_id
                    used_any_alternative = True
                    break

        if chosen is not None:
            resolved_obs.append(chosen)
            outcomes.append(
                RequirementKeyOutcome(
                    observation_key=key,
                    resolved_observation=chosen,
                    used_alternative_observable=alt_used,
                    is_resolved=True,
                    reason=(
                        f"Resolved via authorised alternative {alt_used}"
                        if alt_used is not None
                        else "Resolved from primary observable"
                    ),
                )
            )
        else:
            missing.append(key)
            outcomes.append(
                RequirementKeyOutcome(
                    observation_key=key,
                    resolved_observation=None,
                    is_resolved=False,
                    reason="No eligible observation available for required key",
                )
            )

    if not missing:
        st = (
            RequirementResolutionStatus.RESOLVED_VIA_ALTERNATIVE
            if used_any_alternative
            else RequirementResolutionStatus.RESOLVED
        )
        reason = (
            f"All {len(keys)} key(s) resolved (including authorised alternative)"
            if used_any_alternative
            else f"All {len(keys)} key(s) resolved"
        )
    elif resolved_obs:
        st = RequirementResolutionStatus.PARTIALLY_RESOLVED
        reason = f"Resolved {len(resolved_obs)}/{len(keys)} required key(s); {len(missing)} missing"
    else:
        st = RequirementResolutionStatus.UNRESOLVED
        reason = f"0/{len(keys)} required key(s) resolved"

    return RequirementResolutionResult(
        requirement=requirement,
        status=st,
        key_outcomes=tuple(outcomes),
        resolved_observations=tuple(resolved_obs),
        missing_keys=tuple(missing),
        as_of=eval_ts,
        reason=reason,
    )


def resolve_requirements(
    requirements: Sequence[ObservationRequirement],
    observations: Sequence[Observation],
    *,
    as_of: datetime | UTCTimestamp | None = None,
    condition_states: Mapping[str, bool] | None = None,
    knowledge_source: KnowledgeTimeSource = KnowledgeTimeSource.AVAILABLE_AT,
) -> RequirementsResolutionBatch:
    """Resolve a collection of :class:`ObservationRequirement` objects against ``observations`` (Section 42.3)."""
    eval_ts = _req_utc(as_of, "as_of") if as_of is not None else None
    conds = condition_states or {}
    results = tuple(
        resolve_requirement(
            req,
            observations,
            as_of=eval_ts,
            condition_satisfied=conds.get(req.condition_reference, True) if req.condition_reference else True,
            knowledge_source=knowledge_source,
        )
        for req in requirements
    )
    resolved = tuple(r for r in results if r.is_resolved)
    unresolved = tuple(r for r in results if not r.is_resolved)
    return RequirementsResolutionBatch(
        as_of=eval_ts,
        results=results,
        resolved_results=resolved,
        unresolved_results=unresolved,
    )


def validate_requirement(requirement: ObservationRequirement) -> RequirementValidationReport:
    """Validate structural completeness and category invariants of ``requirement`` (Section 42.3)."""
    if not isinstance(requirement, ObservationRequirement):
        raise TypeError("requirement must be an ObservationRequirement")

    issues: list[RequirementValidationIssue] = []
    cat = requirement.category
    rid = requirement.requirement_id

    if cat is RequirementCategory.CONDITIONAL_OBSERVATION and requirement.condition_reference is None:
        issues.append(
            RequirementValidationIssue(
                code="MISSING_CONDITION_REFERENCE",
                message="CONDITIONAL_OBSERVATION requires condition_reference",
                requirement_id=rid,
            )
        )
    if cat is RequirementCategory.ALTERNATIVE_OBSERVATION and not requirement.alternative_references:
        issues.append(
            RequirementValidationIssue(
                code="MISSING_ALTERNATIVE_REFERENCES",
                message="ALTERNATIVE_OBSERVATION requires at least one alternative_reference",
                requirement_id=rid,
            )
        )
    if cat is RequirementCategory.DERIVED_OBSERVATION and not requirement.dependency_references:
        issues.append(
            RequirementValidationIssue(
                code="MISSING_DERIVED_DEPENDENCIES",
                message="DERIVED_OBSERVATION requires at least one dependency_reference",
                requirement_id=rid,
            )
        )
    if cat is RequirementCategory.COMPOSITE_OBSERVATION and not requirement.sub_requirements:
        issues.append(
            RequirementValidationIssue(
                code="EMPTY_COMPOSITE_REQUIREMENT",
                message="COMPOSITE_OBSERVATION requires at least one sub_requirement",
                requirement_id=rid,
            )
        )
    if (
        cat is RequirementCategory.SINGLE_OBSERVATION
        and requirement.observation_key is None
        and requirement.observation_schedule_reference is None
        and not requirement.observation_keys
    ):
        issues.append(
            RequirementValidationIssue(
                code="MISSING_OBSERVATION_KEY",
                message="SINGLE_OBSERVATION should specify observation_key or observation_schedule_reference",
                severity="warning",
                requirement_id=rid,
            )
        )
    if cat is RequirementCategory.INTERVAL_OBSERVATIONS:
        keys = requirement.effective_keys
        if keys and any(k.window is None for k in keys):
            issues.append(
                RequirementValidationIssue(
                    code="NON_INTERVAL_KEY",
                    message="INTERVAL_OBSERVATIONS requires window-based ObservationKeys",
                    requirement_id=rid,
                )
            )
    if requirement.required_status is ObservationStatus.WITHDRAWN:
        issues.append(
            RequirementValidationIssue(
                code="INVALID_REQUIRED_STATUS_WITHDRAWN",
                message="A contractual requirement cannot require ObservationStatus.WITHDRAWN",
                requirement_id=rid,
            )
        )

    # Check duplicate sub-requirement IDs & recursively validate children
    if requirement.sub_requirements:
        seen_sub: set[str] = {rid}
        for sub in requirement.sub_requirements:
            if sub.requirement_id in seen_sub:
                issues.append(
                    RequirementValidationIssue(
                        code="DUPLICATE_SUB_REQUIREMENT_ID",
                        message=f"Duplicate sub_requirement id {sub.requirement_id!r}",
                        requirement_id=sub.requirement_id,
                    )
                )
            seen_sub.add(sub.requirement_id)
            issues.extend(validate_requirement(sub).issues)

    return RequirementValidationReport(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def get_required_observables(
    requirements: Iterable[ObservationRequirement],
    *,
    include_alternatives: bool = False,
    include_dependencies: bool = True,
) -> tuple[ObservableReference, ...]:
    """Return deduplicated required :class:`ObservableReference`s without needing observation values (Section 42.3)."""
    seen: dict[ObservableId, ObservableReference] = {}

    def _visit(req: ObservationRequirement) -> None:
        if req.observable_id not in seen:
            seen[req.observable_id] = req.observable_reference
        if include_dependencies:
            for dep in req.dependency_references:
                if dep.observable_id not in seen:
                    seen[dep.observable_id] = dep
        if include_alternatives:
            for alt in req.alternative_references:
                if alt.observable_id not in seen:
                    seen[alt.observable_id] = alt
        for sub in req.sub_requirements:
            _visit(sub)

    for r in requirements:
        if not isinstance(r, ObservationRequirement):
            raise TypeError("All items must be ObservationRequirement instances")
        _visit(r)

    return tuple(seen[k] for k in sorted(seen.keys()))


def get_required_observation_keys(
    requirements: Iterable[ObservationRequirement],
    *,
    observable_id: ObservableId | str | None = None,
) -> tuple[ObservationKey, ...]:
    """Return all required :class:`ObservationKey`s before any observation values are supplied (Section 42.3)."""
    target_id = ObservableId(observable_id) if observable_id is not None else None
    seen: set[ObservationKey] = set()
    ordered: list[ObservationKey] = []

    def _visit(req: ObservationRequirement) -> None:
        if target_id is None or req.observable_id == target_id:
            for k in req.effective_keys:
                if k not in seen:
                    seen.add(k)
                    ordered.append(k)
        for sub in req.sub_requirements:
            _visit(sub)

    for r in requirements:
        if not isinstance(r, ObservationRequirement):
            raise TypeError("All items must be ObservationRequirement instances")
        _visit(r)

    return tuple(ordered)


def get_unresolved_requirements(
    source: RequirementsResolutionBatch | Sequence[RequirementResolutionResult] | Sequence[ObservationRequirement],
    observations: Sequence[Observation] | None = None,
    *,
    as_of: datetime | UTCTimestamp | None = None,
    required_only: bool = True,
) -> tuple[ObservationRequirement, ...]:
    """Return all unresolved :class:`ObservationRequirement`s from a resolution batch or requirement set (Section 42.3)."""
    if isinstance(source, RequirementsResolutionBatch):
        results = source.results
    else:
        seq = tuple(source)
        if not seq:
            return ()
        if isinstance(seq[0], RequirementResolutionResult):
            results = seq  # type: ignore[assignment]
        else:
            batch = resolve_requirements(seq, observations or (), as_of=as_of)  # type: ignore[arg-type]
            results = batch.results

    return tuple(
        r.requirement
        for r in results
        if not r.is_resolved and (not required_only or r.requirement.required)
    )


def get_requirement_coverage(
    source: RequirementsResolutionBatch | Sequence[RequirementResolutionResult] | Sequence[ObservationRequirement],
    observations: Sequence[Observation] | None = None,
    *,
    as_of: datetime | UTCTimestamp | None = None,
) -> RequirementCoverageReport:
    """Compute requirement-level and key-level coverage metrics (Section 42.3)."""
    if isinstance(source, RequirementsResolutionBatch):
        results = source.results
    else:
        seq = tuple(source)
        if seq and isinstance(seq[0], RequirementResolutionResult):
            results = seq  # type: ignore[assignment]
        else:
            batch = resolve_requirements(seq, observations or (), as_of=as_of)  # type: ignore[arg-type]
            results = batch.results

    total = len(results)
    req_cnt = sum(1 for r in results if r.requirement.required)
    opt_cnt = total - req_cnt
    res_cnt = sum(
        1
        for r in results
        if r.status in (RequirementResolutionStatus.RESOLVED, RequirementResolutionStatus.RESOLVED_VIA_ALTERNATIVE)
    )
    part_cnt = sum(1 for r in results if r.status is RequirementResolutionStatus.PARTIALLY_RESOLVED)
    unres_cnt = sum(1 for r in results if r.status is RequirementResolutionStatus.UNRESOLVED)
    na_cnt = sum(1 for r in results if r.status is RequirementResolutionStatus.NOT_APPLICABLE)

    applicable = total - na_cnt
    total_keys = sum(len(r.key_outcomes) for r in results if r.status is not RequirementResolutionStatus.NOT_APPLICABLE)
    res_keys = sum(
        sum(1 for ko in r.key_outcomes if ko.is_resolved)
        for r in results
        if r.status is not RequirementResolutionStatus.NOT_APPLICABLE
    )
    miss_keys = total_keys - res_keys

    req_ratio = (Decimal(res_cnt) / Decimal(applicable)) if applicable > 0 else (_ONE if total > 0 else _ZERO)
    key_ratio = (Decimal(res_keys) / Decimal(total_keys)) if total_keys > 0 else req_ratio
    complete = total > 0 and all(r.is_resolved or not r.requirement.required for r in results)

    return RequirementCoverageReport(
        total_requirements=total,
        required_count=req_cnt,
        optional_count=opt_cnt,
        resolved_count=res_cnt,
        partially_resolved_count=part_cnt,
        unresolved_count=unres_cnt,
        not_applicable_count=na_cnt,
        total_required_keys=total_keys,
        resolved_keys_count=res_keys,
        missing_keys_count=miss_keys,
        requirement_coverage_ratio=req_ratio,
        key_coverage_ratio=key_ratio,
        is_complete=complete,
    )


def get_required_dependencies(
    requirements: Iterable[ObservationRequirement],
) -> tuple[RequirementDependencyEdge, ...]:
    """Return explicit observable dependency edges across ``requirements`` (Section 42.3)."""
    edges: list[RequirementDependencyEdge] = []

    def _visit(req: ObservationRequirement) -> None:
        edges.append(
            RequirementDependencyEdge(
                requirement_id=req.requirement_id,
                source_observable_id=req.observable_id,
                target_observable_id=req.observable_id,
                dependency_kind="primary",
            )
        )
        for dep in req.dependency_references:
            edges.append(
                RequirementDependencyEdge(
                    requirement_id=req.requirement_id,
                    source_observable_id=req.observable_id,
                    target_observable_id=dep.observable_id,
                    dependency_kind="derived_input",
                )
            )
        for alt in req.alternative_references:
            edges.append(
                RequirementDependencyEdge(
                    requirement_id=req.requirement_id,
                    source_observable_id=req.observable_id,
                    target_observable_id=alt.observable_id,
                    dependency_kind="alternative_fallback",
                )
            )
        for sub in req.sub_requirements:
            edges.append(
                RequirementDependencyEdge(
                    requirement_id=req.requirement_id,
                    source_observable_id=req.observable_id,
                    target_observable_id=sub.observable_id,
                    dependency_kind="composite_child",
                )
            )
            _visit(sub)

    for r in requirements:
        if not isinstance(r, ObservationRequirement):
            raise TypeError("All items must be ObservationRequirement instances")
        _visit(r)

    return tuple(edges)


def merge_compatible_requirements(
    requirements: Sequence[ObservationRequirement],
    *,
    merged_id_prefix: str = "MERGED",
) -> tuple[ObservationRequirement, ...]:
    """Merge compatible requirements by unioning keys while preserving incompatible policies separately (Section 42.3).

    Two requirements are compatible ONLY when they share identical
    ``(observable_id, required_unit, required_currency, required_status,
    revision_policy, missing_data_policy, required, condition_reference,
    alternative_references, dependency_references)`` and have no composite children.
    """
    groups: dict[tuple[Any, ...], list[ObservationRequirement]] = {}
    passthrough: list[ObservationRequirement] = []

    for r in requirements:
        if not isinstance(r, ObservationRequirement):
            raise TypeError("All items must be ObservationRequirement instances")
        if r.sub_requirements or not r.effective_keys:
            passthrough.append(r)
            continue
        compat_key = (
            r.observable_id,
            r.required_unit,
            r.required_currency,
            r.required_status,
            r.revision_policy,
            r.missing_data_policy,
            r.required,
            r.condition_reference,
            tuple(a.observable_id for a in r.alternative_references),
            tuple(d.observable_id for d in r.dependency_references),
        )
        groups.setdefault(compat_key, []).append(r)

    merged: list[ObservationRequirement] = []
    idx = 0
    for grp in groups.values():
        if len(grp) == 1:
            merged.append(grp[0])
            continue
        idx += 1
        first = grp[0]
        seen_keys: set[ObservationKey] = set()
        union_keys: list[ObservationKey] = []
        source_ids: list[str] = []
        for req in grp:
            source_ids.append(req.requirement_id)
            for k in req.effective_keys:
                if k not in seen_keys:
                    seen_keys.add(k)
                    union_keys.append(k)
        merged.append(
            ObservationRequirement(
                requirement_id=f"{merged_id_prefix}-{idx}",
                observable_reference=first.observable_reference,
                observation_key=union_keys[0] if len(union_keys) == 1 else None,
                observation_keys=tuple(union_keys) if len(union_keys) > 1 else (),
                observation_schedule_reference=first.observation_schedule_reference,
                required_unit=first.required_unit,
                required_currency=first.required_currency,
                required_status=first.required_status,
                revision_policy=first.revision_policy,
                missing_data_policy=first.missing_data_policy,
                required=first.required,
                category=(
                    RequirementCategory.SCHEDULED_OBSERVATIONS
                    if len(union_keys) > 1
                    else first.category
                ),
                condition_reference=first.condition_reference,
                alternative_references=first.alternative_references,
                dependency_references=first.dependency_references,
                metadata={"merged_from_requirement_ids": tuple(source_ids)},
            )
        )

    return tuple(merged + passthrough)
