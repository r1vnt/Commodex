"""Contractual delivery quantity tolerances (operational and option tolerance bands)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import cast

from .enums import ToleranceOptionHolder

__all__ = [
    "DeliveryToleranceConvention",
    "ToleranceEvaluation",
    "evaluate_delivery_tolerance",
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
class DeliveryToleranceConvention:
    """Permitted quantity deviation band around contracted delivery quantity."""

    under_fraction: Decimal | None = None
    over_fraction: Decimal | None = None
    under_quantity: Decimal | None = None
    over_quantity: Decimal | None = None
    quantity_unit: str | None = None
    option_holder: ToleranceOptionHolder | str = ToleranceOptionHolder.OPERATIONAL
    pricing_within_tolerance: str = "contract_price"
    description: str = ""

    def __post_init__(self) -> None:
        for attr in ("under_fraction", "over_fraction", "under_quantity", "over_quantity"):
            val = getattr(self, attr)
            if val is not None:
                object.__setattr__(self, attr, _decimal(val, attr, allow_negative=False))
        if self.under_fraction is not None and self.under_fraction > Decimal(1):
            raise ValueError("under_fraction cannot exceed 1")
        object.__setattr__(self, "quantity_unit", _opt_text(self.quantity_unit, "quantity_unit"))
        object.__setattr__(self, "option_holder", ToleranceOptionHolder(self.option_holder))
        if not isinstance(self.pricing_within_tolerance, str) or not self.pricing_within_tolerance.strip():
            raise ValueError("pricing_within_tolerance cannot be blank")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

    @classmethod
    def symmetric_fraction(
        cls,
        fraction: Decimal,
        *,
        option_holder: ToleranceOptionHolder | str = ToleranceOptionHolder.SELLER,
        pricing_within_tolerance: str = "contract_price",
        description: str = "",
    ) -> DeliveryToleranceConvention:
        """Create a symmetric ``+/- fraction`` tolerance (e.g., ``+/- 5%`` or ``+/- 10%``)."""
        return cls(
            under_fraction=fraction,
            over_fraction=fraction,
            option_holder=option_holder,
            pricing_within_tolerance=pricing_within_tolerance,
            description=description,
        )

    @classmethod
    def exact(cls) -> DeliveryToleranceConvention:
        """Create a zero-tolerance convention requiring exact contracted quantity."""
        return cls(
            under_fraction=Decimal(0),
            over_fraction=Decimal(0),
            option_holder=ToleranceOptionHolder.OPERATIONAL,
            description="Exact delivery quantity required",
        )


@dataclass(frozen=True, slots=True)
class ToleranceEvaluation:
    """Result of comparing delivered quantity against contracted quantity and tolerance bounds."""

    contracted_quantity: Decimal
    delivered_quantity: Decimal
    min_permitted_quantity: Decimal
    max_permitted_quantity: Decimal
    variance: Decimal
    within_tolerance: bool
    shortfall_beyond_tolerance: Decimal
    excess_beyond_tolerance: Decimal


def evaluate_delivery_tolerance(
    convention: DeliveryToleranceConvention,
    *,
    contracted_quantity: Decimal | int,
    delivered_quantity: Decimal | int,
) -> ToleranceEvaluation:
    """Evaluate whether ``delivered_quantity`` lies within ``convention`` tolerance bounds."""
    if not isinstance(convention, DeliveryToleranceConvention):
        raise TypeError("convention must be a DeliveryToleranceConvention")
    contracted = _decimal(contracted_quantity, "contracted_quantity", allow_negative=False)
    delivered = _decimal(delivered_quantity, "delivered_quantity", allow_negative=False)

    under_limits: list[Decimal] = []
    if convention.under_fraction is not None:
        under_limits.append(contracted * convention.under_fraction)
    if convention.under_quantity is not None:
        under_limits.append(convention.under_quantity)
    allowed_under = min(under_limits) if under_limits else Decimal(0)

    over_limits: list[Decimal] = []
    if convention.over_fraction is not None:
        over_limits.append(contracted * convention.over_fraction)
    if convention.over_quantity is not None:
        over_limits.append(convention.over_quantity)
    allowed_over = min(over_limits) if over_limits else Decimal(0)

    min_qty = max(Decimal(0), contracted - allowed_under)
    max_qty = contracted + allowed_over
    shortfall_excess = max(Decimal(0), min_qty - delivered)
    overage_excess = max(Decimal(0), delivered - max_qty)
    within = min_qty <= delivered <= max_qty

    return ToleranceEvaluation(
        contracted_quantity=contracted,
        delivered_quantity=delivered,
        min_permitted_quantity=min_qty,
        max_permitted_quantity=max_qty,
        variance=delivered - contracted,
        within_tolerance=within,
        shortfall_beyond_tolerance=shortfall_excess,
        excess_beyond_tolerance=overage_excess,
    )
