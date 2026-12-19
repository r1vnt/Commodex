"""Per-period / daily swing volume, ramp-rate, and step-increment constraints (Section 20.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal

__all__ = (
    "DailySwingConstraint",
    "DailyConstraintCheck",
    "compute_daily_feasible_bounds",
    "check_daily_constraint",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class DailySwingConstraint:
    """Contractual per-period volume bounds ``[q_min, q_max]`` and maximum rate changes (ramp up/down)."""

    min_quantity: Decimal = Decimal("0")
    max_quantity: Decimal
    baseline_quantity: Decimal | None = None
    max_ramp_up: Decimal | None = None
    max_ramp_down: Decimal | None = None
    step_increment: Decimal | None = None

    def __post_init__(self) -> None:
        lo = _exact_decimal(self.min_quantity, "min_quantity")
        hi = _exact_decimal(self.max_quantity, "max_quantity")
        if lo < Decimal("0"):
            raise ValueError(f"min_quantity must be >= 0 (got {lo})")
        if hi < lo:
            raise ValueError(f"max_quantity ({hi}) cannot be less than min_quantity ({lo})")
        object.__setattr__(self, "min_quantity", lo)
        object.__setattr__(self, "max_quantity", hi)

        if self.baseline_quantity is not None:
            bq = _exact_decimal(self.baseline_quantity, "baseline_quantity")
            if bq < lo or bq > hi:
                raise ValueError(f"baseline_quantity ({bq}) must lie within [{lo}, {hi}]")
            object.__setattr__(self, "baseline_quantity", bq)

        if self.max_ramp_up is not None:
            ru = _exact_decimal(self.max_ramp_up, "max_ramp_up")
            if ru < Decimal("0"):
                raise ValueError("max_ramp_up must be >= 0")
            object.__setattr__(self, "max_ramp_up", ru)

        if self.max_ramp_down is not None:
            rd = _exact_decimal(self.max_ramp_down, "max_ramp_down")
            if rd < Decimal("0"):
                raise ValueError("max_ramp_down must be >= 0")
            object.__setattr__(self, "max_ramp_down", rd)

        if self.step_increment is not None:
            si = _exact_decimal(self.step_increment, "step_increment")
            if si <= Decimal("0"):
                raise ValueError("step_increment must be > 0")
            object.__setattr__(self, "step_increment", si)


@dataclass(frozen=True, slots=True, kw_only=True)
class DailyConstraintCheck:
    """Feasibility verification outcome for a single period's nominated/exercised quantity ``q_t``."""

    is_feasible: bool
    feasible_min: Decimal
    feasible_max: Decimal
    ramp_violation_magnitude: Decimal = Decimal("0")
    under_min_magnitude: Decimal = Decimal("0")
    over_max_magnitude: Decimal = Decimal("0")
    violations: tuple[str, ...] = ()


def compute_daily_feasible_bounds(
    constraint: DailySwingConstraint,
    *,
    last_quantity: Decimal | None = None,
) -> tuple[Decimal, Decimal]:
    """Compute effective ``(feasible_min, feasible_max)`` tightening daily bounds by prior-step ramp limits."""
    lo = constraint.min_quantity
    hi = constraint.max_quantity
    if last_quantity is not None:
        lq = _exact_decimal(last_quantity, "last_quantity")
        if constraint.max_ramp_down is not None:
            lo = max(lo, lq - constraint.max_ramp_down)
        if constraint.max_ramp_up is not None:
            hi = min(hi, lq + constraint.max_ramp_up)
    return lo, hi


def check_daily_constraint(
    quantity: Decimal,
    constraint: DailySwingConstraint,
    *,
    last_quantity: Decimal | None = None,
) -> DailyConstraintCheck:
    """Verify ``q_t`` against daily min/max, ramp-up/ramp-down, and discrete step-increment rules."""
    q = _exact_decimal(quantity, "quantity")
    lo, hi = compute_daily_feasible_bounds(constraint, last_quantity=last_quantity)
    violations: list[str] = []
    under_min = Decimal("0")
    over_max = Decimal("0")
    ramp_viol = Decimal("0")

    if q < constraint.min_quantity:
        under_min = constraint.min_quantity - q
        violations.append(f"BELOW_DAILY_MIN: q={q} < {constraint.min_quantity}")
    if q > constraint.max_quantity:
        over_max = q - constraint.max_quantity
        violations.append(f"ABOVE_DAILY_MAX: q={q} > {constraint.max_quantity}")

    if last_quantity is not None:
        lq = _exact_decimal(last_quantity, "last_quantity")
        delta = q - lq
        if constraint.max_ramp_up is not None and delta > constraint.max_ramp_up:
            ramp_viol = delta - constraint.max_ramp_up
            violations.append(f"RAMP_UP_EXCEEDED: delta={delta} > {constraint.max_ramp_up}")
        if constraint.max_ramp_down is not None and (-delta) > constraint.max_ramp_down:
            ramp_viol = (-delta) - constraint.max_ramp_down
            violations.append(f"RAMP_DOWN_EXCEEDED: drop={-delta} > {constraint.max_ramp_down}")

    if constraint.step_increment is not None:
        offset = q - constraint.min_quantity
        if offset % constraint.step_increment != Decimal("0"):
            violations.append(f"INVALID_STEP_INCREMENT: q={q} not aligned to step {constraint.step_increment}")

    return DailyConstraintCheck(
        is_feasible=(len(violations) == 0),
        feasible_min=lo,
        feasible_max=hi,
        ramp_violation_magnitude=ramp_viol,
        under_min_magnitude=under_min,
        over_max_magnitude=over_max,
        violations=tuple(violations),
    )
