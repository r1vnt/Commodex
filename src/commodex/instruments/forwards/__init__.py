"""Immutable forward commitments and third-party integration interfaces."""

from .base import ForwardInstrument, ForwardPosition, ForwardProduct, ForwardStrip, ForwardTrade, ResolvedForward
from .classification import ForwardClassification, classify_forward
from .context import ForwardContext
from .contracts import ContractDetermination, ForwardContract, ForwardPackage
from .conventions import ForwardConventions
from .dependencies import forward_dependency_graph
from .enums import (
    ClearingMethod, ForwardContractType, ForwardCurrencyBasis, ForwardDeliveryType, ForwardExecutionMethod,
    ForwardFlexibility, ForwardPricingMethod, ForwardQuantityBasis, ForwardSettlementMethod, ForwardStructure,
    InstrumentType, MarketType, PositionDirection, PriceDetermination, TradeDirection,
)
from . import exceptions as _exceptions
from .exceptions import *  # the section 27.2 error tree
from .identifiers import ContractId, InstrumentId, InstrumentVersion, LegId, ProductId, TradeId, TransactionId
from .metadata import ForwardMetadata, InstrumentMetadata
from .periods import (
    ForwardPeriods, StripAllocation, StripSettlement, StripSettlementResult, bind_periods,
    generate_strip, resolve_delivery_period, resolve_forward_pricing_period, resolve_forward_tenor, settle_strip,
)
from .protocols import ForwardInstrumentProtocol, ForwardProvider, ForwardResolver
from .references import (
    BenchmarkReference, CalendarReference, CommodityReference, ConventionReference, GradeReference,
    InstrumentReference, LocationReference, MarketReference, MasterAgreementReference, PartyReference,
    SpecificationReference,
)
from .requirements import ForwardRequirements
from .terms import (
    ForwardDeliveryTerms, ForwardFlexibilityTerms, ForwardPricingTerms, ForwardQuantityTerms, ForwardSettlementTerms,
)
from .types import ForwardLeg, ObservationRequirement

__all__ = [
    "ForwardPeriods", "StripAllocation", "StripSettlement", "StripSettlementResult", "bind_periods",
    "generate_strip", "resolve_delivery_period", "resolve_forward_pricing_period", "resolve_forward_tenor",
    "settle_strip",
    "ContractDetermination", "ForwardContract", "ForwardPackage",
    "ForwardInstrument", "ForwardProduct", "ForwardTrade", "ForwardLeg", "ForwardStrip", "ForwardPosition",
    "ResolvedForward", "ForwardContext", "ForwardConventions", "ForwardClassification", "classify_forward",
    "ForwardDeliveryTerms", "ForwardFlexibilityTerms", "ForwardPricingTerms", "ForwardQuantityTerms",
    "ForwardSettlementTerms", "ForwardRequirements", "ObservationRequirement", "forward_dependency_graph",
    "ForwardInstrumentProtocol", "ForwardProvider", "ForwardResolver", "ForwardMetadata", "InstrumentMetadata",
    "ForwardError", "ForwardResolutionError", "ForwardValidationError", "MissingForwardInputError",
    "ClearingMethod", "ForwardContractType", "ForwardCurrencyBasis", "ForwardDeliveryType",
    "ForwardExecutionMethod", "ForwardFlexibility", "ForwardPricingMethod", "ForwardQuantityBasis",
    "ForwardSettlementMethod", "ForwardStructure", "InstrumentType", "MarketType", "PositionDirection",
    "PriceDetermination", "TradeDirection", "ContractId", "InstrumentId", "InstrumentVersion", "LegId",
    "ProductId", "TradeId", "TransactionId", "BenchmarkReference", "CalendarReference", "CommodityReference",
    "ConventionReference", "GradeReference", "InstrumentReference", "LocationReference", "MarketReference",
    "MasterAgreementReference", "PartyReference", "SpecificationReference",
]

# Factory, registry and validation import every sector package, so they load on first use.
_LAZY = {
    "ForwardFactory": ".factory", "FAMILIES": ".factory",
    "ForwardRegistry": ".registry", "ForwardRegistryEntry": ".registry", "ForwardEntryKind": ".registry",
    "ForwardFamily": ".registry", "DuplicatePolicy": ".registry", "Deprecation": ".registry",
    "ForwardRegistryLookupError": ".registry",
    "validate_forward": ".validation", "validate_construction": ".validation",
    "ForwardValidationReport": ".validation", "ValidationIssue": ".validation",
    "ValidationCategory": ".validation", "IssueKind": ".validation",
}
__all__.extend(name for name in _exceptions.__all__ if name not in __all__)
__all__.extend(_LAZY)


def __getattr__(name):
    if name in _LAZY:
        from importlib import import_module

        value = getattr(import_module(_LAZY[name], __name__), name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
