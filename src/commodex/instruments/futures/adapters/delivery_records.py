"""Delivery tenders and clearing-house assignments from version 1 records.

Assignments are supplied results; a record can never be marked simulated.
"""

from __future__ import annotations

from datetime import datetime

from ..delivery.assignment import Assignment, AssignmentSource
from ..delivery.tender import DeliveryTender
from . import product_definitions

__all__ = ["assignment", "tender"]


def tender(data, source: str = "") -> DeliveryTender:
    withdrawable = data.get("withdrawable_until")
    return DeliveryTender(
        tender_id=data["tender_id"], instrument=product_definitions.contract(data["contract"]),
        account_id=data["account_id"], contracts=data["contracts"],
        submitted_at=datetime.fromisoformat(data["submitted_at"]),
        withdrawable_until=datetime.fromisoformat(withdrawable) if withdrawable else None)


def assignment(data, source: str = "") -> Assignment:
    return Assignment(
        assignment_id=data["assignment_id"], tender_id=data["tender_id"], long_account=data["long_account"],
        contracts=data["contracts"], assigned_at=datetime.fromisoformat(data["assigned_at"]),
        source=AssignmentSource.SUPPLIED, reference=data.get("reference", source))
