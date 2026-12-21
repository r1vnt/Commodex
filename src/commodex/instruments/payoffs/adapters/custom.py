"""Custom callback/hook payoff adapter for proprietary internal trading system formulas."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from ..exceptions import PayoffNotFoundError, PayoffProviderError
from ..protocols import PayoffResolutionContext
from ..types import PayoffDefinition
from .base import BasePayoffAdapter

__all__ = ("CustomPayoffAdapter",)


class CustomPayoffAdapter(BasePayoffAdapter):
    """Adapter delegating to a trusted user-supplied resolver callback (e.g. internal LNG formula service)."""

    def __init__(
        self,
        *,
        provider_id: str,
        resolver: Callable[[str, PayoffResolutionContext | None], PayoffDefinition | None],
        lister: Callable[[], Iterable[str]] | None = None,
        capabilities: Iterable[str] = ("custom",),
    ) -> None:
        super().__init__(provider_id=provider_id, capabilities=capabilities)
        if not callable(resolver):
            raise TypeError("resolver must be callable")
        if lister is not None and not callable(lister):
            raise TypeError("lister must be callable or None")
        self._resolver = resolver
        self._lister = lister

    def get_payoff_definition(
        self,
        payoff_id: str,
        *,
        context: PayoffResolutionContext | None = None,
    ) -> PayoffDefinition:
        try:
            defn = self._resolver(payoff_id, context)
        except KeyError:
            raise
        except Exception as exc:
            raise PayoffProviderError(
                f"Custom payoff provider {self.provider_id!r} failed resolving {payoff_id!r}: {exc}"
            ) from exc
        if defn is None:
            raise PayoffNotFoundError(f"Payoff {payoff_id!r} not found in custom provider {self.provider_id!r}")
        if not isinstance(defn, PayoffDefinition):
            raise PayoffProviderError(
                f"Custom payoff provider {self.provider_id!r} returned {type(defn).__name__} instead of PayoffDefinition"
            )
        return defn

    def list_payoff_ids(self) -> tuple[str, ...]:
        if self._lister is None:
            return ()
        return tuple(sorted(str(x) for x in self._lister()))
