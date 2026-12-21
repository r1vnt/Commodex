"""Immutable snapshot-backed payoff adapter guaranteeing reproducible point-in-time resolution."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

from ..protocols import PayoffResolutionContext
from ..registry import PayoffRegistry, PayoffRegistrySnapshot
from ..types import PayoffDefinition
from .base import BasePayoffAdapter

__all__ = ("SnapshotPayoffAdapter",)


class SnapshotPayoffAdapter(BasePayoffAdapter):
    """Read-only :class:`PayoffDefinitionProvider` backed by an immutable :class:`PayoffRegistrySnapshot`."""

    def __init__(
        self,
        snapshot: PayoffRegistrySnapshot,
        *,
        provider_id: str | None = None,
        capabilities: Iterable[str] = ("snapshot", "immutable", "point_in_time"),
    ) -> None:
        if not isinstance(snapshot, PayoffRegistrySnapshot):
            raise TypeError(f"Expected PayoffRegistrySnapshot, got {type(snapshot).__name__}")
        super().__init__(provider_id=provider_id or f"snapshot:{snapshot.snapshot_id}", capabilities=capabilities)
        self._snapshot = snapshot
        self._registry = PayoffRegistry()
        self._registry.restore_snapshot(replace(snapshot, providers=()))

    @property
    def snapshot(self) -> PayoffRegistrySnapshot:
        return self._snapshot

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
