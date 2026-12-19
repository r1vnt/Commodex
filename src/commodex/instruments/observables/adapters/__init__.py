"""Offline observation adapters. Columnar dependencies load only when needed.

Use MemoryObservationAdapter(records) or a file adapter and pass the resulting
provider to ObservableRegistry.register_provider. Flat records use observation_id,
observable_id, observation_date (or instant), value_type and value. Map vendor
columns with columns={"VendorName": "observable_id", "Ignored": None}.
"""

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .base import (
        BaseObservationAdapter as BaseObservationAdapter,
    )
    from .validation import (
        AdapterError as AdapterError,
        validate_observations as validate_observations,
        validate_provider as validate_provider,
    )
    from .protocols import (
        ObservationProvider as ObservationProvider,
        ObservationRevisionProvider as ObservationRevisionProvider,
        HistoricalObservationProvider as HistoricalObservationProvider,
        ObservationSeriesProvider as ObservationSeriesProvider,
        ObservationSnapshotProvider as ObservationSnapshotProvider,
        PointInTimeObservationProvider as PointInTimeObservationProvider,
        BulkObservationProvider as BulkObservationProvider,
        ProviderCapability as ProviderCapability,
        detect_provider_capabilities as detect_provider_capabilities,
        validate_provider_protocol as validate_provider_protocol,
    )
    from .memory import (
        MemoryObservationAdapter as MemoryObservationAdapter,
        InMemoryObservationAdapter as InMemoryObservationAdapter,
    )
    from .mapping import (
        MappingObservationAdapter as MappingObservationAdapter,
        parse_observation_record as parse_observation_record,
    )
    from .csv import (
        CsvObservationAdapter as CsvObservationAdapter,
    )
    from .json import (
        JsonObservationAdapter as JsonObservationAdapter,
        observations_to_json as observations_to_json,
        export_observations_json as export_observations_json,
    )
    from .dataframe import (
        DataFrameObservationAdapter as DataFrameObservationAdapter,
    )
    from .arrow import (
        ArrowObservationAdapter as ArrowObservationAdapter,
    )
    from .parquet import (
        ParquetObservationAdapter as ParquetObservationAdapter,
    )
    from .custom import (
        CustomObservationAdapter as CustomObservationAdapter,
    )
    from .composite import (
        CompositeObservationAdapter as CompositeObservationAdapter,
    )
    from .snapshot import (
        SnapshotObservationAdapter as SnapshotObservationAdapter,
    )
    from .historical import (
        HistoricalObservationAdapter as HistoricalObservationAdapter,
    )
    from .provider_adapter import (
        ProviderAdapter as ProviderAdapter,
    )
    from .caching_adapter import (
        CachingObservationAdapter as CachingObservationAdapter,
    )
    from .normalising_adapter import (
        NormalisingObservationAdapter as NormalisingObservationAdapter,
    )

_MODULES = {
    "BaseObservationAdapter": "base",
    "AdapterError": "validation",
    "validate_observations": "validation",
    "validate_provider": "validation",
    "ObservationProvider": "protocols",
    "ObservationRevisionProvider": "protocols",
    "HistoricalObservationProvider": "protocols",
    "ObservationSeriesProvider": "protocols",
    "ObservationSnapshotProvider": "protocols",
    "PointInTimeObservationProvider": "protocols",
    "BulkObservationProvider": "protocols",
    "ProviderCapability": "protocols",
    "detect_provider_capabilities": "protocols",
    "validate_provider_protocol": "protocols",
    "MemoryObservationAdapter": "memory",
    "InMemoryObservationAdapter": "memory",
    "MappingObservationAdapter": "mapping",
    "parse_observation_record": "mapping",
    "CsvObservationAdapter": "csv",
    "JsonObservationAdapter": "json",
    "observations_to_json": "json",
    "export_observations_json": "json",
    "DataFrameObservationAdapter": "dataframe",
    "ArrowObservationAdapter": "arrow",
    "ParquetObservationAdapter": "parquet",
    "CustomObservationAdapter": "custom",
    "CompositeObservationAdapter": "composite",
    "SnapshotObservationAdapter": "snapshot",
    "HistoricalObservationAdapter": "historical",
    "ProviderAdapter": "provider_adapter",
    "CachingObservationAdapter": "caching_adapter",
    "NormalisingObservationAdapter": "normalising_adapter",
}
__all__ = tuple(_MODULES)


def __getattr__(name):
    if name not in _MODULES:
        raise AttributeError(name)
    value = getattr(import_module(f".{_MODULES[name]}", __name__), name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
