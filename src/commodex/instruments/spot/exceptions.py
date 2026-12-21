"""Structured errors for spot contracts and external inputs."""

from ..base.exceptions import (
    InstrumentError, InstrumentResolutionError, InstrumentSerialisationError, InstrumentValidationError,
)


class SpotError(InstrumentError):
    default_code = "SPOT_ERROR"


class SpotValidationError(InstrumentValidationError, SpotError):
    default_code = "SPOT_VAL_INVALID"


class SpotResolutionError(InstrumentResolutionError, SpotError):
    default_code = "SPOT_RES_ERROR"


class MissingSpotInputError(SpotResolutionError):
    default_code = "SPOT_RES_MISSING"


SpotInstrumentError = SpotError


class SpotSerialisationError(InstrumentSerialisationError, SpotError):
    default_code = "SPOT_SER_ERROR"


class InvalidSpotContractError(SpotValidationError):
    default_code = "SPOT_INVALID_SPOT_CONTRACT"


class InvalidPricingTermsError(SpotValidationError):
    default_code = "SPOT_INVALID_PRICING_TERMS"


class InvalidQuantityTermsError(SpotValidationError):
    default_code = "SPOT_INVALID_QUANTITY_TERMS"


class InvalidDeliveryTermsError(SpotValidationError):
    default_code = "SPOT_INVALID_DELIVERY_TERMS"


class InvalidSettlementTermsError(SpotValidationError):
    default_code = "SPOT_INVALID_SETTLEMENT_TERMS"


class DuplicateSpotRegistrationError(SpotValidationError):
    default_code = "SPOT_REG_DUPLICATE"


class QuantityToleranceError(InvalidQuantityTermsError):
    default_code = "SPOT_QUANTITY_TOLERANCE"


class IncompatibleCommodityGradeError(InvalidDeliveryTermsError):
    default_code = "SPOT_INCOMPATIBLE_COMMODITY_GRADE"


class InvalidDeliveryWindowError(InvalidDeliveryTermsError):
    default_code = "SPOT_INVALID_DELIVERY_WINDOW"


class ConflictingDeliveryRecordError(InvalidDeliveryTermsError):
    default_code = "SPOT_CONFLICTING_DELIVERY_RECORD"


class InvalidTransferReferenceError(InvalidSettlementTermsError):
    default_code = "SPOT_INVALID_TRANSFER_REFERENCE"


class UnsupportedSpotCommodityError(SpotResolutionError):
    default_code = "SPOT_UNSUPPORTED_SPOT_COMMODITY"


class UnsupportedSpotConventionError(SpotResolutionError):
    default_code = "SPOT_UNSUPPORTED_SPOT_CONVENTION"


class MissingSpotSpecificationError(MissingSpotInputError):
    default_code = "SPOT_MISSING_SPOT_SPECIFICATION"


class MissingSpotBenchmarkError(MissingSpotInputError):
    default_code = "SPOT_MISSING_SPOT_BENCHMARK"


class MissingDeliveryRecordError(MissingSpotInputError):
    default_code = "SPOT_MISSING_DELIVERY_RECORD"


class MissingMeasurementError(MissingSpotInputError):
    default_code = "SPOT_MISSING_MEASUREMENT"


class MissingInspectionError(MissingSpotInputError):
    default_code = "SPOT_MISSING_INSPECTION"


class UnresolvedSpotInstrumentError(MissingSpotInputError):
    default_code = "SPOT_UNRESOLVED_SPOT_INSTRUMENT"


def missing_input_error(requirements):
    """Keep all outstanding names and specialise only unambiguous failure categories."""
    kinds = {
        "awaiting_benchmark_fixing": MissingSpotBenchmarkError,
        "awaiting_delivery": MissingDeliveryRecordError,
        "awaiting_inspection": MissingInspectionError,
        "awaiting_measurement": MissingMeasurementError,
    }
    classes = {MissingSpotSpecificationError if item.name == "specification" else
               kinds.get(item.status, UnresolvedSpotInstrumentError) for item in requirements}
    error = classes.pop() if len(classes) == 1 else UnresolvedSpotInstrumentError
    return error(", ".join(item.name for item in requirements))
