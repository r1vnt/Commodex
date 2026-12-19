"""Offline, single-key observation resolution and ordered schedule resolution.

Supply observations, a snapshot, or a caller-owned registry of providers. Supplying
an iterable (even an empty one) disables provider calls. A requirement can name
allowed_provider_ids and ordered fallback_provider_ids in its metadata. Alternative
observables are tried only under the contractual substitution policy.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, fields, is_dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum

from pint.errors import PintError

from ...core.calendar.lifecycle.types import content_hash
from ...core.units.exceptions import CommodityUnitError
from ...core.units.types import PhysicalQuantity
from .enums import (
    MissingObservationPolicy, ObservableType, ObservationAvailability, ObservationOrigin,
    ObservationPerspective, ObservationQualityStatus, ObservationStatus, ObservationValueType,
    RevisionPolicy,
)
from .exceptions import (
    AmbiguousObservationError, IneligibleObservationError, MissingObservationError,
    ObservationResolutionError,
)
from .history.temporal import (
    get_first_published_observation, get_latest_available_observation, validate_temporal_eligibility,
)
from .identifiers import normalise_observable_id
from .missing_data.forward_fill import apply_forward_fill
from .missing_data.interpolation import apply_interpolation
from .missing_data.types import DataSlot
from .protocols import ProviderCapability
from .registry import ObservableRegistry
from .requirements import ObservationRequirement, validate_requirement
from .snapshots.fingerprints import verify_snapshot_fingerprints
from .snapshots.snapshot import ObservationSnapshot as SealedSnapshot
from .normalisation import _normalise
from .types import (
    BaseObservationRequirement, ObservableDefinition, ObservableReference, Observation, ObservationContext, ObservationKey,
    ObservationRequirement as DatedRequirement, ObservationResult, ObservationRevision,
    ObservationSnapshot, ObservationValue,
)

__all__ = (
    "ResolutionPolicy", "ObservationResolution", "ObservationResolutionError",
    "RejectedCandidate", "ObservationResolver", "resolve_observation", "resolve_observations",
)


class ResolutionPolicy(StrEnum):
    STRICT = "strict"
    EXPLICIT_PROVIDER = "explicit_provider"
    PROVIDER_PRIORITY = "provider_priority"
    FIRST_PUBLISHED = "first_published"
    LATEST_AVAILABLE = "latest_available"
    FINAL_ONLY = "final_only"
    PINNED = "pinned"
    SNAPSHOT = "snapshot"
    RESEARCH = "research"
    SCENARIO = "scenario"


@dataclass(frozen=True, slots=True)
class RejectedCandidate:
    observation_id: str
    provider_reference: str | None
    reason: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationResolution:
    requirement_id: str
    observable_reference: ObservableReference
    observation_key: ObservationKey
    observation: Observation | None
    provider_reference: str | None
    selected_revision: str | None
    knowledge_time: datetime | None
    applied_transformations: tuple[str, ...]
    applied_fallbacks: tuple[str, ...]
    rejected_candidates: tuple[RejectedCandidate, ...]
    diagnostics: tuple[str, ...]
    fingerprint: str
    snapshot_id: str | None = None

    @property
    def is_resolved(self) -> bool:
        return self.observation is not None

    @property
    def value(self) -> ObservationValue | None:
        return self.observation.value if self.observation is not None else None


def _wire(value):
    """Project typed IDs and Units magnitudes into Core's canonical hash format."""
    if isinstance(value, PhysicalQuantity):
        return (str(value.magnitude), str(value.units), value.commodity_id, value.location)
    if isinstance(value, str):
        return str(value)
    if is_dataclass(value):
        return {f.name: _wire(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, Mapping):
        return {str(k): _wire(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return tuple(_wire(v) for v in value)
    return value


def _contract(requirement):
    if isinstance(requirement, ObservationRequirement):
        return requirement
    if not isinstance(requirement, DatedRequirement):
        raise TypeError("Expected a contractual or dated Base observation requirement")
    base = requirement.requirement
    ref = (ObservableReference.from_dict(base.observation_reference.to_dict())
           if base.observation_reference else ObservableReference(
               observable_id=base.reference_id, observation_type=base.observation_type))
    return ObservationRequirement(
        requirement_id=base.requirement_id, observable_reference=ref,
        observation_key=requirement.observation_key, required=base.required,
        required_unit=base.required_unit, required_currency=base.required_currency,
        missing_data_policy=base.missing_data_policy or MissingObservationPolicy.ERROR,
    )


def _source(record, *, source_id=True):
    provenance = record.provenance or (record.metadata.provenance if record.metadata else None)
    return (provenance.provider_id if provenance else None) or record.observable_reference.provider_id or (
        provenance.source_id if provenance and source_id else None)


def _known(record):
    return max((t for t in (record.available_at, record.published_at, record.received_at,
                            record.recorded_at, record.revised_at, record.calculated_at)
                if t is not None), default=None)


def _snapshot_records(snapshot, key, series_key):
    if isinstance(snapshot, ObservationSnapshot):
        return snapshot.observations
    if not verify_snapshot_fingerprints(snapshot):
        raise ValueError("Snapshot fingerprint mismatch")
    if series_key is None:
        if key.window or key.dimensions:
            raise ValueError("A sealed snapshot needs an explicit series_key for intervals or dimensions")
        series_key = key.start.isoformat()
    records = []
    for entry in snapshot.observations:
        if entry.series_key != series_key:
            continue
        definition = snapshot.get_definition(entry.observable_id)
        ref = ObservableReference(
            observable_id=entry.observable_id, version=definition.version if definition else None,
            provider_id=entry.provider_id, unit=entry.unit, currency=entry.currency,
        )
        value = None if entry.value is None else ObservationValue(
            value_type="decimal", value=entry.value, unit=entry.unit, currency=entry.currency)
        records.append(Observation(
            observation_id=entry.observation_id, observable_reference=ref, observation_key=key,
            value=value, status=entry.status, available_at=entry.knowledge_time,
            revision_id=str(entry.revision_number), perspective=snapshot.availability_policy.perspective,
            methodology_reference=definition.methodology_version if definition else None,
            availability="missing" if value is None else "available",
        ))
    return tuple(records)


_DOMAIN = {
    "settlement_price": "price", "fx_rate": "fx", "interest_rate": "rate",
    "periodic_fixing": "benchmark", "benchmark_fixing": "benchmark",
}


def _socket(entry, family, context):
    caps = entry.capabilities
    if ProviderCapability.REVISION in caps:
        return "get_revisions"
    if context.as_of is not None and ProviderCapability.POINT_IN_TIME in caps:
        return "get_observation_as_of"
    domain = _DOMAIN.get(family, family)
    if domain in caps and domain in {"price", "benchmark", "fx", "rate", "volatility",
                                     "quantity", "flow", "quality", "weather", "inventory", "event"}:
        return f"get_{domain}_observation"
    if ProviderCapability.OBSERVATION in caps:
        return "get_observation"
    return None


def _fetch(entry, method, requirement, context):
    fn = getattr(entry.provider, method)
    if method == "get_revisions":
        return tuple(fn(requirement.observable_reference, key=requirement.observation_key, context=context))
    if method == "get_observation_as_of":
        result = fn(requirement, knowledge_time=context.as_of)
    else:
        result = fn(requirement, context=context)
    if isinstance(result, ObservationResult):
        result = result.observation
    return () if result is None else (result,)


def _ineligible(record, req, ctx, policy, revision, pin):
    if ctx.as_of is not None:
        timing = validate_temporal_eligibility(record, as_of=ctx.as_of)
        if not timing.is_eligible:
            return timing.reason
        if _known(record) > ctx.as_of:
            return "Revision not yet known"
    scenario = (record.perspective is ObservationPerspective.SCENARIO
                or record.origin in (ObservationOrigin.SIMULATED, ObservationOrigin.SYNTHETIC))
    if scenario != (policy is ResolutionPolicy.SCENARIO):
        return "Scenario perspective mismatch"
    if not scenario and (record.perspective is ObservationPerspective.PROJECTED
                         or record.origin is ObservationOrigin.FORECAST):
        if ctx.perspective is not ObservationPerspective.PROJECTED:
            return "Projected observation excluded"
    if record.status is ObservationStatus.WITHDRAWN:
        return "Withdrawn observation"
    if record.availability is not ObservationAvailability.AVAILABLE or record.value is None:
        return "Observation unavailable"
    if record.quality and record.quality.status in (ObservationQualityStatus.INVALID, ObservationQualityStatus.SUSPECT):
        return "Observation failed quality checks"
    if record.status is ObservationStatus.CORRECTED and not ctx.include_corrected:
        return "Corrections disabled"
    if record.status in (ObservationStatus.PRELIMINARY, ObservationStatus.PROVISIONAL):
        if not (ctx.include_preliminary or revision is RevisionPolicy.FIRST_PUBLISHED
                or req.required_status == record.status):
            return "Preliminary publication excluded"
    final = record.status in (ObservationStatus.FINAL, ObservationStatus.CORRECTED)
    if (req.required_status is ObservationStatus.FINAL or revision is RevisionPolicy.FINAL_ONLY
            or req.revision_policy is RevisionPolicy.FINAL_ONLY):
        if not final:
            return "Final publication required"
    if req.required_status not in (None, ObservationStatus.FINAL, record.status):
        return "Publication status mismatch"
    if revision is RevisionPolicy.FIRST_PUBLISHED and record.published_at is None:
        return "No publication timestamp"
    if revision is RevisionPolicy.PINNED_REVISION and pin not in (record.revision_id, record.observation_id):
        return "Revision pin mismatch"
    return None


@dataclass(frozen=True, slots=True)
class _Candidate:
    record: Observation
    provider: str | None
    transformations: tuple[str, ...]


def _choose(pool, revision):
    if len(pool) == 1:
        return pool[0]
    if len({c.provider for c in pool}) != 1 or revision is RevisionPolicy.PINNED_REVISION:
        raise ValueError("Ambiguous observation sources or pinned revisions")
    first = revision is RevisionPolicy.FIRST_PUBLISHED
    records = [c.record for c in pool]
    if len({r.observation_id for r in records}) != len(records):
        raise ValueError("Conflicting observation IDs")
    if first:
        selected = get_first_published_observation(records)
    else:
        superseded = {r.supersedes_id for r in records}
        records = [r for r in records if r.observation_id not in superseded]
        if not records or (len(records) > 1 and any(_known(r) is None for r in records)):
            raise ValueError("Ambiguous revision chronology")
        selected = get_latest_available_observation(records)
    stamp = (lambda r: r.published_at) if first else _known
    if sum(stamp(r) == stamp(selected) for r in records) > 1:
        raise ValueError("Ambiguous revisions at identical precedence")
    return next(c for c in pool if c.record is selected)


def _research(pool, key, strategy, allow_lookahead):
    """Use only eligible neighbouring values already supplied for this series."""
    by_key = {}
    for item in pool:
        by_key.setdefault(item.record.observation_key, []).append(item)
    earlier = [k for k in by_key if k.start < key.start]
    later = [k for k in by_key if k.start > key.start]
    interpolate = strategy is MissingObservationPolicy.INTERPOLATE
    if not earlier or (interpolate and (not later or not allow_lookahead)):
        return None
    keys = [max(earlier, key=lambda k: k.start)]
    if interpolate:
        keys.append(min(later, key=lambda k: k.start))
    sources = [_choose(by_key[k], RevisionPolicy.LATEST_AVAILABLE) for k in keys]
    source = sources[0]
    original = source.record
    if any((s.provider, s.record.value.unit, s.record.value.currency, s.record.value.basis)
           != (source.provider, original.value.unit, original.value.currency, original.value.basis)
           or s.record.value.value_type != ObservationValueType.DECIMAL for s in sources):
        return None

    def stamp(k):
        return k.start if isinstance(k.start, datetime) else datetime.combine(k.start, datetime.min.time(), UTC)

    slots = [DataSlot(slot_id=str(s.record.observation_id), timestamp=stamp(s.record.observation_key),
                      observable_reference=str(original.observable_id), value=s.record.value.value,
                      unit=s.record.value.unit, currency=s.record.value.currency) for s in sources]
    slots.insert(1, DataSlot(slot_id="target", timestamp=stamp(key),
                             observable_reference=str(original.observable_id),
                             unit=original.value.unit, currency=original.value.currency))
    points = apply_interpolation(slots, allow_lookahead=True) if interpolate else apply_forward_fill(slots)
    if points[1].value is None:
        return None
    digest = content_hash(_wire((strategy, key, sources)))
    result = Observation(
        observation_id=f"research:{digest}", observation_key=key,
        observable_reference=original.observable_reference,
        value=replace(original.value, value=points[1].value), origin=ObservationOrigin.ESTIMATED,
        available_at=max((_known(s.record) for s in sources if _known(s.record)), default=None),
    )
    steps = tuple(step for s in sources for step in s.transformations)
    return _Candidate(result, source.provider, steps + (strategy.value,))


def _ids(values):
    if isinstance(values, (str, set, frozenset)):
        raise TypeError("Provider IDs must be an ordered sequence")
    ids = tuple(values)
    if any(not isinstance(pid, str) or not pid.strip() for pid in ids):
        raise ValueError("Invalid provider ID")
    return ids


def _providers(registry, req, ctx, family, policy, primary, allowed, fallbacks):
    """Yield candidates lazily, without querying lower-priority providers after success."""
    entries = registry.list_providers()
    sockets = {p.provider_id: (p, method) for p in entries
               if (allowed is None or p.provider_id in allowed)
               and (method := _socket(p, family, ctx))}
    if primary:
        order = (primary, *fallbacks)
    elif sockets:
        if len(sockets) > 1 and policy is not ResolutionPolicy.PROVIDER_PRIORITY:
            raise ValueError("Ambiguous providers, specify a provider or priority policy")
        order = (next(iter(sockets)), *fallbacks)
    else:
        order = ()
    for i, pid in enumerate(dict.fromkeys(order)):
        if pid in sockets:
            entry, method = sockets[pid]
            try:
                records = _fetch(entry, method, req, replace(ctx, provider_id=pid))
            except LookupError:
                records = ()
            yield pid, records, i > 0


def _definition(registry, snapshot, ref, ctx, key):
    day = ctx.effective_date or (key.start.date() if isinstance(key.start, datetime) else key.start)
    if isinstance(snapshot, ObservationSnapshot) and snapshot.definitions:
        registry = ObservableRegistry(snapshot.definitions)
    if isinstance(snapshot, SealedSnapshot):
        captured = snapshot.get_definition(ref.observable_id)
        if captured:
            if ref.version is not None and ref.version != captured.version:
                raise ValueError("Snapshot definition version mismatch")
            ref = replace(ref, version=captured.version)
            if registry is None:
                if ctx.pinned_versions.get(ref.observable_id, captured.version) != captured.version:
                    raise ValueError("Context pin conflicts with snapshot")
                return ref, ObservableDefinition(
                    observable_id=ref.observable_id, version=captured.version, name=ref.observable_id,
                    observable_type=captured.observable_type or ObservableType.CUSTOM,
                    value_type="decimal", unit=captured.unit, currency=captured.currency,
                    methodology_reference=captured.methodology_version,
                )
    if registry is None or not registry.has_definitions:
        version = ctx.pinned_versions.get(ref.observable_id, ref.version)
        if ref.version and version != ref.version:
            raise ValueError("Conflicting definition version pins")
        return replace(ref, version=version), None
    definition = registry.resolve_definition_version(ref, effective_date=day, context=ctx)
    return replace(ref, observation_id=definition.observable_id, version=definition.version), definition


def _select(records, *, ref, definition, req, ctx, policy, revision, pin, provider,
            allowed, registry, rejected, research, allow_lookahead):
    exact, neighbours = [], []
    withdrawn = set()
    key = req.observation_key
    for record in records:
        if isinstance(record, ObservationRevision):
            rejected.append(RejectedCandidate(record.observation_id, provider, "Revision link without payload"))
            continue
        if not isinstance(record, Observation):
            raise TypeError("Candidates must contain Observation values")
        source = _source(record, source_id=provider is None)
        pid = provider or source
        other = record.observation_key
        if other != key and not (research and not key.window and not other.window
                                 and key.precision == other.precision and key.dimensions == other.dimensions):
            rejected.append(RejectedCandidate(record.observation_id, pid, "Observation key mismatch"))
            continue
        try:
            stated = record.observable_reference.provider_id
            if stated and source and stated != source:
                raise ValueError("Conflicting provider identity")
            if provider and source and provider != source:
                raise ValueError("Conflicting provider identity")
            if allowed is not None and pid not in allowed:
                raise ValueError("Unauthorised provider")
            identifier = record.observable_id
            if registry and normalise_observable_id(identifier) != normalise_observable_id(ref.observable_id):
                try:
                    identifier = registry.resolve_alias(identifier, provider_namespace=pid)
                except KeyError:
                    identifier = registry.resolve_alias(identifier)
            if normalise_observable_id(identifier) != normalise_observable_id(ref.observable_id):
                raise ValueError("Observable identity mismatch")
            if ref.version and ref.version != record.observable_reference.version:
                raise ValueError("Definition version mismatch")
            methods = {m for m in (req.metadata.get("methodology_reference"),
                                    definition.methodology_reference if definition else None) if m}
            if methods and methods != {record.methodology_reference}:
                raise ValueError("Missing or conflicting observation methodology")
            if ref.benchmark_id and ref.benchmark_id != record.observable_reference.benchmark_id:
                raise ValueError("Benchmark mismatch")
            reason = _ineligible(record, req, ctx, policy, revision, pin)
            if reason:
                if reason == "Withdrawn observation" and record.supersedes_id:
                    withdrawn.add((pid, record.supersedes_id))
                raise ValueError(reason)
            normal, steps = _normalise(record, definition, req)
            if normal.observable_id != ref.observable_id:
                canonical = replace(normal.observable_reference, observation_id=ref.observable_id)
                normal = replace(normal, observable_reference=canonical)
            (exact if key == other else neighbours).append(_Candidate(normal, pid, steps))
        except (ValueError, KeyError, CommodityUnitError, PintError) as exc:
            rejected.append(RejectedCandidate(record.observation_id, pid, str(exc)))

    for pool in (exact, neighbours):
        for item in tuple(pool):
            if (item.provider, item.record.observation_id) in withdrawn:
                pool.remove(item)
                rejected.append(RejectedCandidate(item.record.observation_id, item.provider, "Superseded by withdrawal"))
    if exact:
        if policy is ResolutionPolicy.PROVIDER_PRIORITY and registry:
            order = [p.provider_id for p in registry.list_providers()]
            primary = next((pid for pid in order if any(c.provider == pid for c in exact)), None)
            eligible = [c for c in exact if c.provider == primary] if primary else exact
        else:
            eligible = exact
        try:
            selected = _choose(eligible, revision)
        except ValueError as exc:
            rejected.extend(RejectedCandidate(c.record.observation_id, c.provider, str(exc)) for c in eligible)
            raise
        for item in exact:
            if item is not selected:
                rejected.append(RejectedCandidate(item.record.observation_id, item.provider, "Lower precedence"))
        return selected, ()
    if research:
        computed = _research(neighbours, key, req.missing_data_policy, allow_lookahead)
        if computed:
            return computed, (req.missing_data_policy.value,)
    return None, ()


def resolve_observation(
    requirement: ObservationRequirement | DatedRequirement, *,
    registry: ObservableRegistry | None = None,
    observations: Iterable[Observation] | None = None,
    snapshot: ObservationSnapshot | SealedSnapshot | None = None,
    context: ObservationContext | None = None,
    policy: ResolutionPolicy | str | None = None,
    provider_id: str | None = None,
    pinned_revision_id: str | None = None,
    allowed_provider_ids: Iterable[str] | None = None,
    series_key: str | None = None,
    allow_lookahead: bool = False,
    condition_satisfied: bool | None = None,
    raise_on_error: bool = False,
) -> ObservationResolution:
    """Resolve one occurrence. Strict mode raises an error carrying the unresolved result.

    By default the contractual revision policy applies. A historical cutoff excludes
    records lacking knowledge timestamps. Research interpolation also needs explicit
    look-ahead permission and cannot use data beyond the supplied cutoff.
    """
    req = _contract(requirement)
    keys = req.effective_keys
    if len(keys) != 1:
        raise ValueError("Single resolution requires one key. Use resolve_observations for schedules")
    key = keys[0]
    req = replace(req, observation_key=key, observation_keys=())
    ctx = context or ObservationContext()
    mode = ResolutionPolicy(policy) if policy is not None else None
    explicit_provider = mode is ResolutionPolicy.EXPLICIT_PROVIDER
    revision = ctx.revision_policy or req.revision_policy
    if mode in (ResolutionPolicy.FIRST_PUBLISHED, ResolutionPolicy.LATEST_AVAILABLE, ResolutionPolicy.FINAL_ONLY):
        revision = RevisionPolicy(mode.value)
    required_pin = req.metadata.get("pinned_revision_id")
    if required_pin is not None and pinned_revision_id is not None and required_pin != pinned_revision_id:
        raise ValueError("Conflicting observation revision pins")
    pin = pinned_revision_id or required_pin
    if req.revision_policy is RevisionPolicy.PINNED_REVISION and not pin:
        raise ValueError("Contract requires pinned_revision_id")
    if mode is ResolutionPolicy.PINNED or pin is not None:
        revision = RevisionPolicy.PINNED_REVISION
    if revision is RevisionPolicy.PINNED_REVISION and not pin:
        raise ValueError("Pinned resolution requires pinned_revision_id")
    if snapshot is not None and observations is not None:
        raise ValueError("Snapshot and live candidates cannot be combined")
    if snapshot is None and (mode is ResolutionPolicy.SNAPSHOT or ctx.snapshot_id):
        raise ValueError("A snapshot is required")
    if snapshot is not None:
        if ctx.snapshot_id and ctx.snapshot_id != snapshot.snapshot_id:
            raise ValueError("Snapshot ID mismatch")
        cutoff = snapshot.as_of if isinstance(snapshot, ObservationSnapshot) else snapshot.knowledge_time
        ctx = replace(ctx, snapshot_id=snapshot.snapshot_id, as_of=min(ctx.as_of or cutoff, cutoff))
        if isinstance(snapshot, ObservationSnapshot) and mode is not ResolutionPolicy.RESEARCH:
            records = snapshot.observations_at(key)
        else:
            records = _snapshot_records(snapshot, key, series_key)
    else:
        records = tuple(observations) if observations is not None else None

    allowed = None if allowed_provider_ids is None else set(_ids(allowed_provider_ids))
    if "allowed_provider_ids" in req.metadata:
        declared = set(_ids(req.metadata["allowed_provider_ids"]))
        allowed = declared if allowed is None else allowed & declared
    primary = provider_id or ctx.provider_id or req.observable_reference.provider_id
    if len({p for p in (provider_id, ctx.provider_id, req.observable_reference.provider_id) if p}) > 1:
        raise ValueError("Conflicting provider restrictions")
    if explicit_provider and not primary:
        raise ValueError("Explicit provider policy requires a provider ID")
    fallbacks = () if explicit_provider else _ids(req.metadata.get("fallback_provider_ids", ()))
    if ctx.perspective is ObservationPerspective.SCENARIO:
        mode = ResolutionPolicy.SCENARIO
    research = (mode is ResolutionPolicy.RESEARCH
                and ctx.missing_observation_policy in (None, req.missing_data_policy)
                and revision is not RevisionPolicy.PINNED_REVISION
                and req.missing_data_policy in (MissingObservationPolicy.FORWARD_FILL, MissingObservationPolicy.INTERPOLATE))
    refs = [req.observable_reference]
    if (req.missing_data_policy is MissingObservationPolicy.SUBSTITUTE
            and ctx.missing_observation_policy in (None, MissingObservationPolicy.SUBSTITUTE)):
        refs.extend(req.alternative_references)
    rejected, diagnostics = [], []
    selected = None
    applied = ()
    resolved_ref = req.observable_reference
    validation = validate_requirement(req)
    if not validation.is_valid:
        diagnostics.extend(issue.message for issue in validation.errors)
    elif req.condition_reference and condition_satisfied is not True:
        diagnostics.append("Contractual condition not confirmed")
    elif req.sub_requirements:
        diagnostics.append("Composite requirements must be resolved per component")
    else:
        for index, reference in enumerate(refs):
            if reference.provider_id and primary and reference.provider_id not in (primary, *fallbacks):
                diagnostics.append("Alternative provider is not authorised")
                continue
            try:
                ref, definition = _definition(registry, snapshot, reference, ctx, key)
            except (KeyError, ValueError) as exc:
                diagnostics.append(str(exc))
                continue
            if not index:
                resolved_ref = ref
            target = replace(req, observable_reference=ref)
            preferred = reference.provider_id or primary
            if records is None and registry is not None:
                family = definition.observable_type.value if definition else ref.observation_type
                sources = _providers(registry, target, ctx, family, mode, preferred, allowed, fallbacks)
            elif preferred:
                by_provider = {}
                for record in records or ():
                    source = _source(record)
                    if source not in (preferred, *fallbacks):
                        rejected.append(RejectedCandidate(record.observation_id, source, "Provider mismatch"))
                    else:
                        by_provider.setdefault(source, []).append(record)
                sources = ((None, by_provider.get(pid, ()), i > 0)
                           for i, pid in enumerate(dict.fromkeys((preferred, *fallbacks))))
            else:
                sources = [(None, records or (), False)]
            try:
                for pid, candidates, fallback in sources:
                    selected, treatments = _select(
                        candidates, ref=ref, definition=definition, req=target, ctx=ctx, policy=mode,
                        revision=revision, pin=pin, provider=pid, allowed=allowed, registry=registry,
                        rejected=rejected, research=research, allow_lookahead=allow_lookahead,
                    )
                    if selected:
                        resolved_ref = ref
                        applied = ((f"substitute:{ref.observable_id}",) if index else ()) + (
                            (f"provider:{selected.provider}",) if fallback else ()) + treatments
                        break
            except ValueError as exc:
                diagnostics.append(str(exc))
                break
            if selected:
                break
    if not selected:
        diagnostics.append("No eligible observation")
    record = selected.record if selected else None
    rejected.sort(key=lambda r: (r.observation_id, r.provider_reference or "", r.reason))
    data = dict(
        requirement_id=req.requirement_id, observable_reference=resolved_ref, observation_key=key,
        observation=record, provider_reference=selected.provider if selected else None,
        selected_revision=(record.revision_id or record.observation_id) if record else None,
        knowledge_time=ctx.as_of or (_known(record) if record else None),
        applied_transformations=selected.transformations if selected else (), applied_fallbacks=applied,
        rejected_candidates=tuple(rejected), diagnostics=tuple(diagnostics), snapshot_id=ctx.snapshot_id,
    )
    fingerprint = content_hash(_wire(("observation-resolution-v1", mode, revision, pin, data)))
    result = ObservationResolution(**data, fingerprint=fingerprint)
    if not result.is_resolved and (raise_on_error or policy == ResolutionPolicy.STRICT):
        if any("Ambiguous" in message for message in diagnostics):
            raise AmbiguousObservationError(result)
        if rejected:
            raise IneligibleObservationError(result)
        raise MissingObservationError(result)
    return result


def resolve_observations(requirements, *, observations=None, keys_by_requirement=None,
                         **options) -> tuple[ObservationResolution, ...]:
    """Resolve in contractual order. Base declarations need explicitly supplied Calendar keys."""
    if isinstance(requirements, (ObservationRequirement, DatedRequirement, BaseObservationRequirement)):
        requirements = (requirements,)
    records = tuple(observations) if observations is not None else None
    results = []
    for item in requirements:
        if isinstance(item, BaseObservationRequirement):
            keys = (keys_by_requirement or {}).get(item.requirement_id)
            if not keys:
                raise ValueError(f"Supply observation keys for Base requirement {item.requirement_id}")
            for key in (keys,) if isinstance(keys, ObservationKey) else keys:
                dated = DatedRequirement(requirement=item, observation_key=key)
                results.append(resolve_observation(dated, observations=records, **options))
            continue
        req = _contract(item)
        if not req.effective_keys:
            raise ValueError("Supply scheduled keys before resolution")
        for key in req.effective_keys:
            single = replace(req, observation_key=key, observation_keys=())
            results.append(resolve_observation(single, observations=records, **options))
    return tuple(results)


class ObservationResolver:
    """Reusable offline resolver bound to a caller's registry and optional snapshot."""

    def __init__(self, registry: ObservableRegistry | None = None, *, snapshot=None):
        self.registry = registry
        self.snapshot = snapshot

    def resolve(self, requirement, *, context: ObservationContext | None = None, **options) -> ObservationResolution:
        return resolve_observation(requirement, registry=self.registry, context=context,
                                   snapshot=self.snapshot, **options)

    def resolve_many(self, requirements, *, context: ObservationContext | None = None, **options):
        return resolve_observations(requirements, registry=self.registry, context=context,
                                    snapshot=self.snapshot, **options)
