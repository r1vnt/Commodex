"""Public external specification provider adapters and capability protocols."""

from .base import (
    AdapterError,
    BaseSpecificationAdapter,
    DeliveryLocationProvider,
    GradeCatalogProvider,
    InstrumentCatalogProvider,
    InstrumentSpecification,
    ProductCatalogProvider,
    ProviderCategory,
    RegulatoryMetadataProvider,
    SpecificationNotFoundError,
    SpecificationProvider,
    parse_specification_record,
)
from .composite import CompositeSpecificationAdapter
from .csv import CsvSpecificationAdapter
from .custom import CustomSpecificationAdapter
from .json import JsonSpecificationAdapter, export_specifications_json
from .mapping import MappingSpecificationAdapter
from .memory import MemorySpecificationAdapter
from .snapshot import SnapshotSpecificationAdapter

__all__ = [
    "AdapterError",
    "BaseSpecificationAdapter",
    "CompositeSpecificationAdapter",
    "CsvSpecificationAdapter",
    "CustomSpecificationAdapter",
    "DeliveryLocationProvider",
    "GradeCatalogProvider",
    "InstrumentCatalogProvider",
    "InstrumentSpecification",
    "JsonSpecificationAdapter",
    "MappingSpecificationAdapter",
    "MemorySpecificationAdapter",
    "ProductCatalogProvider",
    "ProviderCategory",
    "RegulatoryMetadataProvider",
    "SnapshotSpecificationAdapter",
    "SpecificationNotFoundError",
    "SpecificationProvider",
    "export_specifications_json",
    "parse_specification_record",
]
