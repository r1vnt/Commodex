"""Compound option payoffs — CallOnCall, CallOnPut, PutOnCall, PutOnPut (Section 16.2)."""

from .base import (
    CompoundInstrumentInstruction,
    CompoundOptionKind,
    CompoundOptionPayoff,
    CompoundSettlementMode,
)
from .options import (
    CallOnCallPayoff,
    CallOnPutPayoff,
    PutOnCallPayoff,
    PutOnPutPayoff,
)
from .validation import (
    CompoundValidationIssue,
    CompoundValidationReport,
    validate_compound_payoff,
)

__all__ = (
    "CompoundOptionKind",
    "CompoundSettlementMode",
    "CompoundInstrumentInstruction",
    "CompoundOptionPayoff",
    "CallOnCallPayoff",
    "CallOnPutPayoff",
    "PutOnCallPayoff",
    "PutOnPutPayoff",
    "CompoundValidationIssue",
    "CompoundValidationReport",
    "validate_compound_payoff",
)
