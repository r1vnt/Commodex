"""Inclusive contractual dates for a single handover election."""

from dataclasses import dataclass, replace
from datetime import date

from ..exceptions import ForwardValidationError


@dataclass(frozen=True, slots=True)
class DeliveryWindow:
    start: date
    end: date

    def __post_init__(self):
        if type(self.start) is not date or type(self.end) is not date or self.end < self.start:
            raise ForwardValidationError("Invalid forward delivery window")

    def validate(self, day):
        if type(day) is not date or not self.start <= day <= self.end:
            raise ForwardValidationError("Delivery election outside the contractual window")


def window(contract, start, end):
    return replace(contract, delivery_window=DeliveryWindow(start, end))
