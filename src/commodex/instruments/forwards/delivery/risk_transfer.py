"""Risk transfer for forward deliveries, recorded independently of title."""

from __future__ import annotations

from datetime import datetime

from ....core.conventions.delivery import RiskTransferTrigger
from ...lifecycle.delivery import record_risk_transfer
from ..exceptions import ForwardValidationError
from .physical import ForwardDelivery

__all__ = ["record_risk"]


def record_risk(delivery: ForwardDelivery, *, trigger: RiskTransferTrigger | str, transferred_at: datetime,
                from_party: str, to_party: str, source_id: str) -> ForwardDelivery:
    trigger = RiskTransferTrigger(trigger)
    terms = delivery.obligation.terms
    rule = terms.risk if terms is not None else None
    if rule is not None and RiskTransferTrigger(rule.trigger) is not trigger:
        raise ForwardValidationError(f"Risk passes on {RiskTransferTrigger(rule.trigger).value}, not {trigger.value}")
    return delivery.applied(record_risk_transfer(
        delivery.state, trigger=trigger, transferred_at=transferred_at, from_party=from_party, to_party=to_party,
        source_id=source_id))
