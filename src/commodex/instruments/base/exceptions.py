"""Instrument errors with stable codes and structured, redacted diagnostics."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from functools import wraps
from typing import Any, ClassVar, ParamSpec, TypeVar

from pint.errors import PintError

from ...core.calendar.exceptions import CommodityCalendarError
from ...core.conventions.exceptions import CommodexError, sanitize_context
from ...core.units.exceptions import CommodityUnitError
from ..specifications.exceptions import redact_specification_value

__all__ = (
    "CommodexError",
    "ALL_INSTRUMENT_EXCEPTIONS",
    "ERROR_CODE_PREFIXES",
    "InstrumentError",
    "InstrumentValidationError",
    "InvalidInstrumentError",
    "IncompleteInstrumentError",
    "IncompatibleInstrumentError",
    "InstrumentIdentityError",
    "InvalidInstrumentIdError",
    "InstrumentIdentityConflictError",
    "InstrumentReferenceError",
    "UnresolvedInstrumentReferenceError",
    "IncompatibleReferenceVersionError",
    "InstrumentDependencyError",
    "MissingInstrumentDependencyError",
    "CircularInstrumentDependencyError",
    "InstrumentQuantityError",
    "InvalidInstrumentQuantityError",
    "UnresolvedInstrumentQuantityError",
    "InstrumentNotionalError",
    "InstrumentExposureError",
    "InstrumentDirectionError",
    "InstrumentLegError",
    "InvalidInstrumentLegError",
    "IncompatibleInstrumentLegError",
    "InstrumentCompositionError",
    "CircularInstrumentCompositionError",
    "InstrumentCapabilityError",
    "UnsupportedInstrumentCapabilityError",
    "InstrumentSettlementError",
    "InstrumentOptionalityError",
    "InstrumentConstraintError",
    "InstrumentObservationError",
    "InstrumentContextError",
    "InstrumentResolutionError",
    "InstrumentSerialisationError",
    "InstrumentVersionError",
    "InstrumentProviderError",
)

ERROR_CODE_PREFIXES = {
    "validation": "INST_VAL_",
    "identity": "INST_ID_",
    "references": "INST_REF_",
    "dependencies": "INST_DEP_",
    "quantity": "INST_QTY_",
    "notional": "INST_NOT_",
    "exposure": "INST_EXP_",
    "direction": "INST_DIR_",
    "legs": "INST_LEG_",
    "composition": "INST_COMP_",
    "capabilities": "INST_CAP_",
    "settlement": "INST_SET_",
    "optionality": "INST_OPT_",
    "constraints": "INST_CON_",
    "observations": "INST_OBS_",
    "context": "INST_CTX_",
    "resolution": "INST_RES_",
    "serialisation": "INST_SER_",
    "versioning": "INST_VER_",
    "providers": "INST_PROV_",
}


class InstrumentError(CommodexError):
    """Base for instrument failures. Original exceptions remain accessible via __cause__."""

    default_code: ClassVar[str] = "INST_ERROR"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        instrument_id: str | None = None,
        specification_id: str | None = None,
        version: str | None = None,
        provider_id: str | None = None,
        field_path: str | Iterable[str] | None = None,
        expected: Any = None,
        actual: Any = None,
        context: Mapping[str, object] | None = None,
        issues: Iterable[Any] = (),
        cause: BaseException | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = (code or "").strip() or self.default_code
        self.instrument_id = instrument_id
        self.specification_id = specification_id
        self.version = version
        self.provider_id = provider_id
        parts = field_path.split(".") if isinstance(field_path, str) else field_path or ()
        self.field_path = tuple(part.strip() for part in parts if part.strip())
        self.expected = redact_specification_value(self.field_path, expected)
        self.actual = redact_specification_value(self.field_path, actual)
        self.context = sanitize_context(context)
        self.issues = tuple(issues)
        if cause is not None:
            self.__cause__ = cause

    @property
    def dotted_field_path(self) -> str:
        return ".".join(self.field_path)

    def to_dict(self) -> dict[str, Any]:
        """Return portable diagnostics without serialising exception objects or tracebacks."""
        return sanitize_context({
            "error_type": type(self).__name__,
            "code": self.code,
            "message": self.message,
            "instrument_id": self.instrument_id,
            "specification_id": self.specification_id,
            "version": self.version,
            "provider_id": self.provider_id,
            "field_path": self.field_path,
            "expected": self.expected,
            "actual": self.actual,
            "context": self.context,
            "issues": [issue.to_dict() if hasattr(issue, "to_dict") else issue for issue in self.issues],
        })


class InstrumentValidationError(InstrumentError, ValueError):
    default_code = "INST_VAL_ERROR"


class InvalidInstrumentError(InstrumentValidationError):
    default_code = "INST_VAL_INVALID"


class IncompleteInstrumentError(InstrumentValidationError):
    default_code = "INST_VAL_INCOMPLETE"


class IncompatibleInstrumentError(InstrumentValidationError):
    default_code = "INST_VAL_INCOMPATIBLE"


class InstrumentIdentityError(InstrumentError, ValueError):
    default_code = "INST_ID_ERROR"


class InvalidInstrumentIdError(InstrumentIdentityError):
    default_code = "INST_ID_INVALID"


class InstrumentIdentityConflictError(InstrumentIdentityError):
    default_code = "INST_ID_CONFLICT"


class InstrumentReferenceError(InstrumentError, ValueError):
    default_code = "INST_REF_ERROR"


class UnresolvedInstrumentReferenceError(InstrumentReferenceError):
    default_code = "INST_REF_UNRESOLVED"


class IncompatibleReferenceVersionError(InstrumentReferenceError):
    default_code = "INST_REF_INCOMPATIBLE_VERSION"


class InstrumentDependencyError(InstrumentError, ValueError):
    default_code = "INST_DEP_ERROR"


class MissingInstrumentDependencyError(InstrumentDependencyError):
    default_code = "INST_DEP_MISSING"


class CircularInstrumentDependencyError(InstrumentDependencyError):
    default_code = "INST_DEP_CIRCULAR"


class InstrumentQuantityError(InstrumentError, ValueError):
    default_code = "INST_QTY_ERROR"


class InvalidInstrumentQuantityError(InstrumentQuantityError):
    default_code = "INST_QTY_INVALID"


class UnresolvedInstrumentQuantityError(InstrumentQuantityError):
    default_code = "INST_QTY_UNRESOLVED"


class InstrumentNotionalError(InstrumentError, ValueError):
    default_code = "INST_NOT_ERROR"


class InstrumentExposureError(InstrumentError, ValueError):
    default_code = "INST_EXP_ERROR"


class InstrumentDirectionError(InstrumentError, ValueError):
    default_code = "INST_DIR_ERROR"


class InstrumentLegError(InstrumentError, ValueError):
    default_code = "INST_LEG_ERROR"


class InvalidInstrumentLegError(InstrumentLegError):
    default_code = "INST_LEG_INVALID"


class IncompatibleInstrumentLegError(InstrumentLegError):
    default_code = "INST_LEG_INCOMPATIBLE"


class InstrumentCompositionError(InstrumentError, ValueError):
    default_code = "INST_COMP_ERROR"


class CircularInstrumentCompositionError(InstrumentCompositionError):
    default_code = "INST_COMP_CIRCULAR"


class InstrumentCapabilityError(InstrumentError, ValueError):
    default_code = "INST_CAP_ERROR"


class UnsupportedInstrumentCapabilityError(InstrumentCapabilityError):
    default_code = "INST_CAP_UNSUPPORTED"


class InstrumentSettlementError(InstrumentError, ValueError):
    default_code = "INST_SET_ERROR"


class InstrumentOptionalityError(InstrumentError, ValueError):
    default_code = "INST_OPT_ERROR"


class InstrumentConstraintError(InstrumentError, ValueError):
    default_code = "INST_CON_ERROR"


class InstrumentObservationError(InstrumentError, ValueError):
    default_code = "INST_OBS_ERROR"


class InstrumentContextError(InstrumentError, ValueError):
    default_code = "INST_CTX_ERROR"


class InstrumentResolutionError(InstrumentError, ValueError):
    default_code = "INST_RES_ERROR"


class InstrumentSerialisationError(InstrumentError, ValueError):
    default_code = "INST_SER_ERROR"


class InstrumentVersionError(InstrumentError, ValueError):
    default_code = "INST_VER_ERROR"


class InstrumentProviderError(InstrumentError):
    default_code = "INST_PROV_ERROR"


_P = ParamSpec("_P")
_T = TypeVar("_T")


def _chain_errors(error_type: type[InstrumentError]):
    """Translate domain failures once at a public boundary, retaining the source traceback."""
    def decorate(fn: Callable[_P, _T]) -> Callable[_P, _T]:
        @wraps(fn)
        def call(*args: _P.args, **kwargs: _P.kwargs) -> _T:
            try:
                return fn(*args, **kwargs)
            except InstrumentError:
                raise
            except (CommodexError, CommodityCalendarError, CommodityUnitError, PintError) as exc:
                raise error_type(
                    str(exc) or type(exc).__name__,
                    instrument_id=getattr(exc, "instrument_id", None),
                    specification_id=getattr(exc, "specification_id", None),
                    provider_id=getattr(exc, "provider_id", None),
                    field_path=getattr(exc, "field_path", None),
                    context={"source_type": type(exc).__name__, "source_code": getattr(exc, "code", None)},
                ) from exc
        return call
    return decorate


ALL_INSTRUMENT_EXCEPTIONS: tuple[type[InstrumentError], ...] = (
    InstrumentError,
    InstrumentValidationError,
    InvalidInstrumentError,
    IncompleteInstrumentError,
    IncompatibleInstrumentError,
    InstrumentIdentityError,
    InvalidInstrumentIdError,
    InstrumentIdentityConflictError,
    InstrumentReferenceError,
    UnresolvedInstrumentReferenceError,
    IncompatibleReferenceVersionError,
    InstrumentDependencyError,
    MissingInstrumentDependencyError,
    CircularInstrumentDependencyError,
    InstrumentQuantityError,
    InvalidInstrumentQuantityError,
    UnresolvedInstrumentQuantityError,
    InstrumentNotionalError,
    InstrumentExposureError,
    InstrumentDirectionError,
    InstrumentLegError,
    InvalidInstrumentLegError,
    IncompatibleInstrumentLegError,
    InstrumentCompositionError,
    CircularInstrumentCompositionError,
    InstrumentCapabilityError,
    UnsupportedInstrumentCapabilityError,
    InstrumentSettlementError,
    InstrumentOptionalityError,
    InstrumentConstraintError,
    InstrumentObservationError,
    InstrumentContextError,
    InstrumentResolutionError,
    InstrumentSerialisationError,
    InstrumentVersionError,
    InstrumentProviderError,
)
