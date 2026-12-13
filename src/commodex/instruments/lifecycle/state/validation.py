"""Cross-dimension invariants for trusted snapshots and transition results."""

from ..types import LifecycleWindow
from .contractual_state import is_complete


def validate_state(state) -> None:
    if type(state.listing_required) is not bool:
        raise TypeError("listing_required must be a boolean")
    if state.exercise_window is not None and not isinstance(state.exercise_window, LifecycleWindow):
        raise TypeError("Expected a LifecycleWindow")
    if state.mandatory_fixings and state.pricing in ("finalised", "not_applicable"):
        raise ValueError("Mandatory fixings remain outstanding")
    if state.outstanding_obligation_ids and state.obligation == "discharged":
        raise ValueError("Residual obligations prevent discharge")
    if state.pending_payment_ids and state.payment in ("paid", "not_applicable"):
        raise ValueError("Unresolved payments remain")
    if state.pending_payment_ids & state.resolved_payment_ids:
        raise ValueError("A payment cannot be pending and resolved")
    if not state.overdue_payment_ids <= state.pending_payment_ids:
        raise ValueError("Only outstanding payments may be overdue")
    if state.record == "archived" and not is_complete(state):
        raise ValueError("Only complete instruments can be archived")
