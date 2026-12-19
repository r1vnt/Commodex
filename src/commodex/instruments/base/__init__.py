"""Public instrument building blocks. Submodules load only when requested."""

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .base import (
        BaseInstrument as BaseInstrument,
        CompositeInstrument as CompositeInstrument,
        CustomInstrument as CustomInstrument,
    )
    from .protocols import (
        InstrumentProtocol as InstrumentProtocol,
        InstrumentProviderProtocol as InstrumentProviderProtocol,
    )
    from .enums import (
        InstrumentType as InstrumentType,
        LegRole as LegRole,
    )
    from .types import (
        InstrumentId as InstrumentId,
        InstrumentReference as InstrumentReference,
        UnderlyingReference as UnderlyingReference,
        InstrumentTerms as InstrumentTerms,
        InstrumentLeg as InstrumentLeg,
        InstrumentQuantity as InstrumentQuantity,
        InstrumentExposure as InstrumentExposure,
        InstrumentCapabilities as InstrumentCapabilities,
        InstrumentConstraint as InstrumentConstraint,
        InstrumentOptionality as InstrumentOptionality,
        InstrumentValidationResult as InstrumentValidationResult,
        InstrumentMetadata as InstrumentMetadata,
    )
    from .context import (
        InstrumentResolutionContext as InstrumentResolutionContext,
        InstrumentValidationContext as InstrumentValidationContext,
    )
    from .exceptions import (
        InstrumentError as InstrumentError,
    )
    from .quantity import (
        FixedQuantity as FixedQuantity,
        RateQuantity as RateQuantity,
        resolve_contract_quantity as resolve_contract_quantity,
    )
    from .legs import (
        EconomicDirection as EconomicDirection,
        validate_leg as validate_leg,
    )
    from .validation import (
        validate_instrument as validate_instrument,
        validate_complete as validate_complete,
    )

_EXPORTS = {
    "BaseInstrument": "base",
    "CompositeInstrument": "base",
    "CustomInstrument": "base",
    "InstrumentProtocol": "protocols",
    "InstrumentProviderProtocol": "protocols",
    "InstrumentType": "enums",
    "LegRole": "enums",
    "InstrumentId": "types",
    "InstrumentReference": "types",
    "UnderlyingReference": "types",
    "InstrumentTerms": "types",
    "InstrumentLeg": "types",
    "InstrumentQuantity": "types",
    "InstrumentExposure": "types",
    "InstrumentCapabilities": "types",
    "InstrumentConstraint": "types",
    "InstrumentOptionality": "types",
    "InstrumentValidationResult": "types",
    "InstrumentMetadata": "types",
    "InstrumentResolutionContext": "context",
    "InstrumentValidationContext": "context",
    "InstrumentError": "exceptions",
    "FixedQuantity": "quantity",
    "RateQuantity": "quantity",
    "resolve_contract_quantity": "quantity",
    "EconomicDirection": "legs",
    "validate_leg": "legs",
    "validate_instrument": "validation",
    "validate_complete": "validation",
}
__all__ = tuple(_EXPORTS)


def __getattr__(name: str):
    if name not in _EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(f".{_EXPORTS[name]}", __name__), name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
