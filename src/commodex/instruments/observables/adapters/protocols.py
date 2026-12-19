"""Structural interfaces shared with the registry and resolver."""

from ..protocols import (
    BulkObservationProvider, HistoricalObservationProvider, ObservationProvider,
    ObservationRevisionProvider, ObservationSeriesProvider, ObservationSnapshotProvider,
    PointInTimeObservationProvider, ProviderCapability, detect_provider_capabilities,
    validate_provider_protocol,
)

__all__ = (
    "BulkObservationProvider", "HistoricalObservationProvider", "ObservationProvider",
    "ObservationRevisionProvider", "ObservationSeriesProvider", "ObservationSnapshotProvider",
    "PointInTimeObservationProvider", "ProviderCapability", "detect_provider_capabilities",
    "validate_provider_protocol",
)
