"""Exception hierarchy for payoff registration, resolution, security allowlisting, and adapters."""

from __future__ import annotations

from ...core.conventions.exceptions import CommodexError, sanitize_context


class PayoffError(CommodexError):
    """Machine-readable diagnostic with sanitized details and an optional cause."""

    default_code = "PAYOFF_ERROR"

    def __init__(self, message, *, payoff_id=None, field=None, context=None, cause=None, code=None):
        self.code = code or self.default_code
        self.payoff_id = payoff_id
        self.field = field
        self.context = sanitize_context(context)
        if cause is not None:
            self.__cause__ = cause
        super().__init__(message)

    def to_dict(self):
        return dict(code=self.code, message=self.args[0], payoff_id=self.payoff_id,
                    field=self.field, context=self.context)


class PayoffDefinitionError(PayoffError, ValueError):
    default_code = "PAY_PAYOFF_DEFINITION"


class PayoffValidationError(PayoffError, ValueError):
    default_code = "PAY_PAYOFF_VALIDATION"


class PayoffReferenceError(PayoffError, ValueError):
    default_code = "PAY_PAYOFF_REFERENCE"


class PayoffDependencyError(PayoffError, ValueError):
    default_code = "PAY_PAYOFF_DEPENDENCY"


class PayoffExpressionError(PayoffError, ValueError):
    default_code = "PAY_PAYOFF_EXPRESSION"


class PayoffInputError(PayoffError, ValueError):
    default_code = "PAY_PAYOFF_INPUT"


class PayoffNumericalError(PayoffError, ValueError):
    default_code = "PAY_PAYOFF_NUMERICAL"


class PayoffDimensionError(PayoffError, ValueError):
    default_code = "PAY_PAYOFF_DIMENSION"


class PayoffCurrencyError(PayoffError, ValueError):
    default_code = "PAY_PAYOFF_CURRENCY"


class PayoffQuantityError(PayoffError, ValueError):
    default_code = "PAY_PAYOFF_QUANTITY"


class PayoffConditionError(PayoffError, ValueError):
    default_code = "PAY_PAYOFF_CONDITION"


class PayoffPathError(PayoffError, ValueError):
    default_code = "PAY_PAYOFF_PATH"


class PayoffStateError(PayoffError, ValueError):
    default_code = "PAY_PAYOFF_STATE"


class PayoffConstraintError(PayoffError, ValueError):
    default_code = "PAY_PAYOFF_CONSTRAINT"


class PayoffExerciseError(PayoffError, ValueError):
    default_code = "PAY_PAYOFF_EXERCISE"


class PayoffCompositionError(PayoffError, ValueError):
    default_code = "PAY_PAYOFF_COMPOSITION"


class PayoffSettlementError(PayoffError, ValueError):
    default_code = "PAY_PAYOFF_SETTLEMENT"


class PayoffEvaluationError(PayoffError, ValueError):
    default_code = "PAY_PAYOFF_EVALUATION"


class PayoffBackendError(PayoffError, ValueError):
    default_code = "PAY_PAYOFF_BACKEND"


class PayoffBatchError(PayoffError, ValueError):
    default_code = "PAY_PAYOFF_BATCH"


class PayoffResolutionError(PayoffError):
    default_code = "PAY_PAYOFF_RESOLUTION"


class PayoffProviderError(PayoffError, ValueError):
    default_code = "PAY_PAYOFF_PROVIDER"


class PayoffVersionError(PayoffError, ValueError):
    default_code = "PAY_PAYOFF_VERSION"


class PayoffSerialisationError(PayoffError, ValueError):
    default_code = "PAY_PAYOFF_SERIALISATION"


class MissingPayoffDependencyError(PayoffDependencyError):
    default_code = "PAY_MISSING_PAYOFF_DEPENDENCY"


class InvalidExpressionError(PayoffExpressionError):
    default_code = "PAY_INVALID_EXPRESSION"


class UnsupportedExpressionNodeError(PayoffExpressionError):
    default_code = "PAY_UNSUPPORTED_EXPRESSION_NODE"


class ExpressionComplexityError(PayoffExpressionError):
    default_code = "PAY_EXPRESSION_COMPLEXITY"


class MissingPayoffInputError(PayoffInputError):
    default_code = "PAY_MISSING_PAYOFF_INPUT"


class InvalidPayoffInputError(PayoffInputError):
    default_code = "PAY_INVALID_PAYOFF_INPUT"


class IneligibleObservationError(PayoffInputError):
    default_code = "PAY_INELIGIBLE_OBSERVATION"


class PayoffDomainError(PayoffNumericalError):
    default_code = "PAY_PAYOFF_DOMAIN"


class PayoffDivisionByZeroError(PayoffNumericalError):
    default_code = "PAY_PAYOFF_DIVISION_BY_ZERO"


class NonFinitePayoffError(PayoffNumericalError):
    default_code = "PAY_NON_FINITE_PAYOFF"


class CircularPayoffDependencyError(PayoffDependencyError):
    default_code = "PAY_CIRCULAR_DEPENDENCY"

    def __init__(self, cycle):
        self.cycle = tuple(cycle)
        super().__init__("Circular payoff dependency: " + " -> ".join(self.cycle))


class PayoffNotFoundError(PayoffResolutionError, KeyError):
    default_code = "PAY_NOT_FOUND"


class PayoffRegistrationError(PayoffDefinitionError):
    default_code = "PAY_REGISTRATION"


class PayoffAliasCycleError(PayoffReferenceError):
    default_code = "PAY_ALIAS_CYCLE"


class AmbiguousPayoffResolutionError(PayoffResolutionError, ValueError):
    default_code = "PAY_AMBIGUOUS"

    def __init__(self, message, *, candidates=()):
        self.candidates = tuple(candidates)
        super().__init__(message, context={"candidates": self.candidates})


class UntrustedImplementationError(PayoffRegistrationError):
    default_code = "PAY_UNTRUSTED_IMPLEMENTATION"


__all__ = tuple(
    name for name, cls in globals().items() if isinstance(cls, type) and issubclass(cls, PayoffError)
)
