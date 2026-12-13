"""Instalment and milestone payment schedule conventions."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from ..enums import RoundingMode
from ..settlement.rounding import round_decimal
from .enums import PaymentAnchorType
from .payment_lags import PaymentLagRule

__all__ = [
    "InstalmentMilestone",
    "InstalmentScheduleConvention",
    "allocate_instalment_amounts",
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _decimal(
    value: object,
    name: str,
    *,
    allow_negative: bool = False,
    allow_zero: bool = False,
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and result < 0:
        raise ValueError(f"{name} cannot be negative")
    if not allow_zero and result == 0:
        raise ValueError(f"{name} must be positive")
    return result


@dataclass(frozen=True, slots=True)
class InstalmentMilestone:
    """One scheduled tranche or milestone in an instalment payment plan."""

    milestone_id: str
    fraction: Decimal
    anchor: PaymentAnchorType | str
    lag_rule: PaymentLagRule
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "milestone_id", _text(self.milestone_id, "milestone_id"))
        frac = _decimal(self.fraction, "fraction")
        if frac > Decimal(1):
            raise ValueError("InstalmentMilestone fraction cannot exceed 1")
        object.__setattr__(self, "fraction", frac)
        object.__setattr__(self, "anchor", PaymentAnchorType(self.anchor))
        if not isinstance(self.lag_rule, PaymentLagRule):
            raise TypeError("lag_rule must be a PaymentLagRule")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


@dataclass(frozen=True, slots=True)
class InstalmentScheduleConvention:
    """Multiple scheduled milestone payments summing exactly to 100% of total value."""

    milestones: Iterable[InstalmentMilestone]
    require_full_allocation: bool = True
    description: str = ""

    def __post_init__(self) -> None:
        items = tuple(self.milestones)
        if len(items) < 2:
            raise ValueError("InstalmentScheduleConvention requires at least two milestones")
        if not all(isinstance(m, InstalmentMilestone) for m in items):
            raise TypeError("milestones must contain InstalmentMilestone instances")
        if len({m.milestone_id for m in items}) != len(items):
            raise ValueError("Duplicate milestone_id in InstalmentScheduleConvention")
        if type(self.require_full_allocation) is not bool:
            raise TypeError("require_full_allocation must be a bool")
        total = sum((m.fraction for m in items), Decimal(0))
        if self.require_full_allocation and total != Decimal(1):
            raise ValueError(
                f"InstalmentMilestone fractions must sum to 1 when require_full_allocation=True, got {total}"
            )
        if total > Decimal(1):
            raise ValueError(f"InstalmentMilestone fractions cannot exceed 1, got {total}")
        object.__setattr__(self, "milestones", items)
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


def allocate_instalment_amounts(
    total_amount: Decimal | int,
    schedule: InstalmentScheduleConvention,
    *,
    decimal_places: int | None = 2,
    rounding_mode: RoundingMode | str = RoundingMode.HALF_UP,
) -> tuple[tuple[str, Decimal], ...]:
    """Allocate ``total_amount`` across milestones, placing any rounding residual on the final milestone."""
    if not isinstance(schedule, InstalmentScheduleConvention):
        raise TypeError("schedule must be an InstalmentScheduleConvention")
    total = _decimal(total_amount, "total_amount", allow_zero=True)
    mode = RoundingMode(rounding_mode)

    allocated: list[tuple[str, Decimal]] = []
    running = Decimal(0)
    last_idx = len(schedule.milestones) - 1
    for idx, ms in enumerate(schedule.milestones):
        if idx == last_idx and schedule.require_full_allocation and decimal_places is not None:
            rounded_total = round_decimal(total, mode=mode, decimal_places=decimal_places)
            amt = rounded_total - running
        else:
            raw = total * ms.fraction
            amt = (
                round_decimal(raw, mode=mode, decimal_places=decimal_places)
                if decimal_places is not None
                else raw
            )
            running += amt
        allocated.append((ms.milestone_id, amt))
    return tuple(allocated)
