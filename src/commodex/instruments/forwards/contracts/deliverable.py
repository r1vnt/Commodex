"""Physical and registry delivery against contractual consideration."""

from ..exceptions import ForwardValidationError
from .outright import ForwardContract


def deliverable(instrument, **terms):
    if instrument.settlement_terms.settlement_method not in ("physical", "registry"):
        raise ForwardValidationError("Expected physical or entitlement settlement")
    return ForwardContract(instrument=instrument, **terms)
