"""Independent contract milestones. Timestamp windows are half-open in Core Calendar."""

from dataclasses import dataclass, fields
from datetime import date, datetime

from ....core.calendar.periods.types import PricingPeriod
from ....core.calendar.types import TimeInterval, UTCTimestamp
from ..exceptions import (
    InvalidDeliveryWindowError,
    SpotValidationError,
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SpotDates:
    trade_date: date
    execution_timestamp: datetime | None = None
    contract_effective_date: date | None = None
    price_determination_date: date | None = None
    pricing_period: PricingPeriod | None = None
    nomination_deadline: datetime | None = None
    loading_window: TimeInterval | None = None
    delivery_commencement: date | datetime | None = None
    delivery_completion: date | datetime | None = None
    inspection_date: date | None = None
    acceptance_date: date | None = None
    title_transfer_date: date | None = None
    risk_transfer_date: date | None = None
    invoice_date: date | None = None
    invoice_receipt_date: date | None = None
    payment_due_date: date | None = None
    actual_settlement_date: date | None = None

    def __post_init__(self):
        for item in fields(self):
            value = getattr(self, item.name)
            if value is None and item.name != "trade_date":
                continue
            if item.name == "pricing_period" and isinstance(value, PricingPeriod):
                continue
            if item.name == "loading_window" and isinstance(value, TimeInterval):
                continue
            if item.name in ("execution_timestamp", "nomination_deadline", "delivery_commencement", "delivery_completion"):
                if isinstance(value, datetime) and value.utcoffset() is not None:
                    continue
                if item.name.startswith("delivery_") and type(value) is date:
                    continue
            if item.name.endswith("_date") and type(value) is date:
                continue
            raise SpotValidationError(f"Invalid {item.name}. Timestamps must be timezone-aware")
        start, end = self.delivery_commencement, self.delivery_completion
        if start is not None and end is not None:
            if type(start) is not type(end):
                raise InvalidDeliveryWindowError("Delivery endpoints require matching precision")
            if isinstance(start, datetime):
                start, end = UTCTimestamp(start).value, UTCTimestamp(end).value
            if end < start:
                raise InvalidDeliveryWindowError("Delivery completion precedes commencement")
