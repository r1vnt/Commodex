"""Environmental payoffs — carbon prices, allowances, offsets, spreads, emissions, certificates, compliance (Section 25)."""

from .allowance import AllowancePayoff
from .base import (
    BaseEnvironmentalPayoff,
    EnvironmentalSettlementMode,
    EnvironmentalUnitIdentity,
    ensure_environmental_fungibility,
    resolve_environmental_object,
)
from .carbon_price import CarbonPricePayoff
from .carbon_spread import CarbonSpreadPayoff
from .certificate_transfer import CertificateTransferPayoff
from .compliance_shortfall import ComplianceShortfallPayoff
from .eligibility_adjustment import EligibilityAdjustmentPayoff, ExternalEligibilityStatus
from .emissions_cost import CarbonLinkedSupplyPayoff, EmissionsCostPayoff, compute_emissions_cost
from .emissions_intensity import EmissionsIntensityPayoff
from .offset import CarbonOffsetPayoff
from .renewable_certificate import RenewableCertificatePayoff
from .renewable_fuel_credit import RenewableFuelCreditPayoff
from .retirement import RetirementActionKind, RetirementPayoff
from .sustainability_premium import QUALIFYING_SUSTAINABILITY_STATUSES, SustainabilityPremiumPayoff
from .validation import (
    EnvironmentalValidationIssue,
    EnvironmentalValidationReport,
    validate_environmental_payoff,
)

__all__ = (
    "EnvironmentalSettlementMode",
    "EnvironmentalUnitIdentity",
    "ensure_environmental_fungibility",
    "resolve_environmental_object",
    "BaseEnvironmentalPayoff",
    "AllowancePayoff",
    "CarbonOffsetPayoff",
    "CarbonPricePayoff",
    "CarbonSpreadPayoff",
    "compute_emissions_cost",
    "EmissionsCostPayoff",
    "CarbonLinkedSupplyPayoff",
    "EmissionsIntensityPayoff",
    "ComplianceShortfallPayoff",
    "RenewableCertificatePayoff",
    "RenewableFuelCreditPayoff",
    "CertificateTransferPayoff",
    "ExternalEligibilityStatus",
    "EligibilityAdjustmentPayoff",
    "RetirementActionKind",
    "RetirementPayoff",
    "QUALIFYING_SUSTAINABILITY_STATUSES",
    "SustainabilityPremiumPayoff",
    "EnvironmentalValidationIssue",
    "EnvironmentalValidationReport",
    "validate_environmental_payoff",
)
