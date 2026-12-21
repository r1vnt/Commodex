"""Domain failures for generation, resolution, payment and reconciliation.

Specialised failures remain catchable through both CashFlowError and the
corresponding shared exception. Existing ValueError handlers remain valid.
"""
from ...core.conventions import exceptions as core
from ..lifecycle.exceptions import InvalidStateTransitionError as LifecycleTransition
from ..observables.exceptions import MissingObservationError as ObservationMissing
from ..payoffs.exceptions import PayoffCurrencyError


class CashFlowError(core.CommodexError, ValueError):
    """Structured failure with a stable code, safe context and optional source cause."""

    default_code = "CF_ERROR"

    def __init__(self, message, *, cashflow_id=None, payment_id=None, field=None,
                 context=None, cause=None, code=None, **details):
        safe = core.sanitize_context(context)
        if isinstance(self, core.ConventionError):
            details.update(context=safe, field=field, cause=cause, code=code)
        elif isinstance(self, (ObservationMissing, PayoffCurrencyError)):
            details.update(context=safe, cause=cause, code=code)
        super().__init__(message, **details)
        self.message = getattr(self, "message", str(message))
        self.cashflow_id = cashflow_id
        self.payment_id = payment_id
        self.field = field
        self.code = code or self.default_code
        self.context = safe
        if cause is not None:
            self.__cause__ = cause

    @property
    def error_code(self):
        return self.code

    @property
    def underlying_exception(self):
        return self.__cause__

    def to_dict(self):
        data = super().to_dict() if hasattr(super(), "to_dict") else {}
        return {**data, "code": self.code, "message": self.message, "cashflow_id": self.cashflow_id,
                "payment_id": self.payment_id, "field": self.field, "context": self.context}


class CashFlowGenerationError(CashFlowError):
    default_code = "CF_CASHFLOW_GENERATION"


class CashFlowValidationError(CashFlowError):
    default_code = "CF_CASHFLOW_VALIDATION"


class CashFlowResolutionError(CashFlowError):
    default_code = "CF_CASHFLOW_RESOLUTION"


class InvalidCashFlowAmountError(CashFlowValidationError):
    default_code = "CF_INVALID_CASHFLOW_AMOUNT"


class InvalidCashFlowDirectionError(CashFlowValidationError):
    default_code = "CF_INVALID_CASHFLOW_DIRECTION"


class InvalidPaymentDateError(CashFlowValidationError, TypeError):
    default_code = "CF_INVALID_PAYMENT_DATE"


class InvalidAccrualPeriodError(CashFlowValidationError, core.InvalidAccrualPeriodError):
    default_code = "CF_INVALID_ACCRUAL_PERIOD"


class InvalidCashFlowStatusError(CashFlowValidationError):
    default_code = "CF_INVALID_CASHFLOW_STATUS"


class MissingObservationError(CashFlowResolutionError, ObservationMissing):
    default_code = "CF_MISSING_OBSERVATION"


class MissingSettlementDataError(CashFlowResolutionError, core.MissingSettlementInputError):
    default_code = "CF_MISSING_SETTLEMENT_DATA"


class MissingPaymentConventionError(CashFlowResolutionError, core.ConventionNotFoundError):
    default_code = "CF_MISSING_PAYMENT_CONVENTION"


class UnresolvedCashFlowError(CashFlowResolutionError):
    default_code = "CF_UNRESOLVED_CASHFLOW"


class CurrencyMismatchError(CashFlowValidationError, PayoffCurrencyError):
    default_code = "CF_CURRENCY_MISMATCH"


class InvalidFXConversionError(CashFlowValidationError, PayoffCurrencyError):
    default_code = "CF_INVALID_FX_CONVERSION"


class IncompatibleNettingError(CashFlowValidationError):
    default_code = "CF_INCOMPATIBLE_NETTING"


class DuplicateCashFlowError(CashFlowValidationError):
    default_code = "CF_DUPLICATE_CASHFLOW"


class DuplicatePaymentError(CashFlowValidationError):
    default_code = "CF_DUPLICATE_PAYMENT"


class InvalidAllocationError(CashFlowValidationError):
    default_code = "CF_INVALID_ALLOCATION"


class PaymentReconciliationError(CashFlowError):
    default_code = "CF_PAYMENT_RECONCILIATION"


class InvalidStateTransitionError(InvalidCashFlowStatusError, LifecycleTransition):
    default_code = "CF_INVALID_STATE_TRANSITION"


class CashFlowSerialisationError(CashFlowError):
    default_code = "CF_CASHFLOW_SERIALISATION"


class UnsupportedCashFlowTypeError(CashFlowGenerationError):
    default_code = "CF_UNSUPPORTED_CASHFLOW_TYPE"


class CircularCashFlowDependencyError(CashFlowResolutionError):
    default_code = "CF_CIRCULAR_CASHFLOW_DEPENDENCY"


__all__ = (
    "CashFlowError",
    "CashFlowGenerationError",
    "CashFlowValidationError",
    "CashFlowResolutionError",
    "InvalidCashFlowAmountError",
    "InvalidCashFlowDirectionError",
    "InvalidPaymentDateError",
    "InvalidAccrualPeriodError",
    "InvalidCashFlowStatusError",
    "MissingObservationError",
    "MissingSettlementDataError",
    "MissingPaymentConventionError",
    "UnresolvedCashFlowError",
    "CurrencyMismatchError",
    "InvalidFXConversionError",
    "IncompatibleNettingError",
    "DuplicateCashFlowError",
    "DuplicatePaymentError",
    "InvalidAllocationError",
    "PaymentReconciliationError",
    "InvalidStateTransitionError",
    "CashFlowSerialisationError",
    "UnsupportedCashFlowTypeError",
    "CircularCashFlowDependencyError",
)
