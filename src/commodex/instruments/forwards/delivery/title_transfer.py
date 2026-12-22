"""Title transfer for forward deliveries, independent of risk transfer, payment and acceptance.

When the commercial terms fix a title rule, the recorded trigger must match
it, and payment or document evidence is required where the rule says so.
Recording goes through the shared lifecycle title transfer.
"""

from __future__ import annotations

from datetime import datetime

from ....core.conventions.delivery import TitleTransferTrigger
from ...lifecycle.delivery import record_title_transfer
from ..exceptions import ForwardValidationError
from .physical import ForwardDelivery

__all__ = ["record_title"]


def record_title(delivery: ForwardDelivery, *, trigger: TitleTransferTrigger | str, transferred_at: datetime,
                 from_party: str, to_party: str, source_id: str, payment_reference: str | None = None,
                 document_references: tuple[str, ...] = ()) -> ForwardDelivery:
    trigger = TitleTransferTrigger(trigger)
    terms = delivery.obligation.terms
    rule = terms.title if terms is not None else None
    if rule is not None:
        if TitleTransferTrigger(rule.trigger) is not trigger:
            raise ForwardValidationError(f"Title passes on {TitleTransferTrigger(rule.trigger).value}, not {trigger.value}")
        if rule.requires_payment and not payment_reference:
            raise ForwardValidationError("Title transfer requires payment evidence")
        if rule.document_trigger and rule.document_trigger not in document_references:
            raise ForwardValidationError(f"Title transfer requires document {rule.document_trigger}")
    documents = tuple(document_references) + ((payment_reference,) if payment_reference else ())
    return delivery.applied(record_title_transfer(
        delivery.state, trigger=trigger, transferred_at=transferred_at, from_party=from_party, to_party=to_party,
        source_id=source_id, document_references=documents))
