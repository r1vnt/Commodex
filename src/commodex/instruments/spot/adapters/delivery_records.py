"""Delivery observations retain the supplying system and its recording time."""

from datetime import datetime
from decimal import Decimal

from ...lifecycle.delivery import DeliveryRecord


def delivery_record(data, source_id, recorded_at):
    fields = dict(data)
    fields["quantity"] = Decimal(fields["quantity"])
    fields["delivered_at"] = datetime.fromisoformat(fields["delivered_at"])
    return DeliveryRecord(**fields, source_id=source_id, recorded_at=recorded_at)
