"""Financial settlement with an explicit settlement currency and FX convention."""

from ..exceptions import ForwardValidationError
from .cash_settled import cash_settled


def non_deliverable(instrument, *, reference, **terms):
    if instrument.settlement_terms.settlement_method != "non_deliverable":
        raise ForwardValidationError("Expected non-deliverable settlement")
    return cash_settled(instrument, reference=reference, **terms)
