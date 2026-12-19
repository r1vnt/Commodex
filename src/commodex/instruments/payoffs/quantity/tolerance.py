"""Contractual quantity tolerance band ``Q_min = Q_0*(1 - tau)``, ``Q_max = Q_0*(1 + tau)`` (Section 19.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ..primitives.dimensional import validate_unit_string
from ..primitives.types import _exact_decimal
from .base import BaseQuantityPayoff, QuantityBasis, QuantityEvaluation

__all__ = (
    "ToleranceStatus",
    "QuantityToleranceBand",
    "ToleranceCheckResult",
    "compute_tolerance_band",
    "evaluate_quantity_tolerance",
    "ToleranceQuantityPayoff",
)


class ToleranceStatus(StrEnum):
    """Classification of an observed quantity relative to ``[Q_min, Q_max]``."""

    WITHIN_TOLERANCE = "within_tolerance"
    BELOW_MINIMUM = "below_minimum"
    ABOVE_MAXIMUM = "above_maximum"


@dataclass(frozen=True, slots=True, kw_only=True)
class QuantityToleranceBand:
    """Explicit tolerance envelope ``[Q_min, Q_max]`` around base contractual quantity ``Q_0``."""

    base_quantity: Decimal
    lower_tolerance: Decimal
    upper_tolerance: Decimal
    min_quantity: Decimal
    max_quantity: Decimal
    unit: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ToleranceCheckResult:
    """Detailed tolerance evaluation separating eligible, deficiency, and excess quantities."""

    status: ToleranceStatus
    observed_quantity: Decimal
    eligible_quantity: Decimal  # Clamped to [Q_min, Q_max] when outside tolerance
    deficiency_quantity: Decimal  # max(Q_min - observed, 0)
    excess_quantity: Decimal  # max(observed - Q_max, 0)
    band: QuantityToleranceBand


def compute_tolerance_band(
    base_quantity: Decimal,
    tolerance: Decimal,
    *,
    upper_tolerance: Decimal | None = None,
    unit: str = "1",
) -> QuantityToleranceBand:
    """Compute symmetric ``Q_0*(1 +/- tau)`` or asymmetric ``[Q_0*(1 - tau_lo), Q_0*(1 + tau_hi)]`` band."""
    q0 = _exact_decimal(base_quantity, "base_quantity")
    if q0 < Decimal("0"):
        raise ValueError(f"base_quantity must be >= 0 (got {q0})")
    lo_t = _exact_decimal(tolerance, "tolerance")
    hi_t = _exact_decimal(upper_tolerance, "upper_tolerance") if upper_tolerance is not None else lo_t
    if lo_t < Decimal("0") or lo_t > Decimal("1"):
        raise ValueError(f"lower tolerance must lie in [0, 1] (got {lo_t})")
    if hi_t < Decimal("0"):
        raise ValueError(f"upper tolerance must be >= 0 (got {hi_t})")
    validate_unit_string(unit)
    return QuantityToleranceBand(
        base_quantity=q0,
        lower_tolerance=lo_t,
        upper_tolerance=hi_t,
        min_quantity=q0 * (Decimal("1") - lo_t),
        max_quantity=q0 * (Decimal("1") + hi_t),
        unit=unit,
    )


def evaluate_quantity_tolerance(
    observed_quantity: Decimal,
    band: QuantityToleranceBand,
) -> ToleranceCheckResult:
    """Classify ``observed_quantity`` against ``band`` and compute deficiency and excess volumes."""
    obs = _exact_decimal(observed_quantity, "observed_quantity")
    if obs < Decimal("0"):
        raise ValueError(f"observed_quantity must be >= 0 (got {obs})")
    if obs < band.min_quantity:
        return ToleranceCheckResult(
            status=ToleranceStatus.BELOW_MINIMUM,
            observed_quantity=obs,
            eligible_quantity=obs,
            deficiency_quantity=band.min_quantity - obs,
            excess_quantity=Decimal("0"),
            band=band,
        )
    if obs > band.max_quantity:
        return ToleranceCheckResult(
            status=ToleranceStatus.ABOVE_MAXIMUM,
            observed_quantity=obs,
            eligible_quantity=band.max_quantity,
            deficiency_quantity=Decimal("0"),
            excess_quantity=obs - band.max_quantity,
            band=band,
        )
    return ToleranceCheckResult(
        status=ToleranceStatus.WITHIN_TOLERANCE,
        observed_quantity=obs,
        eligible_quantity=obs,
        deficiency_quantity=Decimal("0"),
        excess_quantity=Decimal("0"),
        band=band,
    )


@dataclass(frozen=True, kw_only=True)
class ToleranceQuantityPayoff(BaseQuantityPayoff):
    """Evaluates an inner quantity against a contractual tolerance band ``[Q_0*(1-tau), Q_0*(1+tau)]``."""

    inner_quantity: BaseQuantityPayoff
    base_quantity: Decimal
    tolerance: Decimal
    upper_tolerance: Decimal | None = None
    cap_at_max_tolerance: bool = True

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.inner_quantity, BaseQuantityPayoff):
            raise TypeError("inner_quantity must be a BaseQuantityPayoff")
        if self.inner_quantity.quantity_unit != self.quantity_unit:
            raise ValueError("inner_quantity unit must match quantity_unit")
        # Validate band parameters eagerly
        compute_tolerance_band(
            self.base_quantity,
            self.tolerance,
            upper_tolerance=self.upper_tolerance,
            unit=self.quantity_unit,
        )

    @property
    def tolerance_band(self) -> QuantityToleranceBand:
        return compute_tolerance_band(
            self.base_quantity,
            self.tolerance,
            upper_tolerance=self.upper_tolerance,
            unit=self.quantity_unit,
        )

    def check_tolerance(self, context: Any) -> ToleranceCheckResult | None:
        inner = self.inner_quantity.resolve_quantity(context)
        if not inner.is_complete or inner.quantity is None:
            return None
        return evaluate_quantity_tolerance(inner.quantity, self.tolerance_band)

    def resolve_quantity(self, context: Any) -> QuantityEvaluation:
        inner = self.inner_quantity.resolve_quantity(context)
        if not inner.is_complete or inner.quantity is None:
            return QuantityEvaluation(
                is_complete=False,
                is_partial=inner.is_partial,
                unit=self.quantity_unit,
                basis=QuantityBasis.TOLERANCE,
                unresolved=inner.unresolved,
            )
        chk = evaluate_quantity_tolerance(inner.quantity, self.tolerance_band)
        out_qty = chk.eligible_quantity if self.cap_at_max_tolerance else chk.observed_quantity
        return QuantityEvaluation(
            is_complete=True,
            quantity=out_qty,
            unit=self.quantity_unit,
            basis=QuantityBasis.TOLERANCE,
            diagnostics=(
                f"tolerance_status={chk.status.value}",
                f"min_quantity={format(chk.band.min_quantity.normalize(), 'f')}",
                f"max_quantity={format(chk.band.max_quantity.normalize(), 'f')}",
                f"deficiency_quantity={format(chk.deficiency_quantity.normalize(), 'f')}",
                f"excess_quantity={format(chk.excess_quantity.normalize(), 'f')}",
            ),
        )
