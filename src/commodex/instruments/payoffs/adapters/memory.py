"""In-memory versioned payoff adapter backed by a private :class:`PayoffRegistry`."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from datetime import datetime

from ..protocols import PayoffResolutionContext
from ..registry import PayoffRegistry
from ..types import PayoffDefinition
from .base import BasePayoffAdapter

__all__ = ("InMemoryPayoffAdapter",)


class InMemoryPayoffAdapter(BasePayoffAdapter):
    """Mutable in-memory :class:`PayoffDefinitionProvider` supporting versioned & effective-date lookups."""

    def __init__(
        self,
        *,
        provider_id: str = "memory",
        definitions: Iterable[PayoffDefinition] = (),
        capabilities: Iterable[str] = ("memory", "versioned"),
    ) -> None:
        super().__init__(provider_id=provider_id, capabilities=capabilities)
        self._registry = PayoffRegistry()
        for d in definitions:
            self._registry.register_payoff(d, is_custom=True)

    def add(
        self,
        definition: PayoffDefinition,
        *,
        published_at: datetime | None = None,
        specification_references: Iterable[str] = (),
        overwrite: bool = False,
    ) -> None:
        self._registry.register_payoff(
            definition,
            published_at=published_at,
            specification_references=specification_references,
            is_custom=True,
            overwrite=overwrite,
        )

    def register_alias(self, alias: str, target_payoff_id: str, *, overwrite: bool = False) -> None:
        self._registry.register_payoff_alias(alias, target_payoff_id, overwrite=overwrite)

    def get_payoff_definition(
        self,
        payoff_id: str,
        *,
        context: PayoffResolutionContext | None = None,
    ) -> PayoffDefinition:
        if context is not None:
            context = replace(context, provider_id=None, required_capabilities=frozenset())
        return self._registry.get_payoff(payoff_id, context=context)

    def list_payoff_ids(self) -> tuple[str, ...]:
        return self._registry.list_payoffs()
