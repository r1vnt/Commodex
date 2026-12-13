"""Interim variation uses an independently versioned Core convention."""

from ....core.conventions.settlement import SettlementConvention
from .enums import SettlementEvent


def validate_variation(convention: SettlementConvention) -> None:
    if not isinstance(convention, SettlementConvention):
        raise TypeError("Expected a Core SettlementConvention for variation")
    if convention.event not in (SettlementEvent.DAILY_VARIATION, SettlementEvent.INTRADAY_VARIATION):
        raise ValueError("Interim settlement requires a variation event")
