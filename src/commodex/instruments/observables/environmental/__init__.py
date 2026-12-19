"""Environmental observables package (Section 25).

Provides immutable observations for CO2/CO2e emissions, emissions intensity,
externally supplied emissions factors (never hardcoded), carbon prices,
allowances, renewable generation, certificates, carbon credits, sustainability,
LCA emissions, carbon removals, verification, compliance, retirements, and surrenders.
"""

from __future__ import annotations

from .allowance_balance import (
    AllowanceBalanceObservation,
    AllowanceBalanceReconciliation,
    create_allowance_balance,
    reconcile_allowance_balance,
)
from .base import (
    BaseEnvironmentalObservable,
    EnvironmentalObservationRegistry,
    EnvironmentalProviderProtocol,
)
from .carbon_credit_issuance import (
    CarbonCreditIssuanceObservation,
    create_carbon_credit_issuance,
)
from .carbon_prices import CarbonPriceObservation, create_carbon_price_observation
from .carbon_removal import CarbonRemovalObservation, create_carbon_removal_observation
from .certificate_issuance import (
    CertificateIssuanceObservation,
    create_certificate_issuance,
)
from .compliance import (
    ComplianceObservation,
    CompliancePositionSummary,
    create_compliance_observation,
    evaluate_compliance_position,
)
from .emissions import (
    EmissionsObservation,
    compute_emissions_from_activity,
    convert_ghg_to_co2e,
    create_emissions_observation,
)
from .emissions_factor import (
    EmissionsFactorObservation,
    EmissionsFactorRegistry,
    create_emissions_factor_observation,
)
from .emissions_intensity import (
    EmissionsIntensityObservation,
    compute_emissions_intensity,
    create_emissions_intensity_observation,
)
from .lifecycle_emissions import (
    LifecycleEmissionsObservation,
    LifecycleStageEmissions,
    create_lifecycle_emissions_observation,
    sum_lifecycle_stages,
)
from .renewable_generation import (
    RenewableEnergySource,
    RenewableGenerationObservation,
    create_renewable_generation_observation,
)
from .retirement import RetirementObservation, create_retirement_observation
from .surrender import SurrenderObservation, create_surrender_observation
from .sustainability import SustainabilityObservation, create_sustainability_observation
from .types import (
    CarbonCreditCategory,
    CertificateKind,
    ChainOfCustodyModel,
    ComplianceStatus,
    EmissionsScope,
    EnvironmentalCategory,
    EnvironmentalMeasurementContext,
    EnvironmentalObservation,
    GreenhouseGasType,
    GwpBasis,
    LifecycleBoundary,
    RemovalMethod,
    SustainabilityStatus,
    VerificationStatus,
)
from .validation import (
    VERIFIED_STATUSES,
    EnvironmentalValidationIssue,
    EnvironmentalValidationResult,
    validate_certificate_against_generation,
    validate_emissions_factor,
    validate_emissions_observation,
    validate_lifecycle_stage_balance,
)
from .verification import VerificationObservation, create_verification_observation

__all__ = (
    # types & base
    "GreenhouseGasType",
    "EmissionsScope",
    "GwpBasis",
    "VerificationStatus",
    "EnvironmentalCategory",
    "CertificateKind",
    "CarbonCreditCategory",
    "RemovalMethod",
    "SustainabilityStatus",
    "ChainOfCustodyModel",
    "ComplianceStatus",
    "LifecycleBoundary",
    "EnvironmentalMeasurementContext",
    "EnvironmentalObservation",
    "BaseEnvironmentalObservable",
    "EnvironmentalProviderProtocol",
    "EnvironmentalObservationRegistry",
    # emissions, intensity, factors
    "EmissionsObservation",
    "create_emissions_observation",
    "compute_emissions_from_activity",
    "convert_ghg_to_co2e",
    "EmissionsIntensityObservation",
    "create_emissions_intensity_observation",
    "compute_emissions_intensity",
    "EmissionsFactorObservation",
    "EmissionsFactorRegistry",
    "create_emissions_factor_observation",
    # prices, allowances, generation, issuance
    "CarbonPriceObservation",
    "create_carbon_price_observation",
    "AllowanceBalanceObservation",
    "AllowanceBalanceReconciliation",
    "create_allowance_balance",
    "reconcile_allowance_balance",
    "RenewableEnergySource",
    "RenewableGenerationObservation",
    "create_renewable_generation_observation",
    "CertificateIssuanceObservation",
    "create_certificate_issuance",
    "CarbonCreditIssuanceObservation",
    "create_carbon_credit_issuance",
    # sustainability, LCA, removal, verification, compliance, retirement, surrender
    "SustainabilityObservation",
    "create_sustainability_observation",
    "LifecycleStageEmissions",
    "LifecycleEmissionsObservation",
    "create_lifecycle_emissions_observation",
    "sum_lifecycle_stages",
    "CarbonRemovalObservation",
    "create_carbon_removal_observation",
    "VerificationObservation",
    "create_verification_observation",
    "ComplianceObservation",
    "CompliancePositionSummary",
    "create_compliance_observation",
    "evaluate_compliance_position",
    "RetirementObservation",
    "create_retirement_observation",
    "SurrenderObservation",
    "create_surrender_observation",
    # validation
    "VERIFIED_STATUSES",
    "EnvironmentalValidationIssue",
    "EnvironmentalValidationResult",
    "validate_emissions_observation",
    "validate_emissions_factor",
    "validate_certificate_against_generation",
    "validate_lifecycle_stage_balance",
)
