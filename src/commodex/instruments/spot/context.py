"""Offline resolution context. Providers receive Base's explicit information cutoff."""

from dataclasses import dataclass

from ..base.context import InstrumentResolutionContext, ObservationProviderProtocol
from ..observables.types import ObservationSnapshot
from .exceptions import SpotValidationError


@dataclass(frozen=True, kw_only=True)
class SpotContext(InstrumentResolutionContext):
    observation_snapshot: ObservationSnapshot | None = None
    observation_provider: ObservationProviderProtocol | None = None

    def __post_init__(self):
        super().__post_init__()
        if self.observation_snapshot is not None and not isinstance(self.observation_snapshot, ObservationSnapshot):
            raise SpotValidationError("Expected an ObservationSnapshot")
        if self.observation_snapshot is not None and self.as_of is not None:
            if self.observation_snapshot.as_of > self.as_of.value:
                raise SpotValidationError("Observation snapshot exceeds the context cutoff")
        if self.observation_provider is not None and not isinstance(self.observation_provider, ObservationProviderProtocol):
            raise SpotValidationError("Expected an observation provider")
