"""Commodity, freight, weather, inflation, volatility, and macro index observables (Section 10).

Strictly distinguishes externally supplied provider-observed index levels from
internally calculated or rebased indices, and prevents silent reconstruction of
external indices from constituent observations.
"""

from __future__ import annotations

from .base import (
    BaseIndexObservable,
    IndexDefinitionProviderProtocol,
    IndexDefinitionRegistry,
)
from .commodity_index import create_commodity_index_observation
from .constituents import (
    calculate_internal_weighted_index,
    constituent_weight_map,
    create_constituent_schedule,
)
from .economic_index import create_economic_index_observation
from .excess_return import create_excess_return_index_observation
from .freight_index import create_freight_index_observation
from .index_level import (
    create_index_level,
    create_internally_calculated_index_level,
    create_provider_observed_index_level,
    ensure_provider_observed_index,
)
from .index_return import compute_index_return, compute_period_returns
from .inflation_index import create_inflation_index_observation
from .methodology import (
    create_index_methodology,
    index_methodology_changed,
    is_index_methodology_effective,
)
from .price_index import create_price_index_observation
from .production_index import create_production_index_observation
from .rebasing import rebase_index_level, rebase_index_series
from .sector_index import create_sector_index_observation
from .total_return import create_total_return_index_observation
from .types import (
    IndexCategory,
    IndexConstituent,
    IndexConstituentSchedule,
    IndexCurrencyTreatment,
    IndexDefinition,
    IndexMethodology,
    IndexObservation,
    IndexOriginKind,
    IndexReturnObservation,
    IndexReturnType,
    IndexRevisionInfo,
    IndexWeightingMethod,
    RebasedIndexObservation,
)
from .validation import (
    IndexValidationIssue,
    IndexValidationResult,
    validate_constituent_schedule,
    validate_index_definition,
    validate_index_observation,
)
from .volatility_index import create_volatility_index_observation
from .weather_index import create_weather_index_observation

__all__ = (
    # Enums & types
    "IndexCategory",
    "IndexReturnType",
    "IndexCurrencyTreatment",
    "IndexOriginKind",
    "IndexWeightingMethod",
    "IndexRevisionInfo",
    "IndexMethodology",
    "IndexConstituent",
    "IndexConstituentSchedule",
    "IndexDefinition",
    "IndexObservation",
    "IndexReturnObservation",
    "RebasedIndexObservation",
    "IndexValidationIssue",
    "IndexValidationResult",
    # Base & external registry socket
    "BaseIndexObservable",
    "IndexDefinitionProviderProtocol",
    "IndexDefinitionRegistry",
    # Methodology & constituents
    "create_index_methodology",
    "is_index_methodology_effective",
    "index_methodology_changed",
    "create_constituent_schedule",
    "constituent_weight_map",
    "calculate_internal_weighted_index",
    # Index level & category constructors
    "create_index_level",
    "create_provider_observed_index_level",
    "create_internally_calculated_index_level",
    "ensure_provider_observed_index",
    "create_price_index_observation",
    "create_commodity_index_observation",
    "create_excess_return_index_observation",
    "create_total_return_index_observation",
    "create_sector_index_observation",
    "create_freight_index_observation",
    "create_weather_index_observation",
    "create_economic_index_observation",
    "create_volatility_index_observation",
    "create_production_index_observation",
    "create_inflation_index_observation",
    # Returns, rebasing & validation
    "compute_index_return",
    "compute_period_returns",
    "rebase_index_level",
    "rebase_index_series",
    "validate_index_definition",
    "validate_index_observation",
    "validate_constituent_schedule",
)
