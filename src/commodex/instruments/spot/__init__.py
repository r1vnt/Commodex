"""Immutable spot contracts, products and executions."""

from .base import SpotInstrument, SpotProduct, SpotTrade
from .classification import SpotClassification, classify_spot
from .context import SpotContext
from .contracts import SpotContract
from .quantities import MeasurementPolicy, PayableQuantityRule, QuantityObservation, QuantityStage, SpotTolerance
from .pricing import PriceFixing, PriceStatus, SpotPricingMethod, SpotPricingResult, resolve_spot_price
from .conventions import PaymentRule, PricingRule, SpotConvention, SpotConventions, TradingCutoff, select_spot_convention
from .delivery import DeliveryRule, SpotDates
from .resolution import (
    SpotDateResolution, SpotRequirement, SpotResolutionEngine, SpotResolutionResult, SpotResolutionStatus,
    SpotResolver, resolve_spot, resolve_spot_dates,
)
from .dependencies import SpotDependencies
from .factory import SpotFactory
from .registry import (
    DuplicatePolicy, DuplicateSpotEntryError, SpotEntryKind, SpotFamily, SpotRegistry, SpotRegistryEntry,
)
from .results import (
    ResolvedSpotInstrument, SpotDeliveryResult, SpotDiagnostic, SpotQuantityResult, SpotSettlementResult,
)
from .enums import (
    CommoditySector, DeliveryMechanism, DeliveryTiming, ExecutionMethod, MarketType, PaymentMethod,
    PriceType, QuantityBasis, SettlementMethod, SpotContractType, TradeDirection,
)
from .exceptions import MissingSpotInputError, SpotError, SpotResolutionError, SpotValidationError
from .identifiers import InstrumentId, SpotContractId, SpotProductId, SpotTradeId
from .metadata import SpotMetadata
from .exceptions import (
    SpotInstrumentError,
    SpotSerialisationError,
    InvalidSpotContractError,
    InvalidPricingTermsError,
    InvalidQuantityTermsError,
    InvalidDeliveryTermsError,
    InvalidSettlementTermsError,
    DuplicateSpotRegistrationError,
    QuantityToleranceError,
    IncompatibleCommodityGradeError,
    InvalidDeliveryWindowError,
    ConflictingDeliveryRecordError,
    InvalidTransferReferenceError,
    UnsupportedSpotCommodityError,
    UnsupportedSpotConventionError,
    MissingSpotSpecificationError,
    MissingSpotBenchmarkError,
    MissingDeliveryRecordError,
    MissingMeasurementError,
    MissingInspectionError,
    UnresolvedSpotInstrumentError,
)
from .batch import SpotBatchItem, SpotRequest, iter_resolve_spots, resolve_spots
from .normalisation import normalise_spot
from .fingerprinting import fingerprint_spot, fingerprint_calculation
from .validation import SpotValidationReport, validate_spot, validate_specification
from .versioning import SpotContractHistory
from .protocols import (
    AcceptanceProvider, AuctionResultProvider, DeliveryRecordProvider, InspectionProvider,
    MeasurementProvider, NominationProvider, RegistryTransferProvider, SpotConventionProvider,
    SpotInputProvider, SpotInstrumentProtocol, SpotPricingProtocol, SpotProductProtocol,
    SpotTradeProvider, TenderResultProvider, WarehouseTransferProvider,
)
from .references import (
    BenchmarkReference, CalendarReference, CommodityReference, ConventionReference, GradeReference,
    LocationReference, MarketReference, ObligationReference, PartyReference, SpecificationReference,
)
from .requirements import SpotRequirements
from .terms import QuantityTerms, SpotDeliveryTerms, SpotPaymentTerms, SpotPricingTerms, SpotSettlementTerms

__all__ = [
    "SpotBatchItem", "SpotRequest", "iter_resolve_spots", "resolve_spots", "normalise_spot",
    "fingerprint_spot", "fingerprint_calculation", "SpotValidationReport", "validate_spot",
    "validate_specification", "SpotContractHistory",
    "SpotInstrumentError",
    "SpotSerialisationError",
    "InvalidSpotContractError",
    "InvalidPricingTermsError",
    "InvalidQuantityTermsError",
    "InvalidDeliveryTermsError",
    "InvalidSettlementTermsError",
    "DuplicateSpotRegistrationError",
    "QuantityToleranceError",
    "IncompatibleCommodityGradeError",
    "InvalidDeliveryWindowError",
    "ConflictingDeliveryRecordError",
    "InvalidTransferReferenceError",
    "UnsupportedSpotCommodityError",
    "UnsupportedSpotConventionError",
    "MissingSpotSpecificationError",
    "MissingSpotBenchmarkError",
    "MissingDeliveryRecordError",
    "MissingMeasurementError",
    "MissingInspectionError",
    "UnresolvedSpotInstrumentError",
    "SpotFactory", "SpotRegistry", "SpotEntryKind", "SpotFamily", "SpotRegistryEntry",
    "DuplicatePolicy", "DuplicateSpotEntryError",
    "ResolvedSpotInstrument", "SpotDeliveryResult", "SpotDiagnostic", "SpotQuantityResult", "SpotSettlementResult",
    "SpotProductProtocol", "SpotPricingProtocol", "SpotConventionProvider",
    "DeliveryRecordProvider", "NominationProvider", "MeasurementProvider", "InspectionProvider",
    "AcceptanceProvider", "RegistryTransferProvider", "WarehouseTransferProvider",
    "AuctionResultProvider", "TenderResultProvider",
    "SpotResolutionEngine", "SpotResolutionResult", "SpotResolutionStatus", "SpotResolver", "SpotRequirement",
    "resolve_spot",
    "MeasurementPolicy", "PayableQuantityRule", "QuantityObservation", "QuantityStage", "SpotTolerance",
    "PriceFixing", "PriceStatus", "SpotPricingMethod", "SpotPricingResult", "resolve_spot_price",
    "SpotContract",
    "PaymentRule", "PricingRule", "SpotConvention", "TradingCutoff", "select_spot_convention",
    "DeliveryRule", "SpotDates", "SpotDateResolution", "resolve_spot_dates",
    "SpotInstrument", "SpotProduct", "SpotTrade", "SpotClassification", "classify_spot", "SpotContext",
    "SpotConventions", "SpotDependencies", "CommoditySector", "DeliveryMechanism", "DeliveryTiming",
    "ExecutionMethod", "MarketType", "PaymentMethod", "PriceType", "QuantityBasis", "SettlementMethod",
    "SpotContractType", "TradeDirection", "MissingSpotInputError", "SpotError", "SpotResolutionError",
    "SpotValidationError", "InstrumentId", "SpotContractId", "SpotProductId", "SpotTradeId", "SpotMetadata",
    "SpotInputProvider", "SpotInstrumentProtocol", "SpotTradeProvider", "BenchmarkReference",
    "CalendarReference", "CommodityReference", "ConventionReference", "GradeReference", "LocationReference",
    "MarketReference", "ObligationReference", "PartyReference", "SpecificationReference", "SpotRequirements",
    "QuantityTerms", "SpotDeliveryTerms", "SpotPaymentTerms", "SpotPricingTerms", "SpotSettlementTerms",
]
