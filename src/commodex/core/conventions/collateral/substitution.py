"""Contractual collateral substitution conventions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time

from .enums import CollateralAssetClass, SubstitutionSettlementOrder

__all__ = [
    "CollateralSubstitutionConvention",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _exact_time(value: object, name: str) -> time:
    if type(value) is not time:
        raise TypeError(f"{name} must be an exact datetime.time")
    if value.tzinfo is not None:
        raise ValueError(f"{name} must be a naive wall-clock time; supply timezone separately")
    return value


@dataclass(frozen=True, slots=True)
class CollateralSubstitutionConvention:
    """Contractual rules governing replacement of posted collateral."""

    substitution_permitted: bool = True
    requires_receiver_consent: bool = False
    notice_period_days: int = 1
    notice_is_business_days: bool = True
    notice_cutoff_time: time | None = None
    timezone: str | None = None
    calendar_id: str | None = None
    settlement_order: SubstitutionSettlementOrder = (
        SubstitutionSettlementOrder.NEW_COLLATERAL_FIRST
    )
    requires_equivalent_post_haircut_value: bool = True
    permitted_replacement_classes: tuple[CollateralAssetClass, ...] = ()
    notes: str = ""

    def __post_init__(self) -> None:
        for flag_name in (
            "substitution_permitted",
            "requires_receiver_consent",
            "notice_is_business_days",
            "requires_equivalent_post_haircut_value",
        ):
            if type(getattr(self, flag_name)) is not bool:
                raise TypeError(f"{flag_name} must be bool")
        if isinstance(self.notice_period_days, bool) or not isinstance(
            self.notice_period_days, int
        ):
            raise TypeError("notice_period_days must be an int")
        if self.notice_period_days < 0:
            raise ValueError("notice_period_days must be non-negative")
        if self.notice_cutoff_time is not None:
            _exact_time(self.notice_cutoff_time, "notice_cutoff_time")
        classes = tuple(CollateralAssetClass(c) for c in self.permitted_replacement_classes)
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "timezone", _opt_text(self.timezone, "timezone"))
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        object.__setattr__(
            self, "settlement_order", SubstitutionSettlementOrder(self.settlement_order)
        )
        object.__setattr__(self, "permitted_replacement_classes", classes)
