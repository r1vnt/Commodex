"""Occupation time / corridor accrual calculations along an observation path (Section 31.1)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, _normalize_ccy
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import extract_numeric_path

__all__ = (
    "OccupationResult",
    "compute_occupation",
    "OccupationTimePayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class OccupationResult:
    """Exact count and fraction of observations spending time inside a specified range."""

    occupied_steps: int
    total_steps: int
    occupation_fraction: Decimal
    max_consecutive_steps: int


def compute_occupation(
    values: Sequence[Decimal],
    *,
    lower_bound: Decimal | None = None,
    upper_bound: Decimal | None = None,
    include_lower: bool = True,
    include_upper: bool = True,
) -> OccupationResult:
    """Compute exact occupation count, fraction, and max consecutive streak inside a corridor."""
    vs = [_exact_decimal(v, "path_value") for v in values]
    if not vs:
        raise ValueError("Cannot compute occupation on an empty path")
    lo = _exact_decimal(lower_bound, "lower_bound") if lower_bound is not None else None
    hi = _exact_decimal(upper_bound, "upper_bound") if upper_bound is not None else None
    if lo is None and hi is None:
        raise ValueError("compute_occupation requires at least one of lower_bound or upper_bound")
    if lo is not None and hi is not None and lo > hi:
        raise ValueError(f"lower_bound ({lo}) cannot exceed upper_bound ({hi})")

    occupied = 0
    streak = 0
    max_streak = 0
    for v in vs:
        in_lo = True if lo is None else (v >= lo if include_lower else v > lo)
        in_hi = True if hi is None else (v <= hi if include_upper else v < hi)
        if in_lo and in_hi:
            occupied += 1
            streak += 1
            if streak > max_streak:
                max_streak = streak
        else:
            streak = 0

    return OccupationResult(
        occupied_steps=occupied,
        total_steps=len(vs),
        occupation_fraction=Decimal(occupied) / Decimal(len(vs)),
        max_consecutive_steps=max_streak,
    )


@dataclass(frozen=True, kw_only=True)
class OccupationTimePayoff(NonLinearPayoff):
    """Pays ``notional * occupation_fraction`` (or ``rate_per_step * occupied_steps``)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.NON_LINEAR, PayoffCapability.PATH_DEPENDENT, PayoffCapability.SCALAR}
    )

    path_key: str
    currency: str
    lower_bound: Decimal | None = None
    upper_bound: Decimal | None = None
    include_lower: bool = True
    include_upper: bool = True
    notional: Decimal = Decimal("1")
    pay_per_step: bool = False
    expected_length: int | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "path_key", _text(self.path_key, "path_key"))
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        if self.lower_bound is not None:
            object.__setattr__(self, "lower_bound", _exact_decimal(self.lower_bound, "lower_bound"))
        if self.upper_bound is not None:
            object.__setattr__(self, "upper_bound", _exact_decimal(self.upper_bound, "upper_bound"))
        if self.lower_bound is None and self.upper_bound is None:
            raise ValueError("OccupationTimePayoff requires lower_bound or upper_bound")
        object.__setattr__(self, "notional", _exact_decimal(self.notional, "notional"))

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.path_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:path:{self.path_key}",
                dependency_kind="observation_path",
                target_reference=self.path_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        ext = extract_numeric_path(context, self.path_key, expected_length=self.expected_length)
        if not ext.is_complete:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if ext.is_partial else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.path_key,),
            )

        occ = compute_occupation(
            ext.values,
            lower_bound=self.lower_bound,
            upper_bound=self.upper_bound,
            include_lower=self.include_lower,
            include_upper=self.include_upper,
        )
        val = self.notional * (Decimal(occ.occupied_steps) if self.pay_per_step else occ.occupation_fraction)
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=val,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"occupied_steps={occ.occupied_steps}",
                f"total_steps={occ.total_steps}",
                f"max_consecutive={occ.max_consecutive_steps}",
            ),
        )
