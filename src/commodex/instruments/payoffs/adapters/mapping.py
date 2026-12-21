"""Read-only mapping-backed payoff adapter with security allowlist enforcement."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from ..exceptions import PayoffNotFoundError
from ..protocols import PayoffResolutionContext
from ..types import PayoffDefinition
from ..registry import RegisteredPayoffRecord
from ..resolution import select_version
from .base import BasePayoffAdapter, definition_from_external_mapping

__all__ = ("MappingPayoffAdapter",)


class MappingPayoffAdapter(BasePayoffAdapter):
    """Read-only provider over a Python mapping of ``payoff_id -> PayoffDefinition | config dict``."""

    def __init__(
        self,
        data: Mapping[str, PayoffDefinition | Mapping[str, Any]],
        *,
        provider_id: str = "mapping",
        allowlisted_implementations: Iterable[str] | None = None,
        capabilities: Iterable[str] = ("mapping", "read_only"),
    ) -> None:
        super().__init__(provider_id=provider_id, capabilities=capabilities)
        allowlist = None if allowlisted_implementations is None else frozenset(allowlisted_implementations)
        parsed: dict[str, PayoffDefinition] = {}
        for k, v in data.items():
            if isinstance(v, PayoffDefinition):
                parsed[str(k)] = v
            elif isinstance(v, Mapping):
                payload = dict(v)
                payload.setdefault("payoff_id", str(k))
                parsed[str(k)] = definition_from_external_mapping(
                    payload,
                    allowlisted_implementations=allowlist,
                )
            else:
                raise TypeError(f"Mapping value for {k!r} must be PayoffDefinition or Mapping (got {type(v).__name__})")
            if str(parsed[str(k)].payoff_id) != str(k):
                raise ValueError(f"Mapping key {k!r} differs from payoff_id")
        self._definitions = parsed

    def get_payoff_definition(
        self,
        payoff_id: str,
        *,
        context: PayoffResolutionContext | None = None,
    ) -> PayoffDefinition:
        if payoff_id not in self._definitions:
            raise PayoffNotFoundError(f"Payoff {payoff_id!r} not found in mapping provider {self.provider_id!r}")
        defn = self._definitions[payoff_id]
        record = RegisteredPayoffRecord(definition=defn, provider_id=self.provider_id,
                                        capabilities=self.capabilities)
        return select_version((record,), context or PayoffResolutionContext()).definition

    def list_payoff_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._definitions.keys()))
