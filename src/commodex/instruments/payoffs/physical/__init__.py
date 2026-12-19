"""Physical commodity payoffs — multi-element delivery, pricing, quality, provisional/final, flex, and services (Section 18)."""

from .accepted_quantity import AcceptedQuantityPayoff
from .base import (
    BasePhysicalPayoff,
    PhysicalAdjustmentSpec,
    PhysicalElementKind,
    PhysicalPayoffElement,
    PhysicalPayoffOutcome,
    PhysicalSide,
)
from .benchmark_plus_differential import BenchmarkPlusDifferentialPayoff
from .carry_forward import CarryForwardPhysicalPayoff
from .deliver_or_pay import DeliverOrPayPayoff
from .delivered_quantity import DeliveredQuantityPayoff
from .energy_adjusted import EnergyAdjustedPhysicalPayoff
from .entitlement_transfer import EntitlementTransferPayoff
from .excess_delivery import ExcessDeliveryPayoff
from .final import FinalPhysicalPayoff
from .fixed_price import FixedPricePhysicalPayoff
from .floating_price import FloatingPricePhysicalPayoff
from .formula_price import FormulaPricePhysicalPayoff
from .location_adjusted import LocationAdjustedPhysicalPayoff
from .make_up import MakeUpPhysicalPayoff
from .moisture_adjusted import MoistureAdjustedPhysicalPayoff
from .payable_content import PayableContentPhysicalPayoff
from .penalties import PhysicalPenaltyKind, PhysicalPenaltyPayoff
from .provisional import ProvisionalPhysicalPayoff, ProvisionalSettlementEntry
from .purchase import PhysicalPurchasePayoff
from .quality_adjusted import QualityAdjustedInvoicePayoff, QualityAttributeRuleBinding
from .sale import PhysicalSalePayoff
from .service_delivery import ServiceDeliveryPayoff
from .shortfall import ShortfallPayoff
from .substitution import PhysicalSubstitutionPayoff, SubstituteOptionSpec
from .take_or_pay import TakeOrPayPayoff
from .true_up import TrueUpOutcome, TrueUpPhysicalPayoff
from .validation import (
    PhysicalValidationIssue,
    PhysicalValidationReport,
    validate_physical_payoff,
)

__all__ = (
    "PhysicalSide",
    "PhysicalElementKind",
    "PhysicalAdjustmentSpec",
    "PhysicalPayoffElement",
    "PhysicalPayoffOutcome",
    "BasePhysicalPayoff",
    "PhysicalPurchasePayoff",
    "PhysicalSalePayoff",
    "FixedPricePhysicalPayoff",
    "FloatingPricePhysicalPayoff",
    "FormulaPricePhysicalPayoff",
    "BenchmarkPlusDifferentialPayoff",
    "DeliveredQuantityPayoff",
    "AcceptedQuantityPayoff",
    "QualityAttributeRuleBinding",
    "QualityAdjustedInvoicePayoff",
    "LocationAdjustedPhysicalPayoff",
    "MoistureAdjustedPhysicalPayoff",
    "EnergyAdjustedPhysicalPayoff",
    "PayableContentPhysicalPayoff",
    "ProvisionalSettlementEntry",
    "ProvisionalPhysicalPayoff",
    "FinalPhysicalPayoff",
    "TrueUpOutcome",
    "TrueUpPhysicalPayoff",
    "ExcessDeliveryPayoff",
    "ShortfallPayoff",
    "TakeOrPayPayoff",
    "DeliverOrPayPayoff",
    "MakeUpPhysicalPayoff",
    "CarryForwardPhysicalPayoff",
    "SubstituteOptionSpec",
    "PhysicalSubstitutionPayoff",
    "PhysicalPenaltyKind",
    "PhysicalPenaltyPayoff",
    "EntitlementTransferPayoff",
    "ServiceDeliveryPayoff",
    "PhysicalValidationIssue",
    "PhysicalValidationReport",
    "validate_physical_payoff",
)
