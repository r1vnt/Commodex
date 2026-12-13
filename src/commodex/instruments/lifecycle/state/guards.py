"""Evidence required in addition to the local transition graph."""

from ...specifications.identifiers import _text
from .contractual_state import is_complete
from .exercise_state import is_exercisable
from .trading_state import listing_permits_trading


def check_guards(state, dimension, target, at, evidence):
    if state.record != "active":
        raise ValueError("Historical records can only be revised through replay")
    if dimension == "trading" and target in ("open", "close_only"):
        if not listing_permits_trading(state) or state.contractual == "terminated":
            raise ValueError("Trading is blocked by listing or contractual status")
    if dimension == "listing" and state.listing == "delisted":
        _text(evidence.get("relisting_reference") or "", "relisting_reference")
    if dimension == "exercise" and target in ("eligible", "exercised"):
        if state.contractual == "terminated":
            raise ValueError("Exercise rights have terminated")
        if target == "exercised" and not is_exercisable(state, at=at):
            _text(evidence.get("exercise_authorisation") or "", "exercise_authorisation")
        if target == "eligible" and state.exercise_window and (
            at is None or not state.exercise_window.contains(at)
        ):
            raise ValueError("Exercise window is closed")
    if dimension == "pricing" and target == "finalised" and state.mandatory_fixings:
        raise ValueError("Mandatory fixings remain outstanding")
    required = {
        ("delivery", "complete"): "performance_confirmed",
        ("payment", "paid"): "payment_confirmed",
        ("settlement", "complete"): "settlement_confirmed",
        ("obligation", "discharged"): "obligations_resolved",
    }.get((dimension, target))
    if required and evidence.get(required) is not True:
        raise ValueError(f"Required evidence missing: {required}")
    if dimension == "obligation" and target == "discharged" and state.outstanding_obligation_ids:
        raise ValueError("Individual obligations remain outstanding")
    if dimension == "payment" and target == "paid" and state.pending_payment_ids:
        raise ValueError("Individual payments remain outstanding")
    if dimension == "record" and target == "archived" and not is_complete(state):
        raise ValueError("Lifecycle is incomplete")
