"""Commodity production observables package (Section 19).

Strictly separates actual observed production, forecast production, available
production, curtailed output, and maximum theoretical capacity across electricity
generation, oil/gas/mining extraction, refining, processing, agricultural yields,
feedstock consumption, efficiency, heat rates, and technical losses.
"""

from __future__ import annotations

from .agricultural_yield import create_agricultural_yield
from .availability import compute_availability_factor, create_available_production
from .base import (
    BaseProductionObservable,
    ProductionObservationRegistry,
    ProductionProviderProtocol,
    compute_production_shortfall,
    ensure_actual_production,
)
from .consumption import create_feedstock_consumption
from .curtailment import compute_deemed_generation, create_curtailment_observation
from .efficiency import compute_conversion_efficiency, create_efficiency_observation
from .extraction import create_gas_production, create_mining_output, create_oil_production
from .forecast import create_production_forecast
from .generation import create_electricity_generation, create_generation_capacity
from .heat_rate import (
    create_heat_rate_observation,
    heat_rate_to_thermal_efficiency,
    thermal_efficiency_to_heat_rate,
)
from .losses import compute_loss_fraction, create_production_loss
from .plant_output import create_nameplate_capacity, create_plant_output
from .processing import create_processing_output
from .production_rate import create_production_rate
from .production_volume import create_production_volume
from .refining import compute_refinery_yield, create_refinery_output
from .types import (
    CurtailmentReason,
    EfficiencyObservation,
    HeatRateObservation,
    ProductionBasisKind,
    ProductionCategory,
    ProductionLossObservation,
    ProductionMeasurementKind,
    ProductionObservation,
    ProductionShortfallObservation,
)
from .validation import (
    ProductionValidationIssue,
    ProductionValidationResult,
    validate_actual_against_capacity,
    validate_production_observation,
)

__all__ = (
    # Core types & enums
    "ProductionCategory",
    "ProductionBasisKind",
    "ProductionMeasurementKind",
    "CurtailmentReason",
    "ProductionObservation",
    "ProductionShortfallObservation",
    "EfficiencyObservation",
    "HeatRateObservation",
    "ProductionLossObservation",
    "ProductionValidationIssue",
    "ProductionValidationResult",
    # External provider socket, registry & guards
    "BaseProductionObservable",
    "ProductionProviderProtocol",
    "ProductionObservationRegistry",
    "ensure_actual_production",
    "compute_production_shortfall",
    # Production constructors (Section 19.1)
    "create_electricity_generation",
    "create_generation_capacity",
    "create_oil_production",
    "create_gas_production",
    "create_mining_output",
    "create_refinery_output",
    "compute_refinery_yield",
    "create_processing_output",
    "create_agricultural_yield",
    "create_plant_output",
    "create_nameplate_capacity",
    "create_production_rate",
    "create_production_volume",
    "create_feedstock_consumption",
    "create_curtailment_observation",
    "compute_deemed_generation",
    "create_available_production",
    "compute_availability_factor",
    "create_efficiency_observation",
    "compute_conversion_efficiency",
    "create_heat_rate_observation",
    "heat_rate_to_thermal_efficiency",
    "thermal_efficiency_to_heat_rate",
    "create_production_loss",
    "compute_loss_fraction",
    "create_production_forecast",
    # Validation
    "validate_production_observation",
    "validate_actual_against_capacity",
)
