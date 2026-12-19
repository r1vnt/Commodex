"""Abstract provenance interfaces and protocols (Section 40)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Protocol, runtime_checkable

from .types import ObservationProvenance

__all__ = (
    "ProvenanceCarrierProtocol",
    "BaseProvenanceTracker",
)


@runtime_checkable
class ProvenanceCarrierProtocol(Protocol):
    """Protocol for any observable artefact that exposes immutable provenance metadata."""

    @property
    def provenance(self) -> ObservationProvenance: ...


class BaseProvenanceTracker(ABC):
    """Abstract provenance recorder/lookup interface."""

    @abstractmethod
    def record(self, observation_id: str, provenance: ObservationProvenance) -> None:
        """Persist immutable provenance for ``observation_id``."""

    @abstractmethod
    def get(self, observation_id: str) -> ObservationProvenance | None:
        """Retrieve provenance for ``observation_id`` if recorded."""
