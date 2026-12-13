"""Immutable snapshot-backed specification provider adapter for reproducible replay."""

from __future__ import annotations

from ..base import ProductSpecification
from ..registry import RegistrySnapshot
from ..serialisation import fingerprint as compute_fingerprint
from ..types import SpecificationSnapshot
from .base import BaseSpecificationAdapter, ProviderCategory

__all__ = ["SnapshotSpecificationAdapter"]


class SnapshotSpecificationAdapter(BaseSpecificationAdapter):
    """Serves a frozen, reproducible point-in-time snapshot of specifications."""

    def __init__(
        self,
        snapshot: RegistrySnapshot | SpecificationSnapshot,
        *,
        provider_id: str | None = None,
        category: ProviderCategory | str = ProviderCategory.INTERNAL_TRADING_SYSTEM,
    ) -> None:
        if isinstance(snapshot, RegistrySnapshot):
            specs = snapshot.specifications
            pid = provider_id or f"snapshot:{snapshot.snapshot_id}"
            fp = snapshot.fingerprint
        elif isinstance(snapshot, SpecificationSnapshot):
            specs = snapshot.specifications
            pid = provider_id or "snapshot"
            fp = compute_fingerprint(
                [(str(s.specification_id), str(s.version), compute_fingerprint(s)) for s in specs]
            )
        else:
            raise TypeError("Expected RegistrySnapshot or SpecificationSnapshot")
        super().__init__(pid, category=category)
        self._specs = tuple(sorted(specs, key=lambda s: (str(s.specification_id), str(s.version))))
        self._fingerprint = fp

    @property
    def fingerprint(self) -> str:
        return self._fingerprint

    def list_specifications(self) -> tuple[ProductSpecification, ...]:
        return self._specs
