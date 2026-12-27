"""Extensible independent classification enumerations for Commodex instruments (Section 4).

Design principles:
- Reuses canonical enumerations from :mod:`commodex.instruments.specifications.enums`
  and :mod:`commodex.core.conventions.trade.enums` directly where their member sets
  already match, and defines value-compatible ``StrEnum`` supersets where Base
  instruments extend the taxonomy (e.g. ``InstrumentType``, ``UnderlyingType``,
  ``QuantityType``, ``PriceType``) without mutating frozen Specifications contracts.
- Keeps commodity sector, instrument family (:class:`InstrumentType`), economic
  structure, contract structure, market/clearing venue, and settlement method
  strictly orthogonal. A natural gas future, carbon future, and copper future all
  share ``InstrumentType.FUTURE`` while carrying independent commodity and
  settlement classifications.
"""

from __future__ import annotations

from enum import StrEnum

from ...core.conventions.trade.enums import (
    CashFlowDirection,
    PhysicalDirection,
    PositionDirection,
    TradeDirection,
)
from ..specifications.enums import (
    CommoditySector,
    MarketType,
    SettlementType,
)

__all__ = (
    "FixingStage",
    # Section 4.1 — Instrument family (strict StrEnum superset of Specifications InstrumentType)
    "InstrumentType",
    # Orthogonal dimensions reused directly from Specifications & Core Trade Conventions
    "MarketType",
    "CommoditySector",
    "SettlementType",
    "TradeDirection",
    "PositionDirection",
    "CashFlowDirection",
    "PhysicalDirection",
    # Value-compatible StrEnum supersets extending Specifications enums
    "UnderlyingType",
    "QuantityType",
    "PriceType",
    # Section 4.2 — Base instrument classification enumerations
    "EconomicStructure",
    "ContractStructure",
    "ClearingType",
    "LegRole",
    "DependencyType",
    "ReferencePolicy",
    "InstrumentSource",
    "VerificationStatus",
    "ValidationMode",
    "ValidationLevel",
    "ObservationStatus",
    "ObligationType",
    # Capability & diagnostic severity enums
    "InstrumentCapability",
    "ValidationSeverity",
)


class InstrumentType(StrEnum):
    """Canonical instrument families (value-compatible superset of Specifications InstrumentType)."""

    SPOT = "spot"
    FORWARD = "forward"
    FUTURE = "future"
    SWAP = "swap"
    OPTION = "option"
    SPREAD = "spread"
    BASKET = "basket"
    INDEX_LINKED = "index_linked"
    PHYSICAL = "physical"
    STORAGE = "storage"
    CAPACITY = "capacity"
    TRANSPORTATION = "transportation"
    ENTITLEMENT = "entitlement"
    STRUCTURED = "structured"
    FINANCING = "financing"
    INSURANCE = "insurance"
    HYBRID = "hybrid"
    CUSTOM = "custom"


class UnderlyingType(StrEnum):
    """Underlying reference categories (value-compatible superset of Specifications UnderlyingType)."""

    COMMODITY = "commodity"
    SPOT = "spot"
    FUTURE = "future"
    FORWARD = "forward"
    SWAP = "swap"
    OPTION = "option"
    INDEX = "index"
    BENCHMARK = "benchmark"
    BASKET = "basket"
    SPREAD = "spread"
    OBSERVATION = "observation"
    ENTITLEMENT = "entitlement"
    GRADE = "grade"
    COMMODITY_LOCATION = "commodity_location"
    FUTURES_PRODUCT = "futures_product"
    RATIO = "ratio"
    FREIGHT_INDEX = "freight_index"
    WEATHER_INDEX = "weather_index"
    WEATHER_OBSERVATION = "weather_observation"
    PHYSICAL_SERVICE = "physical_service"
    CAPACITY = "capacity"
    INTEREST_RATE = "interest_rate"
    FX_RATE = "fx_rate"
    CUSTOM_OBSERVABLE = "custom_observable"
    EXTERNAL = "external"
    SPECIFICATION = "specification"


class QuantityType(StrEnum):
    """Contractual quantity behaviour (value-compatible superset of Specifications QuantityType)."""

    FIXED = "fixed"
    RATE_BASED = "rate_based"
    PROFILED = "profiled"
    VARIABLE = "variable"
    FORMULA_BASED = "formula_based"
    INDEX_MULTIPLIER = "index_multiplier"


class PriceType(StrEnum):
    """Contractual price determination structure (value-compatible superset of Specifications PriceType)."""

    FIXED = "fixed"
    FLOATING = "floating"
    INDEXED = "indexed"
    INDEX_LINKED = "index_linked"
    FORMULA = "formula"
    DIFFERENTIAL = "differential"
    CONDITIONAL = "conditional"


class EconomicStructure(StrEnum):
    """Contractual payoff/exposure linearity and path-dependence axis."""

    LINEAR = "linear"
    NON_LINEAR = "non_linear"
    CONDITIONAL = "conditional"
    PATH_DEPENDENT = "path_dependent"


class ContractStructure(StrEnum):
    """Structural leg/component composition axis."""

    SINGLE_LEG = "single_leg"
    MULTI_LEG = "multi_leg"
    COMPOSITE = "composite"


class ClearingType(StrEnum):
    """Clearing arrangement for the instrument or contract."""

    CENTRALLY_CLEARED = "centrally_cleared"
    BILATERAL = "bilateral"
    NOT_APPLICABLE = "not_applicable"


class LegRole(StrEnum):
    """Economic role played by an individual leg inside an instrument."""

    FIXED = "fixed"
    FLOATING = "floating"
    PREMIUM = "premium"
    PHYSICAL = "physical"
    FINANCING = "financing"
    FEE = "fee"
    CONTINGENT = "contingent"


class DependencyType(StrEnum):
    """Category of upstream dependency declared by an instrument (Section 19.1)."""

    INSTRUMENT = "instrument"
    SPECIFICATION = "specification"
    CALENDAR = "calendar"
    CONVENTION = "convention"
    BENCHMARK = "benchmark"
    FX = "fx"
    QUALITY = "quality"
    LOCATION = "location"
    OBSERVATION = "observation"
    PAYOFF = "payoff"
    LIFECYCLE = "lifecycle"
    UNDERLYING = "underlying"
    COMPONENT_INSTRUMENT = "component_instrument"


class ReferencePolicy(StrEnum):
    """Policy governing how versioned external references are resolved (Section 9.2)."""

    PINNED = "pinned"
    EFFECTIVE_DATED = "effective_dated"
    POINT_IN_TIME = "point_in_time"
    LATEST_COMPATIBLE = "latest_compatible"
    DYNAMIC = "dynamic"


class InstrumentSource(StrEnum):
    """Origin/provenance classification of an instrument definition."""

    USER_DEFINED = "user_defined"
    EXTERNAL_PROVIDER = "external_provider"
    SYNTHETIC = "synthetic"
    BUILTIN = "builtin"


class VerificationStatus(StrEnum):
    """Provenance claims for a definition, independent of contractual validity."""

    UNKNOWN = "unknown"
    SYNTHETIC = "synthetic"
    USER_DEFINED = "user_defined"
    EXTERNALLY_SUPPLIED = "externally_supplied"
    INDEPENDENTLY_VERIFIED = "independently_verified"


class ValidationLevel(StrEnum):
    """Instrument checks, independent of the existing resolution modes."""

    STRUCTURAL = "structural"
    REFERENTIAL = "referential"
    DIMENSIONAL = "dimensional"
    TEMPORAL = "temporal"
    ECONOMIC = "economic"
    LIFECYCLE = "lifecycle"
    CAPABILITY = "capability"
    COMPOSITION = "composition"
    CONTEXTUAL = "contextual"
    COMPLETE = "complete"


class ValidationMode(StrEnum):
    """Depth/scope of validation performed against an instrument definition."""

    STRUCTURAL = "structural"
    CONTEXTUAL = "contextual"
    COMPLETE = "complete"


class ObservationStatus(StrEnum):
    """Availability/revision status of a required contractual observation."""

    REQUIRED = "required"
    AVAILABLE = "available"
    MISSING = "missing"
    CORRECTED = "corrected"


class ObligationType(StrEnum):
    """Nature of a contractual obligation generated or referenced by an instrument."""

    CASH = "cash"
    PHYSICAL = "physical"
    ENTITLEMENT = "entitlement"
    SERVICE = "service"
    DOCUMENTARY = "documentary"


class InstrumentCapability(StrEnum):
    """Declarative capability and category markers for commodity instruments (Sections 2.1 & 7.1)."""

    # Category & structural markers (Section 2.1)
    FINANCIAL = "financial"
    PHYSICAL = "physical"
    DERIVATIVE = "derivative"
    LINEAR = "linear"
    NON_LINEAR = "non_linear"
    SINGLE_LEG = "single_leg"
    MULTI_LEG = "multi_leg"
    COMPOSITE = "composite"
    CONTINGENT = "contingent"
    ENTITLEMENT = "entitlement"
    SERVICE = "service"
    CUSTOM = "custom"
    SETTLEABLE = "settleable"
    DELIVERABLE = "deliverable"
    OBSERVABLE = "observable"
    CASHFLOW_GENERATING = "cashflow_generating"
    PAYOFF_BEARING = "payoff_bearing"
    EXTERNALLY_DEFINED = "externally_defined"

    # Section 7.1 capability catalogue (27 structural capabilities)
    HAS_UNDERLYING = "has_underlying"
    HAS_EXPIRY = "has_expiry"
    HAS_MATURITY = "has_maturity"
    HAS_DELIVERY_PERIOD = "has_delivery_period"
    HAS_FIXED_QUANTITY = "has_fixed_quantity"
    HAS_VARIABLE_QUANTITY = "has_variable_quantity"
    HAS_MULTIPLE_LEGS = "has_multiple_legs"
    HAS_PREMIUM = "has_premium"
    HAS_STRIKE = "has_strike"
    HAS_FIXINGS = "has_fixings"
    HAS_CASHFLOWS = "has_cashflows"
    HAS_PHYSICAL_OBLIGATIONS = "has_physical_obligations"
    CASH_SETTLEABLE = "cash_settleable"
    PHYSICALLY_SETTLEABLE = "physically_settleable"
    EXERCISABLE = "exercisable"
    ASSIGNABLE = "assignable"
    PARTIALLY_EXERCISABLE = "partially_exercisable"
    PATH_DEPENDENT = "path_dependent"
    PROVISIONALLY_PRICED = "provisionally_priced"
    AMENDABLE = "amendable"
    CALLABLE = "callable"
    EXTENDIBLE = "extendible"
    TRANSFERABLE = "transferable"
    NETTABLE = "nettable"
    ROLLABLE = "rollable"
    REBALANCEABLE = "rebalanceable"
    MARGINED = "margined"


class ValidationSeverity(StrEnum):
    """Severity level for instrument validation diagnostics."""

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class FixingStage(StrEnum):
    """How far a price has fixed, shared by every family's fixing exposure.

    Futures and swaps report unfixed quantity in these stages, so a portfolio
    can combine average-price futures with swaps.
    """

    BEFORE_AVERAGING = "before_averaging"  # an average price with no fixing day reached yet
    AVERAGING = "averaging"  # some fixings published, some outstanding
    AWAITING_FINAL = "awaiting_final"  # every fixing published (or none applies), final price not yet final
    FINAL = "final"  # the final price is determined
