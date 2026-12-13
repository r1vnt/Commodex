"""Delivery profile selection is delegated to Calendar."""

from ....core.calendar.delivery_periods import delivery_schedule
from ....core.calendar.periods.types import DeliveryProfile

__all__ = ["DeliveryProfile", "delivery_schedule"]
