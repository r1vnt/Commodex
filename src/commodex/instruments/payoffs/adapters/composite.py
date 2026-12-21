"""Composite multi-provider payoff adapter with strict conflict detection."""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum
from dataclasses import replace

from ..exceptions import AmbiguousPayoffResolutionError, PayoffNotFoundError
from ..protocols import PayoffDefinitionProvider, PayoffListableProvider, PayoffResolutionContext
from ..types import PayoffDefinition
from .base import BasePayoffAdapter

__all__ = (
    "ProviderConflictPolicy",
    "CompositePayoffAdapter",
)


class ProviderConflictPolicy(StrEnum):
    """Controls behaviour when multiple child providers return definitions for the same payoff_id."""

    RAISE_ON_CONFLICT = "raise_on_conflict"  # Default: never pick arbitrarily!
    ORDERED_PRECEDENCE = "ordered_precedence"  # Explicit caller-declared provider precedence


class CompositePayoffAdapter(BasePayoffAdapter):
    """Chains multiple :class:`PayoffDefinitionProvider` instances without silently resolving conflicts."""

    def __init__(
        self,
        providers: Iterable[PayoffDefinitionProvider],
        *,
        provider_id: str = "composite",
        conflict_policy: ProviderConflictPolicy = ProviderConflictPolicy.RAISE_ON_CONFLICT,
        capabilities: Iterable[str] = ("composite",),
    ) -> None:
        super().__init__(provider_id=provider_id, capabilities=capabilities)
        ps = tuple(providers)
        if not ps:
            raise ValueError("CompositePayoffAdapter requires at least one child provider")
        for p in ps:
            if not isinstance(p, PayoffDefinitionProvider):
                raise TypeError(f"Expected PayoffDefinitionProvider, got {type(p).__name__}")
        pol = (
            conflict_policy
            if isinstance(conflict_policy, ProviderConflictPolicy)
            else ProviderConflictPolicy(str(conflict_policy))
        )
        self._providers = ps
        self._conflict_policy = pol

    @property
    def providers(self) -> tuple[PayoffDefinitionProvider, ...]:
        return self._providers

    def get_payoff_definition(
        self,
        payoff_id: str,
        *,
        context: PayoffResolutionContext | None = None,
    ) -> PayoffDefinition:
        hits: list[tuple[str, PayoffDefinition]] = []
        if context and context.provider_id == self.provider_id:
            context = replace(context, provider_id=None, required_capabilities=frozenset())
        for prov in self._providers:
            if context is not None and context.provider_id is not None and prov.provider_id != context.provider_id:
                continue
            try:
                defn = prov.get_payoff_definition(payoff_id, context=context)
                if defn is not None:
                    if self._conflict_policy is ProviderConflictPolicy.ORDERED_PRECEDENCE:
                        return defn
                    hits.append((prov.provider_id, defn))
            except KeyError:
                continue

        if not hits:
            raise PayoffNotFoundError(f"Payoff {payoff_id!r} not found in composite provider {self.provider_id!r}")
        if len(hits) == 1:
            return hits[0][1]

        ids = tuple(p for p, _ in hits)
        raise AmbiguousPayoffResolutionError(
            f"Conflicting payoff definitions for {payoff_id!r} across providers: {ids}",
            candidates=ids,
        )

    def list_payoff_ids(self) -> tuple[str, ...]:
        ids: list[str] = []
        for prov in self._providers:
            if isinstance(prov, PayoffListableProvider):
                ids.extend(prov.list_payoff_ids())
        return tuple(sorted(set(ids)))
