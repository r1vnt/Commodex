"""Enumerations for commodity benchmark observables (Section 9).

Re-exports Core contractual benchmark convention enums and adds observable-layer
sector, delivery-basis, discovery-basis, publication, and lifecycle vocabularies.
"""

from __future__ import annotations

from enum import StrEnum

from ....core.conventions.benchmarks.enums import (
    BenchmarkAssessmentType,
    BenchmarkAveragingMethod,
    CessationAction,
    CessationTrigger,
    CorrectionTreatment,
    FallbackAction,
    MethodologyType,
    ObservationStatus as CoreBenchmarkObservationStatus,
    PublicationTimingType,
    SubstitutionAdjustmentType,
    SubstitutionBasis,
)

__all__ = (
    # Re-exported Core benchmark convention enums
    "BenchmarkAssessmentType",
    "BenchmarkAveragingMethod",
    "CessationAction",
    "CessationTrigger",
    "CorrectionTreatment",
    "FallbackAction",
    "MethodologyType",
    "CoreBenchmarkObservationStatus",
    "PublicationTimingType",
    "SubstitutionAdjustmentType",
    "SubstitutionBasis",
    # Observable-layer benchmark enums
    "BenchmarkSector",
    "DeliveryBasis",
    "AssessmentDiscoveryBasis",
    "PublicationStatus",
    "BenchmarkLifecycleStatus",
)


class BenchmarkSector(StrEnum):
    """Commodity benchmark market coverage sectors (Section 9.3)."""

    CRUDE_OIL = "crude_oil"
    REFINED_PRODUCTS = "refined_products"
    NATURAL_GAS = "natural_gas"
    LNG = "lng"
    POWER = "power"
    COAL = "coal"
    METALS = "metals"
    AGRICULTURE = "agriculture"
    FERTILISERS = "fertilisers"
    CHEMICALS = "chemicals"
    FREIGHT = "freight"
    ENVIRONMENTAL = "environmental"
    CUSTOM = "custom"


class DeliveryBasis(StrEnum):
    """Contractual delivery or pricing basis represented by a benchmark assessment."""

    FOB = "fob"
    CIF = "cif"
    CFR = "cfr"
    DES = "des"
    DAP = "dap"
    DDP = "ddp"
    EXW = "exw"
    FCA = "fca"
    FAS = "fas"
    HUB = "hub"
    IN_TANK = "in_tank"
    IN_WAREHOUSE = "in_warehouse"
    PLANT = "plant"
    PORT = "port"
    VIRTUAL = "virtual"
    VOYAGE = "voyage"
    TIME_CHARTER = "time_charter"
    REGISTRY = "registry"
    CUSTOM = "custom"


class AssessmentDiscoveryBasis(StrEnum):
    """How an individual benchmark assessment value was formed."""

    TRANSACTION_BASED = "transaction_based"
    SURVEY_BASED = "survey_based"
    CALCULATED = "calculated"
    MARKET_ON_CLOSE = "market_on_close"
    EXCHANGE_SETTLEMENT = "exchange_settlement"
    AUCTION = "auction"
    HYBRID = "hybrid"
    CUSTOM = "custom"


class PublicationStatus(StrEnum):
    """Publication lifecycle state of a benchmark assessment release."""

    SCHEDULED = "scheduled"
    PUBLISHED = "published"
    DELAYED = "delayed"
    CORRECTED = "corrected"
    RESTATED = "restated"
    DISRUPTED = "disrupted"
    WITHDRAWN = "withdrawn"
    CESSATED = "cessated"


class BenchmarkLifecycleStatus(StrEnum):
    """Operational lifecycle state of a benchmark definition."""

    ACTIVE = "active"
    PROVISIONAL = "provisional"
    UNDER_CONSULTATION = "under_consultation"
    DISRUPTED = "disrupted"
    CESSATION_ANNOUNCED = "cessation_announced"
    DISCONTINUED = "discontinued"
