"""Contractual quantity tolerances (symmetric, asymmetric, absolute, and option allocation).

For a symmetric percentage tolerance ``tau`` around nominal quantity ``Q_0``:

    Q_min = Q_0 * (1 - tau)
    Q_max = Q_0 * (1 + tau)

Also supports asymmetric percentage tolerances, absolute quantity tolerances,
and explicit contractual allocation of the tolerance option to the buyer,
seller, mutual agreement, or operational shipping limits.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

__all__ = [
    "QuantityToleranceBounds",
    "QuantityToleranceEvaluation",
    "QuantityToleranceOptionHolder",
    "QuantityToleranceRule",
    "compute_tolerance_bounds",
    "evaluate_quantity_tolerance",
]


class QuantityToleranceOptionHolder(StrEnum):
    """Contractual allocation of the quantity tolerance option."""

    SELLER = "seller"
    BUYER = "buyer"
    MUTUAL = "mutual"
    OPERATIONAL = "operational"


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
class QuantityToleranceRule:
    """Symmetric, asymmetric, or absolute contractual quantity tolerance specification."""

    under_fraction: Decimal | None = None
    over_fraction: Decimal | None = None
    under_quantity: Decimal | None = None
    over_quantity: Decimal | None = None
    quantity_unit: str | None = None
    option_holder: QuantityToleranceOptionHolder | str = QuantityToleranceOptionHolder.SELLER
    description: str = ""

    def __post_init__(self) -> None:
        for attr in ("under_fraction", "over_fraction", "under_quantity", "over_quantity"):
            val = getattr(self, attr)
            if val is not None:
                object.__setattr__(self, attr, _decimal(val, attr, allow_negative=False))
        if self.under_fraction is not None and self.under_fraction > Decimal(1):
            raise ValueError("under_fraction cannot exceed 1")
        if (
            self.under_fraction is None
            and self.over_fraction is None
            and self.under_quantity is None
            and self.over_quantity is None
        ):
            raise ValueError("QuantityToleranceRule requires at least one tolerance bound")
        object.__setattr__(self, "quantity_unit", _opt_text(self.quantity_unit, "quantity_unit"))
        object.__setattr__(
            self, "option_holder", QuantityToleranceOptionHolder(self.option_holder)
        )
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

    @classmethod
    def symmetric_percentage(
        cls,
        tau: Decimal,
        *,
        option_holder: QuantityToleranceOptionHolder | str = QuantityToleranceOptionHolder.SELLER,
        quantity_unit: str | None = None,
        description: str = "",
    ) -> QuantityToleranceRule:
        """Create a symmetric ``+/- tau`` tolerance: ``Q_min = Q_0*(1-tau)``, ``Q_max = Q_0*(1+tau)``."""
        return cls(
            under_fraction=tau,
            over_fraction=tau,
            quantity_unit=quantity_unit,
            option_holder=option_holder,
            description=description,
        )

    @classmethod
    def asymmetric_percentage(
        cls,
        *,
        under_fraction: Decimal,
        over_fraction: Decimal,
        option_holder: QuantityToleranceOptionHolder | str = QuantityToleranceOptionHolder.SELLER,
        quantity_unit: str | None = None,
        description: str = "",
    ) -> QuantityToleranceRule:
        """Create an asymmetric percentage tolerance (e.g. ``-2% / +5%``)."""
        return cls(
            under_fraction=under_fraction,
            over_fraction=over_fraction,
            quantity_unit=quantity_unit,
            option_holder=option_holder,
            description=description,
        )

    @classmethod
    def absolute(
        cls,
        *,
        under_quantity: Decimal | int,
        over_quantity: Decimal | int | None = None,
        quantity_unit: str | None = None,
        option_holder: QuantityToleranceOptionHolder | str = QuantityToleranceOptionHolder.SELLER,
        description: str = "",
    ) -> QuantityToleranceRule:
        """Create an absolute quantity tolerance (symmetric if ``over_quantity`` is omitted)."""
        return cls(
            under_quantity=under_quantity,
            over_quantity=under_quantity if over_quantity is None else over_quantity,
            quantity_unit=quantity_unit,
            option_holder=option_holder,
            description=description,
        )


@dataclass(frozen=True, slots=True)
class QuantityToleranceBounds:
    """Resolved ``(min_quantity, nominal_quantity, max_quantity)`` tolerance band."""

    nominal_quantity: Decimal
    min_quantity: Decimal
    max_quantity: Decimal
    option_holder: QuantityToleranceOptionHolder
    quantity_unit: str | None = None


@dataclass(frozen=True, slots=True)
class QuantityToleranceEvaluation:
    """Evaluation of an actual/delivered quantity against contractual tolerance bounds."""

    bounds: QuantityToleranceBounds
    actual_quantity: Decimal
    variance: Decimal
    within_tolerance: bool
    shortfall_below_min: Decimal
    excess_above_max: Decimal


def compute_tolerance_bounds(
    nominal_quantity: Decimal | int,
    rule: QuantityToleranceRule,
) -> QuantityToleranceBounds:
    """Compute ``Q_min`` and ``Q_max`` around ``nominal_quantity`` per ``rule``."""
    if not isinstance(rule, QuantityToleranceRule):
        raise TypeError("rule must be a QuantityToleranceRule")
    q0 = _decimal(nominal_quantity, "nominal_quantity", allow_negative=False)

    under_caps: list[Decimal] = []
    if rule.under_fraction is not None:
        under_caps.append(q0 * rule.under_fraction)
    if rule.under_quantity is not None:
        under_caps.append(rule.under_quantity)
    allowed_under = min(under_caps) if under_caps else Decimal(0)

    over_caps: list[Decimal] = []
    if rule.over_fraction is not None:
        over_caps.append(q0 * rule.over_fraction)
    if rule.over_quantity is not None:
        over_caps.append(rule.over_quantity)
    allowed_over = min(over_caps) if over_caps else Decimal(0)

    return QuantityToleranceBounds(
        nominal_quantity=q0,
        min_quantity=max(Decimal(0), q0 - allowed_under),
        max_quantity=q0 + allowed_over,
        option_holder=QuantityToleranceOptionHolder(rule.option_holder),
        quantity_unit=rule.quantity_unit,
    )


def evaluate_quantity_tolerance(
    nominal_quantity: Decimal | int,
    actual_quantity: Decimal | int,
    rule: QuantityToleranceRule,
) -> QuantityToleranceEvaluation:
    """Check whether ``actual_quantity`` falls inside the tolerance band around ``nominal_quantity``."""
    bounds = compute_tolerance_bounds(nominal_quantity, rule)
    actual = _decimal(actual_quantity, "actual_quantity", allow_negative=False)
    shortfall = max(Decimal(0), bounds.min_quantity - actual)
    excess = max(Decimal(0), actual - bounds.max_quantity)
    return QuantityToleranceEvaluation(
        bounds=bounds,
        actual_quantity=actual,
        variance=actual - bounds.nominal_quantity,
        within_tolerance=bounds.min_quantity <= actual <= bounds.max_quantity,
        shortfall_below_min=shortfall,
        excess_above_max=excess,
    )
