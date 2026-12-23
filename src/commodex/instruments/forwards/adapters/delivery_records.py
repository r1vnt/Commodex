"""Delivery schedules and actual delivery records."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from ...lifecycle.delivery.types import DeliveryRecord
from ..quantities import QuantityAmount, QuantitySchedule, ScheduleEntry

__all__ = ["delivery_record", "delivery_schedule"]


def delivery_schedule(data) -> tuple[str, QuantitySchedule]:
    """``(instrument_id, schedule)``: the contractual quantities per delivery period."""
    entries = tuple(ScheduleEntry(label=row.get("label", f"{row['start']}..{row['end']}"),
                                  start=date.fromisoformat(row["start"]), end=date.fromisoformat(row["end"]),
                                  amount=QuantityAmount(Decimal(row["quantity"]), data["unit"]))
                    for row in data["deliveries"])
    return data["instrument_id"], QuantitySchedule(entries=entries)


def delivery_record(data, source_id: str) -> DeliveryRecord:
    """A reported delivery. It never changes the contractual requirement it is reported against."""
    return DeliveryRecord(
        delivery_id=data["delivery_id"], instrument_id=data["instrument_id"], quantity=Decimal(data["quantity"]),
        quantity_unit=data["unit"], delivered_at=datetime.fromisoformat(data["delivered_at"]),
        delivery_location=data["location_id"], status=data.get("status", "pending_confirmation"),
        accepted_quantity=Decimal(data["accepted_quantity"]) if "accepted_quantity" in data else None,
        rejected_quantity=Decimal(data.get("rejected_quantity", "0")), grade_id=data.get("grade_id"),
        document_references=tuple(data.get("document_references", ())) or (source_id,))
