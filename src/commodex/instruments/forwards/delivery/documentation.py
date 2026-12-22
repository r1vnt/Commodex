"""Delivery documents for forward deliveries: record presentation and check what is missing."""

from __future__ import annotations

from datetime import datetime

from ....core.conventions.delivery import DocumentCategory
from ...lifecycle.delivery import record_documentary_event
from .physical import ForwardDelivery

__all__ = ["missing_documents", "presented_documents", "record_document"]


def record_document(delivery: ForwardDelivery, *, category: DocumentCategory | str, document_id: str,
                    occurred_at: datetime, issuer_id: str, source_id: str) -> ForwardDelivery:
    event = record_documentary_event(delivery.state, document_category=category, document_id=document_id,
                                     occurred_at=occurred_at, issuer_id=issuer_id, source_id=source_id)
    return delivery.with_event(event)


def presented_documents(delivery: ForwardDelivery) -> tuple[str, ...]:
    """Document categories presented so far, in order."""
    found = []
    for event in delivery.events:
        category = event.payload.get("document_category") if hasattr(event, "payload") else None
        if category is not None and str(category) not in found:
            found.append(str(category))
    return tuple(found)


def missing_documents(delivery: ForwardDelivery) -> tuple[str, ...]:
    """Mandatory document categories under the commercial terms that have not been presented."""
    terms = delivery.obligation.terms
    convention = terms.documentation if terms is not None else None
    if convention is None:
        return ()
    presented = set(presented_documents(delivery))
    required = []
    for requirement in convention.requirements:
        category = getattr(requirement, "category", requirement)
        category = category.value if isinstance(category, DocumentCategory) else str(category)
        if getattr(requirement, "mandatory", True) and category not in presented:
            required.append(category)
    return tuple(required)
