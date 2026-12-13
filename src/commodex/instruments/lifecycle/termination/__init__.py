"""Contract termination and post-termination performance."""

from .types import (
    CashObligation,
    PhysicalObligation,
    TerminationActionResult,
    TerminationEventKind,
    TerminationRecord,
    TerminationState,
    TerminationStatus,
)
from .early import early_termination, automatic_termination
from .partial import partial_termination
from .closeout import record_close_out, record_replacement
from .completion import can_complete, complete_contract
from .residual_obligations import (
    termination_from_settlement,
    get_residual_obligations,
    confirm_discharge,
    confirm_payment_discharge,
    confirm_delivery_discharge,
)
from .validation import validate_termination_state
from .natural import natural_termination
from .mutual import mutual_termination
from .cancellation import cancel_contract
from .default import record_default_termination
from .archival import archive_contract

__all__ = (
    "CashObligation",
    "PhysicalObligation",
    "TerminationActionResult",
    "TerminationEventKind",
    "TerminationRecord",
    "TerminationState",
    "TerminationStatus",
    "archive_contract",
    "automatic_termination",
    "can_complete",
    "cancel_contract",
    "complete_contract",
    "confirm_delivery_discharge",
    "confirm_discharge",
    "confirm_payment_discharge",
    "early_termination",
    "get_residual_obligations",
    "mutual_termination",
    "natural_termination",
    "partial_termination",
    "record_close_out",
    "record_default_termination",
    "record_replacement",
    "termination_from_settlement",
    "validate_termination_state",
)
