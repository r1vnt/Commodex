"""Contract-selected delivery labels, intervals and recurring prompt offsets."""

from dataclasses import dataclass
from datetime import date

from ....core.calendar.types import TimeInterval
from ..enums import DeliveryTiming
from ..exceptions import SpotValidationError


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryRule:
    timing: DeliveryTiming
    offset_days: int | None = None
    duration_days: int = 1
    business_days: bool = False
    renewal_days: int | None = None
    window: TimeInterval | None = None
    delivery_date: date | None = None
    on_acceptance: bool = False

    def __post_init__(self):
        object.__setattr__(self, "timing", DeliveryTiming(self.timing))
        for name, minimum in (("offset_days", 0), ("duration_days", 1), ("renewal_days", 1)):
            value = getattr(self, name)
            if value is None and name != "duration_days":
                continue
            if type(value) is not int or value < minimum:
                raise SpotValidationError(f"Invalid {name}")
        if self.window is not None and not isinstance(self.window, TimeInterval):
            raise SpotValidationError("Expected a Calendar TimeInterval")
        if self.delivery_date is not None and type(self.delivery_date) is not date:
            raise SpotValidationError("Expected a delivery date")
        if self.delivery_date and self.window:
            raise SpotValidationError("Choose a delivery date or a window")
        if self.window and self.timing not in (DeliveryTiming.CARGO_WINDOW, DeliveryTiming.CUSTOM):
            raise SpotValidationError("Explicit windows require cargo or custom timing")
        if self.delivery_date and self.timing != DeliveryTiming.CUSTOM:
            raise SpotValidationError("Explicit dates require custom timing")
        if self.renewal_days and self.timing != DeliveryTiming.ROLLING_SPOT:
            raise SpotValidationError("Renewals require rolling spot timing")
        if self.on_acceptance and self.timing != DeliveryTiming.IMMEDIATE:
            raise SpotValidationError("Acceptance anchoring requires immediate timing")
        if self.timing not in (DeliveryTiming.PROMPT, DeliveryTiming.DAY_AHEAD, DeliveryTiming.ROLLING_SPOT):
            if self.offset_days is not None or self.business_days or self.duration_days != 1:
                raise SpotValidationError("This delivery timing does not take configurable offsets")
        if self.timing == DeliveryTiming.DAY_AHEAD and self.offset_days == 0:
            raise SpotValidationError("Day-ahead delivery requires a subsequent day")
