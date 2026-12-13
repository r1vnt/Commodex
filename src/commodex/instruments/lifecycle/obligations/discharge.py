"""Record externally evidenced discharge or explicit contractual resolution."""

from ..delivery.types import convert_delivery_quantity
from ..events.base import to_canonical_event
from .base import transition
from .types import CashObligation, PhysicalObligation, ObligationStatus as Status


def _discharge(state, obligation_id, event, *, partial, amount=None, quantity=None,
               currency=None, quantity_unit=None):
    event = to_canonical_event(event)
    link = state.get(obligation_id)
    if link.status.resolved:
        raise ValueError("Obligation already resolved")
    item = link.obligation
    data = event.payload
    value = None
    if isinstance(item, CashObligation):
        if quantity is not None or quantity_unit is not None:
            raise TypeError("Cash discharge requires an amount")
        if currency is not None and currency != item.currency:
            raise ValueError("Wrong discharge currency")
        value = data.get("amount") if amount is None else amount
    elif isinstance(item, PhysicalObligation):
        if amount is not None or currency is not None:
            raise TypeError("Physical discharge requires a quantity")
        value = quantity
        if value is None and data.get("outstanding_quantity") is not None:
            value = link.residual - data["outstanding_quantity"]
        elif value is not None and quantity_unit is not None:
            value = convert_delivery_quantity(value, quantity_unit, item.quantity_unit)
    elif any(x is not None for x in (amount, quantity, currency, quantity_unit)):
        raise TypeError("Documentary and position confirmations are indivisible")
    if value is None and not partial:
        value = link.residual
    status = Status.PARTIALLY_DISCHARGED if partial else Status.DISCHARGED
    return transition(state, obligation_id, event, status, value=value)


def record_discharge(state, obligation_id, *, event, **terms):
    """Confirm the full remaining balance, or an indivisible requirement."""
    return _discharge(state, obligation_id, event, partial=False, **terms)


def waive_obligation(state, obligation_id, *, event, rule_reference):
    return transition(state, obligation_id, event, Status.WAIVED, rule_reference=rule_reference)


def cancel_obligation(state, obligation_id, *, event, rule_reference):
    return transition(state, obligation_id, event, Status.CANCELLED, rule_reference=rule_reference)


def record_failure(state, obligation_id, *, event):
    return transition(state, obligation_id, event, Status.FAILED)


def dispute_obligation(state, obligation_id, *, event):
    return transition(state, obligation_id, event, Status.DISPUTED)
