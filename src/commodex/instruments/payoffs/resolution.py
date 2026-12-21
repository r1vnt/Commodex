"""Multi-dimensional deterministic payoff & implementation resolution (rejecting conflicting ambiguity).

Supports resolution by:
- Canonical payoff ID (with alias resolution)
- Payoff type
- Explicit version
- Instrument specification reference
- Contractual parameters
- Effective date
- Knowledge time
- Provider/implementation capabilities
- Registered custom definitions

Guarantees:
1. NEVER selects an arbitrary implementation or definition when several equally applicable candidates conflict.
2. Numerical backend selection remains strictly independent of contractual payoff resolution.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from .enums import PayoffType
from .exceptions import AmbiguousPayoffResolutionError, PayoffNotFoundError, PayoffProviderError
from .protocols import PayoffResolutionContext
from .registry import (
    DEFAULT_PAYOFF_REGISTRY,
    PayoffRegistry,
    RegisteredPayoffImplementation,
    RegisteredPayoffRecord,
)
from .types import PayoffDefinition

__all__ = (
    "ResolvedPayoffDefinition",
    "ResolvedPayoffImplementation",
    "resolve_payoff_definition",
    "resolve_payoff_implementation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedPayoffDefinition:
    """Result of deterministically resolving a configured :class:`PayoffDefinition`."""

    payoff_id: str
    version: str
    definition: PayoffDefinition
    provider_id: str
    resolved_from_alias: str | None = None
    implementation_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedPayoffImplementation:
    """Result of deterministically resolving a trusted mathematical payoff implementation."""

    implementation_id: str
    payoff_type: PayoffType
    version: str
    entry: RegisteredPayoffImplementation


def _matches_parameters(
    required_constraints: Mapping[str, Any],
    supplied_parameters: Mapping[str, Any],
) -> bool:
    for k, expected in required_constraints.items():
        if k not in supplied_parameters:
            return False
        if supplied_parameters[k] != expected:
            return False
    return True


def _record_matches_context(rec: RegisteredPayoffRecord, ctx: PayoffResolutionContext, canonical_id: str | None) -> bool:
    if canonical_id is not None and rec.payoff_id != canonical_id:
        return False
    if ctx.payoff_type is not None and rec.definition.payoff_type is not ctx.payoff_type:
        return False
    if ctx.version is not None and rec.version != ctx.version:
        return False
    if ctx.specification_reference is not None:
        if ctx.specification_reference not in rec.specification_references:
            return False
    if ctx.effective_date is not None and rec.effective_period is not None:
        if not rec.effective_period.contains(ctx.effective_date):
            return False
    if ctx.knowledge_time is not None and rec.published_at is not None:
        if rec.published_at > ctx.knowledge_time:
            return False
    if ctx.required_capabilities and not ctx.required_capabilities.issubset(rec.capabilities):
        return False
    if not ctx.allow_custom_definitions and (rec.is_custom or rec.definition.payoff_type == PayoffType.CUSTOM):
        return False
    if ctx.contractual_parameters:
        # Every contractual parameter specified in the resolution context must match the definition's parameters
        for k, v in ctx.contractual_parameters.items():
            if k not in rec.definition.parameters or rec.definition.parameters[k] != v:
                return False
    return True


def select_version(records, context: PayoffResolutionContext) -> RegisteredPayoffRecord:
    """Apply temporal precedence only within one identity and source."""
    candidates = [r for r in records if _record_matches_context(r, context, None)]
    if not candidates:
        raise PayoffNotFoundError(f"No matching version for {context.payoff_id!r}")
    if context.effective_date:
        bounded = [r for r in candidates if r.effective_period is not None]
        candidates = bounded or candidates
    if context.knowledge_time and all(r.published_at for r in candidates):
        latest = max(r.published_at for r in candidates)
        candidates = [r for r in candidates if r.published_at == latest]
    if len(candidates) > 1:
        versions = tuple(sorted(r.version for r in candidates))
        raise AmbiguousPayoffResolutionError(f"Conflicting payoff versions: {versions}", candidates=versions)
    return candidates[0]


def resolve_payoff_definition(
    context: PayoffResolutionContext,
    *,
    registry: PayoffRegistry | None = None,
) -> ResolvedPayoffDefinition:
    """Filter all sources and reject ties, including conflicts between local and external records."""
    reg = registry or DEFAULT_PAYOFF_REGISTRY
    canonical = reg.resolve_payoff_alias(context.payoff_id) if context.payoff_id else None
    alias = context.payoff_id if canonical != context.payoff_id else None
    matches = []
    if context.provider_id in (None, "registry"):
        ids = (canonical,) if canonical else reg.list_payoffs(payoff_type=context.payoff_type)
        for pid in ids:
            try:
                matches.append(select_version(reg.get_records(pid), context))
            except PayoffNotFoundError:
                continue

    for provider in reg.get_providers():
        if context.provider_id not in (None, provider.provider_id):
            continue
        capabilities = frozenset(getattr(provider, "capabilities", ()))
        if not context.required_capabilities.issubset(capabilities):
            continue
        ids = (canonical,) if canonical else getattr(provider, "list_payoff_ids", lambda: ())()
        for pid in sorted(set(ids)):
            query = replace(context, payoff_id=pid)
            try:
                definition = provider.get_payoff_definition(pid, context=query)
            except KeyError:
                continue
            if definition is None:
                continue
            if not isinstance(definition, PayoffDefinition) or str(definition.payoff_id) != pid:
                raise PayoffProviderError(f"Provider {provider.provider_id!r} returned a mismatched definition for {pid!r}")
            # Providers own publication history and specification mappings. Recheck all
            # constraints observable on the returned definition, even for custom providers.
            record = RegisteredPayoffRecord(
                definition=definition, provider_id=provider.provider_id, capabilities=capabilities,
                implementation_id=definition.parameters.get("implementation_id"),
            )
            if _record_matches_context(record, replace(query, specification_reference=None), pid):
                matches.append(record)
    if not matches:
        raise PayoffNotFoundError(f"No payoff definition matches resolution context: {context}")
    if len(matches) > 1:
        ids = tuple(sorted(f"{r.provider_id}:{r.payoff_id}@{r.version}" for r in matches))
        raise AmbiguousPayoffResolutionError(f"Conflicting payoff definitions: {ids}", candidates=ids)
    rec = matches[0]
    return ResolvedPayoffDefinition(
        payoff_id=rec.payoff_id, version=rec.version, definition=rec.definition,
        provider_id=rec.provider_id, resolved_from_alias=alias, implementation_id=rec.implementation_id,
    )


def resolve_payoff_implementation(
    payoff_type_or_id: PayoffType | str,
    *,
    context: PayoffResolutionContext | None = None,
    registry: PayoffRegistry | None = None,
) -> ResolvedPayoffImplementation:
    """Resolve a unique trusted mathematical payoff implementation (NEVER picks arbitrarily among equal conflicts)."""
    reg = registry or DEFAULT_PAYOFF_REGISTRY
    ctx = context or PayoffResolutionContext()

    by_id = not isinstance(payoff_type_or_id, PayoffType) and reg.is_implementation_allowlisted(payoff_type_or_id)
    try:
        pt = ctx.payoff_type if by_id else PayoffType(payoff_type_or_id)
    except ValueError as exc:
        raise PayoffNotFoundError(f"Unknown implementation or type {payoff_type_or_id!r}") from exc
    candidates: list[RegisteredPayoffImplementation] = []
    for impl in reg.list_implementations(payoff_type=pt):
        if by_id and impl.implementation_id != payoff_type_or_id:
            continue
        if ctx.payoff_type is not None and impl.payoff_type != ctx.payoff_type:
            continue
        if ctx.version is not None and impl.version != ctx.version:
            continue
        if ctx.specification_reference is not None:
            if impl.specification_references and ctx.specification_reference not in impl.specification_references:
                continue
        if ctx.effective_date is not None and impl.effective_period is not None:
            if not impl.effective_period.contains(ctx.effective_date):
                continue
        if ctx.knowledge_time is not None and impl.published_at is not None:
            if impl.published_at > ctx.knowledge_time:
                continue
        if ctx.required_capabilities and not ctx.required_capabilities.issubset(impl.capabilities):
            continue
        if impl.parameter_constraints and not _matches_parameters(impl.parameter_constraints, ctx.contractual_parameters):
            continue
        candidates.append(impl)

    if not candidates:
        raise PayoffNotFoundError(
            f"No registered payoff implementation found for request={payoff_type_or_id!r} under context={ctx}"
        )

    # Prefer strictly higher explicit specificity (specification match or priority)
    if ctx.specification_reference is not None:
        spec_matched = [c for c in candidates if ctx.specification_reference in c.specification_references]
        if spec_matched:
            candidates = spec_matched

    max_priority = max(c.priority for c in candidates)
    top = [c for c in candidates if c.priority == max_priority]

    if len(top) == 1:
        chosen = top[0]
        return ResolvedPayoffImplementation(
            implementation_id=chosen.implementation_id,
            payoff_type=chosen.payoff_type,
            version=chosen.version,
            entry=chosen,
        )

    # Equal priority & equal applicability -> MUST raise AmbiguousPayoffResolutionError!
    names = [c.implementation_id for c in top]
    ids = tuple(sorted(names if len(set(names)) == len(top) else
                       [f"{c.implementation_id}@{c.version}" for c in top]))
    raise AmbiguousPayoffResolutionError(
        f"Multiple equally applicable payoff implementations conflict for {payoff_type_or_id!r}: {ids}",
        candidates=ids,
    )
