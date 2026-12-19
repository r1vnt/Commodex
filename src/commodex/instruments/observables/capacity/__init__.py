"""Infrastructure capacity observables package (Section 21).

Covers technical, available, booked, reserved, nominated, confirmed, utilised,
remaining, restricted, derated, and outage capacity across pipelines, transmission,
generation, storage, terminals, and processing assets while strictly distinguishing
capacity stock measures from throughput-rate measures.
"""

from __future__ import annotations

from .available import compute_effective_available_capacity, create_available_capacity
from .booked import create_booked_capacity
from .derating import create_derated_capacity
from .generation import create_generation_capacity
from .nominated import create_confirmed_capacity, create_nominated_capacity
from .outage import create_outage_capacity
from .pipeline import create_pipeline_capacity
from .processing import create_processing_capacity
from .remaining import compute_remaining_capacity, create_remaining_capacity
from .reserved import create_reserved_capacity
from .restrictions import create_restricted_capacity
from .storage import create_storage_rate_capacity, create_storage_stock_capacity
from .technical import create_technical_capacity
from .terminal import create_terminal_capacity
from .transmission import create_transmission_capacity
from .types import (
    CapacityAssetKind,
    CapacityCategory,
    CapacityDimensionKind,
    CapacityFirmness,
    CapacityObservation,
    OutageKind,
)
from .utilised import compute_utilisation_ratio, create_utilised_capacity
from .validation import (
    CapacityValidationIssue,
    CapacityValidationResult,
    ensure_matching_capacity_dimension,
    validate_capacity_against_technical,
    validate_capacity_observation,
)

__all__ = (
    # Core types & enums
    "CapacityCategory",
    "CapacityDimensionKind",
    "CapacityAssetKind",
    "CapacityFirmness",
    "OutageKind",
    "CapacityObservation",
    "CapacityValidationIssue",
    "CapacityValidationResult",
    # Stage constructors (Section 21.1)
    "create_technical_capacity",
    "create_available_capacity",
    "compute_effective_available_capacity",
    "create_booked_capacity",
    "create_reserved_capacity",
    "create_nominated_capacity",
    "create_confirmed_capacity",
    "create_utilised_capacity",
    "compute_utilisation_ratio",
    "create_remaining_capacity",
    "compute_remaining_capacity",
    "create_outage_capacity",
    "create_derated_capacity",
    "create_restricted_capacity",
    # Asset-domain constructors
    "create_pipeline_capacity",
    "create_transmission_capacity",
    "create_generation_capacity",
    "create_storage_stock_capacity",
    "create_storage_rate_capacity",
    "create_terminal_capacity",
    "create_processing_capacity",
    # Validation & dimension guards
    "ensure_matching_capacity_dimension",
    "validate_capacity_observation",
    "validate_capacity_against_technical",
)
