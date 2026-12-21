"""Adapter protocols bridging external payoff definition, expression, and implementation sources."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..protocols import (
    PayoffDefinitionProvider,
    PayoffExpressionProvider,
    PayoffImplementationProvider,
    PayoffListableProvider,
    PayoffResolutionContext,
)

__all__ = (
    "PayoffResolutionContext",
    "PayoffDefinitionProvider",
    "PayoffExpressionProvider",
    "PayoffImplementationProvider",
    "PayoffListableProvider",
    "PayoffAdapterProtocol",
)


@runtime_checkable
class PayoffAdapterProtocol(PayoffDefinitionProvider, Protocol):
    """Protocol implemented by all Commodex payoff adapters."""

    @property
    def capabilities(self) -> frozenset[str]: ...
