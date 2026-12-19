"""Running extrema (maximum, minimum, peak-to-trough drawdown, runup) for path-dependent payoffs (Section 31.1)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, _normalize_ccy
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import extract_numeric_path

__all__ = (
    "ExtremaKind",
    "PathExtremaResult",
    "compute_running_extrema",
    "RunningExtremaPayoff",
)


class ExtremaKind(StrEnum):
    MAXIMUM = "maximum"
    MINIMUM = "minimum"
    SPREAD = "spread"  # max - min
    MAX_DRAWDOWN = "max_drawdown"
    MAX_RUNUP = "max_runup"


@dataclass(frozen=True, slots=True, kw_only=True)
class PathExtremaResult:
    """Running extrema summary across an ordered observation path."""

    running_max: Decimal
    running_min: Decimal
    max_index: int
    min_index: int
    max_drawdown: Decimal
    max_runup: Decimal
    observation_count: int

    @property
    def range_spread(self) -> Decimal:
        return self.running_max - self.running_min


def compute_running_extrema(values: Sequence[Decimal]) -> PathExtremaResult:
    """Compute exact running maximum, minimum, drawdown, and runup along ``values``."""
    vs = [_exact_decimal(v, "path_value") for v in values]
    if not vs:
        raise ValueError("Cannot compute running extrema on an empty path")
    hi = vs[0]
    lo = vs[0]
    hi_idx = 0
    lo_idx = 0
    peak = vs[0]
    trough = vs[0]
    max_dd = Decimal("0")
    max_ru = Decimal("0")
    for idx, v in enumerate(vs):
        if v > hi:
            hi = v
            hi_idx = idx
        if v < lo:
            lo = v
            lo_idx = idx
        if v > peak:
            peak = v
        if peak - v > max_dd:
            max_dd = peak - v
        if v < trough:
            trough = v
        if v - trough > max_ru:
            max_ru = v - trough
    return PathExtremaResult(
        running_max=hi,
        running_min=lo,
        max_index=hi_idx,
        min_index=lo_idx,
        max_drawdown=max_dd,
        max_runup=max_ru,
        observation_count=len(vs),
    )


@dataclass(frozen=True, kw_only=True)
class RunningExtremaPayoff(NonLinearPayoff):
    """Payoff referencing running path extrema (max, min, range spread, drawdown, or runup)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.NON_LINEAR, PayoffCapability.PATH_DEPENDENT, PayoffCapability.SCALAR}
    )

    path_key: str
    extrema_kind: ExtremaKind
    currency: str
    strike: Decimal | None = None
    quantity: Decimal = Decimal("1")
    is_option: bool = False
    is_put: bool = False
    expected_length: int | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "path_key", _text(self.path_key, "path_key"))
        ek = self.extrema_kind if isinstance(self.extrema_kind, ExtremaKind) else ExtremaKind(str(self.extrema_kind))
        object.__setattr__(self, "extrema_kind", ek)
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        if self.strike is not None:
            object.__setattr__(self, "strike", _exact_decimal(self.strike, "strike"))
        object.__setattr__(self, "quantity", _exact_decimal(self.quantity, "quantity"))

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
                diagnostics=(f"observed_points={len(ext.values)}",),
            )

        res = compute_running_extrema(ext.values)
        stat_map = {
            ExtremaKind.MAXIMUM: res.running_max,
            ExtremaKind.MINIMUM: res.running_min,
            ExtremaKind.SPREAD: res.range_spread,
            ExtremaKind.MAX_DRAWDOWN: res.max_drawdown,
            ExtremaKind.MAX_RUNUP: res.max_runup,
        }
        stat = stat_map[self.extrema_kind]
        if self.strike is not None:
            diff = (self.strike - stat) if self.is_put else (stat - self.strike)
            val = self.quantity * (max(diff, Decimal("0")) if self.is_option else diff)
        else:
            val = self.quantity * stat
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=val,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"extrema_kind={self.extrema_kind.value}",
                f"running_max={res.running_max}",
                f"running_min={res.running_min}",
            ),
        )
