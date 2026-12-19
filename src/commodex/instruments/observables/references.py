"""Typed observable reference resolution and provenance-preserving helpers (Section 5).

Resolves :class:`ObservableReference` and Base :class:`ObservationReference`
instances against definitions, alias registries, external provider mappings,
or injected resolvers while preserving version pinning, effective dates, and
point-in-time semantics.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from ..base.enums import ReferencePolicy
from ..specifications.identifiers import _text
from .identifiers import (
    ObservableAliasRegistry,
    normalise_observable_id,
    resolve_external_identifier,
    resolve_observable_alias,
    validate_observable_id,
)
from .types import (
    CalendarReference,
    CommodityReference,
    GradeReference,
    InstrumentReference,
    LocationReference,
    ObservableDefinition,
    ObservableId,
    ObservableReference,
    ObservationContext,
    ObservationReference,
)

__all__ = (
    # Re-exported reference types & policy
    "ObservableReference",
    "ObservationReference",
    "CommodityReference",
    "InstrumentReference",
    "LocationReference",
    "GradeReference",
    "CalendarReference",
    "ReferencePolicy",
    # Resolution & comparison records
    "ResolvedObservableReference",
    "ObservableReferenceComparison",
    # Public functions
    "resolve_observable_reference",
    "validate_observable_reference",
    "pin_observable_reference",
    "compare_observable_references",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedObservableReference:
    """Deterministic result of resolving an :class:`ObservableReference`."""

    reference: ObservableReference
    canonical_id: ObservableId
    definition: ObservableDefinition | None = None
    resolved_via: str = "direct"
    policy: ReferencePolicy = ReferencePolicy.EFFECTIVE_DATED
    effective_date: date | None = None
    as_of: datetime | None = None
    version: str | None = None
    provider_id: str | None = None
    diagnostics: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.reference, ObservableReference):
            raise TypeError("reference must be an ObservableReference")
        object.__setattr__(self, "canonical_id", ObservableId(self.canonical_id))
        if self.definition is not None and not isinstance(self.definition, ObservableDefinition):
            raise TypeError("definition must be an ObservableDefinition or None")
        object.__setattr__(self, "resolved_via", _text(self.resolved_via, "resolved_via").lower())
        pol = self.policy if isinstance(self.policy, ReferencePolicy) else ReferencePolicy(str(self.policy).strip().lower())
        object.__setattr__(self, "policy", pol)
        object.__setattr__(self, "diagnostics", tuple(str(d) for d in self.diagnostics))


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservableReferenceComparison:
    """Structured comparison between two observable references."""

    same_observable: bool
    same_version: bool
    same_provider: bool
    left_id: ObservableId
    right_id: ObservableId
    differences: tuple[str, ...] = ()


def _coerce_reference(ref: ObservableReference | ObservationReference | ObservableId | str) -> ObservableReference:
    if isinstance(ref, ObservableReference):
        return ref
    if isinstance(ref, ObservationReference):
        return ObservableReference(
            observable_id=ref.observation_id,
            observation_type=ref.observation_type,
            provider_id=ref.provider_id,
            benchmark_id=ref.benchmark_id,
            unit=ref.unit,
            currency=ref.currency,
            calendar_id=ref.calendar_id,
            version=ref.version,
        )
    return ObservableReference(observable_id=ObservableId(str(ref)))


def _is_effective(defn: ObservableDefinition, eff_date: date | None) -> bool:
    if eff_date is None or defn.effective_period is None:
        return True
    return defn.effective_period.contains(eff_date)


def _select_definition(
    candidates: list[ObservableDefinition],
    *,
    requested_version: str | None,
    policy: ReferencePolicy,
    effective_date: date | None,
) -> tuple[ObservableDefinition | None, list[str]]:
    diagnostics: list[str] = []
    if not candidates:
        return None, diagnostics

    filtered = list(candidates)
    if policy is ReferencePolicy.PINNED:
        if requested_version is None:
            raise ValueError("ReferencePolicy.PINNED requires an explicit version on the reference or context")
        filtered = [d for d in filtered if d.version == requested_version]
        if not filtered:
            diagnostics.append(f"No definition matching pinned version {requested_version!r}")
            return None, diagnostics
    elif requested_version is not None:
        exact = [d for d in filtered if d.version == requested_version]
        if exact:
            filtered = exact
        elif policy is not ReferencePolicy.LATEST_COMPATIBLE:
            diagnostics.append(f"Requested version {requested_version!r} not found")
            return None, diagnostics

    if policy in {ReferencePolicy.EFFECTIVE_DATED, ReferencePolicy.POINT_IN_TIME} and effective_date is not None:
        eff_matches = [d for d in filtered if _is_effective(d, effective_date)]
        if not eff_matches:
            diagnostics.append(f"No definition effective on {effective_date.isoformat()}")
            return None, diagnostics
        filtered = eff_matches

    # Deterministic selection by version (or last effective start date)
    def _sort_key(d: ObservableDefinition) -> tuple[str, str]:
        ep = d.effective_period
        start = (getattr(ep, "start", None) or getattr(ep, "effective_from", None)) if ep is not None else None
        return (d.version or "", start.isoformat() if start is not None else "")

    filtered.sort(key=_sort_key)
    return filtered[-1], diagnostics


def resolve_observable_reference(
    reference: ObservableReference | ObservationReference | ObservableId | str,
    *,
    definitions: Mapping[str, ObservableDefinition] | Iterable[ObservableDefinition] | None = None,
    alias_registry: ObservableAliasRegistry | None = None,
    provider_namespace: str | None = None,
    resolver: Callable[..., ObservableDefinition | None] | None = None,
    context: ObservationContext | None = None,
    policy: ReferencePolicy | str = ReferencePolicy.EFFECTIVE_DATED,
    strict: bool = False,
) -> ResolvedObservableReference:
    """Resolve an observable reference via direct ID, alias, external provider mapping, or callback (Section 5.3)."""
    obs_ref = _coerce_reference(reference)
    pol = policy if isinstance(policy, ReferencePolicy) else ReferencePolicy(str(policy).strip().lower())
    eff_date = context.effective_date if context is not None else None
    as_of = context.as_of if context is not None else None
    prov_ns = provider_namespace or obs_ref.provider_id or (context.provider_id if context is not None else None)

    canonical_id = obs_ref.observable_id
    resolved_via = "direct"
    diagnostics: list[str] = []

    # 1. Resolve external provider mapping first when provider_namespace is supplied
    if prov_ns is not None:
        try:
            canonical_id = resolve_external_identifier(prov_ns, str(obs_ref.observable_id), registry=alias_registry)
            resolved_via = "external_provider"
        except KeyError:
            pass

    # 2. Fall back to canonical alias resolution if not mapped via provider namespace
    if resolved_via == "direct":
        try:
            mapped = resolve_observable_alias(str(obs_ref.observable_id), registry=alias_registry)
            if mapped != canonical_id:
                canonical_id = mapped
                resolved_via = "alias"
        except KeyError:
            pass

    pinned_ver = obs_ref.version
    if pinned_ver is None and context is not None:
        pinned_ver = context.pinned_versions.get(str(canonical_id)) or context.pinned_versions.get(
            str(obs_ref.observable_id)
        )

    # 3. Look up matching ObservableDefinition(s) without mutating inputs
    candidates: list[ObservableDefinition] = []
    if definitions is not None:
        if isinstance(definitions, Mapping):
            for k in (str(canonical_id), str(normalise_observable_id(canonical_id))):
                if k in definitions:
                    val = definitions[k]
                    if isinstance(val, ObservableDefinition):
                        candidates.append(val)
                    elif isinstance(val, (tuple, list)):
                        candidates.extend(d for d in val if isinstance(d, ObservableDefinition))
        else:
            norm_target = str(normalise_observable_id(canonical_id))
            for d in definitions:
                if isinstance(d, ObservableDefinition) and (
                    d.observable_id == canonical_id or str(normalise_observable_id(d.observable_id)) == norm_target
                ):
                    candidates.append(d)

    selected_def, sel_diags = _select_definition(
        candidates,
        requested_version=pinned_ver,
        policy=pol,
        effective_date=eff_date,
    )
    diagnostics.extend(sel_diags)

    # 4. Optional external resolver callback
    if selected_def is None and resolver is not None:
        try:
            selected_def = resolver(canonical_id, version=pinned_ver, effective_date=eff_date, as_of=as_of)
        except TypeError:
            selected_def = resolver(canonical_id)
        if selected_def is not None:
            resolved_via = "provider_callback"

    if strict and selected_def is None:
        reason = "; ".join(diagnostics) if diagnostics else f"Observable definition {canonical_id!r} not found"
        raise KeyError(reason)

    return ResolvedObservableReference(
        reference=obs_ref,
        canonical_id=canonical_id,
        definition=selected_def,
        resolved_via=resolved_via,
        policy=pol,
        effective_date=eff_date,
        as_of=as_of,
        version=selected_def.version if selected_def is not None else pinned_ver,
        provider_id=prov_ns,
        diagnostics=tuple(diagnostics),
    )


def validate_observable_reference(
    reference: ObservableReference | ObservationReference,
) -> tuple[bool, tuple[str, ...]]:
    """Validate syntax and internal consistency of an :class:`ObservableReference`."""
    obs_ref = _coerce_reference(reference)
    id_res = validate_observable_id(obs_ref.observable_id)
    errors = list(id_res.errors)
    return (not errors, tuple(errors))


def pin_observable_reference(
    reference: ObservableReference | ObservationReference,
    version: str,
) -> ObservableReference:
    """Return a new immutable :class:`ObservableReference` pinned to ``version``."""
    obs_ref = _coerce_reference(reference)
    return ObservableReference(
        observable_id=obs_ref.observable_id,
        observation_type=obs_ref.observation_type,
        provider_id=obs_ref.provider_id,
        benchmark_id=obs_ref.benchmark_id,
        unit=obs_ref.unit,
        currency=obs_ref.currency,
        calendar_id=obs_ref.calendar_id,
        version=_text(version, "version"),
    )


def compare_observable_references(
    left: ObservableReference | ObservationReference | ObservableId | str,
    right: ObservableReference | ObservationReference | ObservableId | str,
    *,
    alias_registry: ObservableAliasRegistry | None = None,
) -> ObservableReferenceComparison:
    """Compare two observable references on canonical economic identity, version, and provider metadata."""
    l_ref = _coerce_reference(left)
    r_ref = _coerce_reference(right)
    l_res = resolve_observable_reference(l_ref, alias_registry=alias_registry)
    r_res = resolve_observable_reference(r_ref, alias_registry=alias_registry)

    same_obs = normalise_observable_id(l_res.canonical_id) == normalise_observable_id(r_res.canonical_id)
    same_ver = l_ref.version == r_ref.version
    same_prov = l_ref.provider_id == r_ref.provider_id
    diffs: list[str] = []
    if not same_obs:
        diffs.append(f"canonical_id: {l_res.canonical_id!r} != {r_res.canonical_id!r}")
    if not same_ver:
        diffs.append(f"version: {l_ref.version!r} != {r_ref.version!r}")
    if not same_prov:
        diffs.append(f"provider_id: {l_ref.provider_id!r} != {r_ref.provider_id!r}")

    return ObservableReferenceComparison(
        same_observable=same_obs,
        same_version=same_ver,
        same_provider=same_prov,
        left_id=l_res.canonical_id,
        right_id=r_res.canonical_id,
        differences=tuple(diffs),
    )
