"""Contractual treatment of scheduled versus delivered physical quantity imbalances."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import cast

from .enums import ImbalanceTreatment

__all__ = [
    "ImbalanceConvention",
    "ImbalanceEvaluation",
    "evaluate_delivery_imbalance",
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


def _decimal(value: object, name: str, *, allow_negative: bool = False) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and result < 0:
        raise ValueError(f"{name} cannot be negative")
    return result


@dataclass(frozen=True, slots=True)
class ImbalanceConvention:
    """Contractual rules governing under-delivery and over-delivery imbalances."""

    under_delivery_treatment: ImbalanceTreatment | str = ImbalanceTreatment.CASH_OUT
    over_delivery_treatment: ImbalanceTreatment | str = ImbalanceTreatment.CASH_OUT
    deadband_fraction: Decimal = Decimal(0)
    deadband_quantity: Decimal | None = None
    imbalance_price_reference: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "under_delivery_treatment",
            ImbalanceTreatment(self.under_delivery_treatment),
        )
        object.__setattr__(
            self,
            "over_delivery_treatment",
            ImbalanceTreatment(self.over_delivery_treatment),
        )
        object.__setattr__(
            self, "deadband_fraction", _decimal(self.deadband_fraction, "deadband_fraction")
        )
        if self.deadband_quantity is not None:
            object.__setattr__(
                self, "deadband_quantity", _decimal(self.deadband_quantity, "deadband_quantity")
            )
        object.__setattr__(
            self,
            "imbalance_price_reference",
            _opt_text(self.imbalance_price_reference, "imbalance_price_reference"),
        )
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


@dataclass(frozen=True, slots=True)
class ImbalanceEvaluation:
    """Structured comparison between scheduled and delivered physical quantity."""

    scheduled_quantity: Decimal
    delivered_quantity: Decimal
    imbalance_quantity: Decimal
    direction: str
    within_deadband: bool
    applicable_treatment: ImbalanceTreatment | None
    imbalance_price_reference: str | None = None


def evaluate_delivery_imbalance(
    convention: ImbalanceConvention,
    *,
    scheduled_quantity: Decimal | int,
    delivered_quantity: Decimal | int,
) -> ImbalanceEvaluation:
    """Determine imbalance direction, deadband compliance, and contractual treatment."""
    if not isinstance(convention, ImbalanceConvention):
        raise TypeError("convention must be an ImbalanceConvention")
    scheduled = _decimal(scheduled_quantity, "scheduled_quantity")
    delivered = _decimal(delivered_quantity, "delivered_quantity")
    diff = delivered - scheduled

    deadband_limits = [scheduled * convention.deadband_fraction]
    if convention.deadband_quantity is not None:
        deadband_limits.append(convention.deadband_quantity)
    deadband = min(deadband_limits)
    within = abs(diff) <= deadband

    if diff == 0:
        direction = "balanced"
        treatment: ImbalanceTreatment | None = None
    elif diff < 0:
        direction = "under_delivery"
        treatment = (
            ImbalanceTreatment.TOLERANCE_WAIVER
            if within
            else cast(ImbalanceTreatment, convention.under_delivery_treatment)
        )
    else:
        direction = "over_delivery"
        treatment = (
            ImbalanceTreatment.TOLERANCE_WAIVER
            if within
            else cast(ImbalanceTreatment, convention.over_delivery_treatment)
        )

    return ImbalanceEvaluation(
        scheduled_quantity=scheduled,
        delivered_quantity=delivered,
        imbalance_quantity=diff,
        direction=direction,
        within_deadband=within,
        applicable_treatment=treatment,
        imbalance_price_reference=convention.imbalance_price_reference,
    )
