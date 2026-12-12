"""Period errors extend the shared calendar exception hierarchy."""

from ..exceptions import CommodityCalendarError


class PricingPeriodError(CommodityCalendarError, ValueError):
    pass


class InvalidPricingPeriodError(PricingPeriodError):
    pass


class UnknownPricingPeriodError(PricingPeriodError):
    pass


class EmptyPricingPeriodError(PricingPeriodError):
    pass


class AmbiguousPricingPeriodError(PricingPeriodError):
    pass


class UnsupportedPeriodTypeError(PricingPeriodError):
    pass


class PeriodResolutionError(PricingPeriodError):
    pass


class PeriodProfileError(PricingPeriodError):
    pass


class UnknownPeriodProfileError(PeriodProfileError):
    pass


class InvalidPeriodProfileError(PeriodProfileError):
    pass


class ConflictingPeriodProfileError(PeriodProfileError):
    pass


class MissingPeriodContextError(PeriodProfileError):
    pass


class PeriodArithmeticError(PricingPeriodError):
    pass


class InvalidPeriodBoundaryError(PeriodArithmeticError):
    pass


class IncompatiblePeriodError(PeriodArithmeticError):
    pass


class InvalidPeriodIntersectionError(PeriodArithmeticError):
    pass


class PeriodOverflowError(PeriodArithmeticError):
    pass


class PeriodDecompositionError(PricingPeriodError):
    pass


class InvalidPartitionError(PeriodDecompositionError):
    pass


class OverlappingComponentsError(PeriodDecompositionError):
    pass


class MissingComponentError(PeriodDecompositionError):
    pass


class NonContiguousComponentsError(PeriodDecompositionError):
    pass


class IncompatibleResolutionError(PeriodDecompositionError):
    pass


class PeriodWeightError(PricingPeriodError):
    pass


class InvalidPeriodWeightError(PeriodWeightError):
    pass


class NegativePeriodWeightError(PeriodWeightError):
    pass


class NonFinitePeriodWeightError(PeriodWeightError):
    pass


class ZeroTotalWeightError(PeriodWeightError):
    pass


class IncompatibleWeightUnitError(PeriodWeightError):
    pass


class MissingQuantityProfileError(PeriodWeightError):
    pass


class QuotationalPeriodError(PricingPeriodError):
    pass


class MissingQuotationalAnchorError(QuotationalPeriodError):
    pass


class InvalidQuotationalPeriodError(QuotationalPeriodError):
    pass


class UnresolvedPeriodElectionError(QuotationalPeriodError):
    pass


class HistoricalPeriodError(PricingPeriodError):
    pass


class MissingHistoricalProfileError(HistoricalPeriodError):
    pass


class MissingHistoricalWeightError(HistoricalPeriodError):
    pass


class HistoricalPeriodCoverageError(HistoricalPeriodError):
    pass
