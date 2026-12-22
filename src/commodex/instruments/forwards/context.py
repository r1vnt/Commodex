"""Externally supplied information stays outside contractual definitions."""

from dataclasses import dataclass

from ..base.context import InstrumentResolutionContext, ObservationProviderProtocol
from ..observables.types import ObservationContext, ObservationSnapshot
from .exceptions import ForwardValidationError


@dataclass(frozen=True, kw_only=True)
class ForwardContext(InstrumentResolutionContext):
    observation_context: ObservationContext | None = None
    observation_snapshot: ObservationSnapshot | None = None
    observation_provider: ObservationProviderProtocol | None = None

    def __post_init__(self):
        super().__post_init__()
        obs = self.observation_context
        if obs is not None:
            if not isinstance(obs, ObservationContext):
                raise ForwardValidationError("Expected an observation context")
            if obs.as_of and (not self.as_of or obs.as_of > self.as_of.value):
                raise ForwardValidationError("Observation context exceeds knowledge time")
        snapshot = self.observation_snapshot
        if snapshot is not None:
            if not isinstance(snapshot, ObservationSnapshot):
                raise ForwardValidationError("Expected an observation snapshot")
            if self.as_of is None or snapshot.as_of > self.as_of.value:
                raise ForwardValidationError("Snapshot requires a compatible knowledge cutoff")
