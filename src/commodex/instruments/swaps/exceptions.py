"""Swap errors, derived from the instrument-wide hierarchy.

Every swap error derives from :class:`SwapError`, which derives from the Base
:class:`~..base.exceptions.InstrumentError`; validation errors also derive from
:class:`~..base.exceptions.InstrumentValidationError` (a ``ValueError``), so
callers catching the instrument-wide classes still catch them.
"""

from __future__ import annotations

from ..base.exceptions import (
    InstrumentError,
    InstrumentResolutionError,
    InstrumentSerialisationError,
    InstrumentValidationError,
    InvalidInstrumentError,
    InvalidInstrumentQuantityError,
    UnsupportedInstrumentCapabilityError,
)
from ..base.support.registry import DuplicateRegistrationError, RegistryLookupError

__all__ = [
    "BenchmarkUnavailableError",
    "DuplicateSwapRegistrationError",
    "IncompatibleLegUnitsError",
    "IncompleteAverageError",
    "InvalidElectionError",
    "InvalidSwapAmendmentError",
    "InvalidSwapContractError",
    "InvalidSwapCorrectionError",
    "InvalidSwapFeatureError",
    "InvalidSwapLegError",
    "InvalidSwapLifecycleError",
    "InvalidSwapPackageError",
    "InvalidSwapPaymentError",
    "InvalidSwapPriceRuleError",
    "InvalidSwapQuantityError",
    "InvalidSwapScheduleError",
    "InvalidSwapTermsError",
    "InvalidSwapTradeError",
    "MissingCommonPricingRuleError",
    "MissingCurrencyRuleError",
    "MissingFixingError",
    "MissingProductionVolumeError",
    "PartialAverageError",
    "SwapError",
    "SwapPricingError",
    "SwapRegistryLookupError",
    "SwapResolutionError",
    "SwapSerialisationError",
    "SwapValidationError",
    "UnresolvedNettingGroupError",
    "UnsupportedSwapTypeError",
]


class SwapError(InstrumentError):
    default_code = "SWP_ERROR"


class SwapValidationError(InstrumentValidationError, SwapError):
    default_code = "SWP_VALIDATION"


class InvalidSwapContractError(SwapValidationError, InvalidInstrumentError):
    default_code = "SWP_INVALID_CONTRACT"


class InvalidSwapLegError(SwapValidationError):
    default_code = "SWP_INVALID_LEG"


class InvalidSwapPriceRuleError(InvalidSwapLegError):
    default_code = "SWP_INVALID_PRICE_RULE"


class InvalidSwapQuantityError(InvalidSwapLegError, InvalidInstrumentQuantityError):
    default_code = "SWP_INVALID_QUANTITY"


class InvalidSwapScheduleError(InvalidSwapLegError):
    default_code = "SWP_INVALID_SCHEDULE"


class InvalidSwapTermsError(SwapValidationError):
    """Settlement, collateral, fee or convention terms that do not fit together."""

    default_code = "SWP_INVALID_TERMS"


class InvalidSwapFeatureError(InvalidSwapTermsError):
    default_code = "SWP_INVALID_FEATURE"


class InvalidSwapTradeError(SwapValidationError):
    default_code = "SWP_INVALID_TRADE"


class InvalidSwapPackageError(SwapValidationError):
    default_code = "SWP_INVALID_PACKAGE"


class UnsupportedSwapTypeError(SwapError, UnsupportedInstrumentCapabilityError):
    default_code = "SWP_UNSUPPORTED"


class DuplicateSwapRegistrationError(SwapValidationError, DuplicateRegistrationError):
    default_code = "SWP_DUPLICATE_REGISTRATION"


class SwapRegistryLookupError(SwapError, RegistryLookupError):
    default_code = "SWP_REGISTRY_LOOKUP"


class SwapSerialisationError(InstrumentSerialisationError, SwapError):
    default_code = "SWP_SERIALISATION"


class SwapResolutionError(InstrumentResolutionError, SwapError):
    """Resolution could not complete under the context's missing-data policy."""

    default_code = "SWP_RESOLUTION"


class SwapPricingError(SwapResolutionError):
    """A floating price cannot be determined as asked."""

    default_code = "SWP_PRICING"


class PartialAverageError(SwapPricingError):
    """A partial (running) average was used as a final settlement price."""

    default_code = "SWP_PARTIAL_AVERAGE"


class InvalidSwapCorrectionError(SwapValidationError):
    """A correction names an unknown period, or a prior price that was not the one settled."""

    default_code = "SWP_INVALID_CORRECTION"


class InvalidSwapPaymentError(SwapValidationError):
    """A payment record does not fit the period it names."""

    default_code = "SWP_INVALID_PAYMENT"


class InvalidSwapAmendmentError(SwapValidationError):
    """An amendment would change a settled period, or leaves a partly fixed period without a rule."""

    default_code = "SWP_INVALID_AMENDMENT"


class InvalidSwapLifecycleError(SwapValidationError):
    """A lifecycle event or contract state change that the contract does not allow."""

    default_code = "SWP_INVALID_LIFECYCLE"


class IncompatibleLegUnitsError(InvalidSwapLegError):
    """A leg's price unit and quantity unit cannot be reconciled without a stated conversion."""

    default_code = "SWP_INCOMPATIBLE_UNITS"


class MissingCurrencyRuleError(InvalidSwapTermsError):
    """A leg is priced in one currency and paid in another, with no conversion rule."""

    default_code = "SWP_MISSING_CURRENCY_RULE"


class MissingCommonPricingRuleError(InvalidSwapTermsError):
    """A leg uses several references but the swap does not say whether common pricing applies."""

    default_code = "SWP_MISSING_COMMON_PRICING"


class InvalidElectionError(InvalidSwapFeatureError):
    """An election that the swap's features do not allow, or made after its deadline."""

    default_code = "SWP_INVALID_ELECTION"


class MissingFixingError(SwapResolutionError):
    """A fixing needed now (not merely in the future) has not been supplied."""

    default_code = "SWP_MISSING_FIXING"


class IncompleteAverageError(PartialAverageError):
    """An average was needed as final while some of its fixings are still missing."""

    default_code = "SWP_INCOMPLETE_AVERAGE"


class UnresolvedNettingGroupError(SwapResolutionError):
    """A netting group was treated as payable while one of its legs is not determined."""

    default_code = "SWP_UNRESOLVED_NETTING_GROUP"


class BenchmarkUnavailableError(SwapResolutionError):
    """A benchmark is not active for a pricing period and no fallback is stated."""

    default_code = "SWP_BENCHMARK_UNAVAILABLE"


class MissingProductionVolumeError(SwapResolutionError):
    """A production-linked period needs reported output that has not been supplied."""

    default_code = "SWP_MISSING_PRODUCTION_VOLUME"
