"""Provider adapter wrapping a :class:`PayoffRegistry` as a ``PayoffDefinitionProvider``."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

from ..protocols import PayoffResolutionContext
from ..registry import DEFAULT_PAYOFF_REGISTRY, PayoffRegistry
from ..types import PayoffDefinition
from .base import BasePayoffAdapter

__all__ = ("PayoffProviderAdapter",)


class PayoffProviderAdapter(BasePayoffAdapter):
    """Exposes a :class:`PayoffRegistry` through the standard :class:`PayoffDefinitionProvider` protocol."""

    def __init__(
        self,
        registry: PayoffRegistry | None = None,
        *,
        provider_id: str = "registry_provider",
        capabilities: Iterable[str] = ("registry", "versioned"),
    ) -> None:
        super().__init__(provider_id=provider_id, capabilities=capabilities)
        self._registry = registry if registry is not None else DEFAULT_PAYOFF_REGISTRY

    @property
    def registry(self) -> PayoffRegistry:
        return self._registry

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
