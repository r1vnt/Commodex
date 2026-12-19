"""Running (expanding-window) weighted and unweighted path averages (Section 31.1)."""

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
    "RunningAverageResult",
    "compute_running_average",
    "RunningAveragePayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RunningAverageResult:
    """Expanding-window running average sequence and terminal average."""

    running_averages: tuple[Decimal, ...]
    final_average: Decimal
    weighted_sum: Decimal
    total_weight: Decimal
    observation_count: int


def compute_running_average(
    values: Sequence[Decimal],
    *,
    weights: Sequence[Decimal] | None = None,
    prior_weighted_sum: Decimal = Decimal("0"),
    prior_total_weight: Decimal = Decimal("0"),
) -> RunningAverageResult:
    """Compute exact expanding-window weighted running average (compatible with incremental Asian state)."""
    vs = [_exact_decimal(v, "path_value") for v in values]
    if not vs:
        raise ValueError("Cannot compute running average on an empty path")
    if weights is not None:
        ws = [_exact_decimal(w, "weight") for w in weights]
        if len(ws) != len(vs):
            raise ValueError(f"weights length ({len(ws)}) must match values length ({len(vs)})")
    else:
        ws = [Decimal("1")] * len(vs)

    wsum = _exact_decimal(prior_weighted_sum, "prior_weighted_sum")
    wtot = _exact_decimal(prior_total_weight, "prior_total_weight")
    avgs: list[Decimal] = []
    for v, w in zip(vs, ws, strict=True):
        if w < Decimal("0"):
            raise ValueError(f"weight must be >= 0 (got {w})")
        wsum += v * w
        wtot += w
        if wtot <= Decimal("0"):
            raise ValueError("Cumulative total weight must be strictly positive")
        avgs.append(wsum / wtot)

    return RunningAverageResult(
        running_averages=tuple(avgs),
        final_average=avgs[-1],
        weighted_sum=wsum,
        total_weight=wtot,
        observation_count=len(vs),
    )


@dataclass(frozen=True, kw_only=True)
class RunningAveragePayoff(NonLinearPayoff):
    """Payoff based on the terminal expanding-window running average ``A_T``."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.NON_LINEAR, PayoffCapability.PATH_DEPENDENT, PayoffCapability.SCALAR}
    )

    path_key: str
    currency: str
    strike: Decimal | None = None
    quantity: Decimal = Decimal("1")
    is_option: bool = False
    is_put: bool = False
    expected_length: int | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "path_key", _text(self.path_key, "path_key"))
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
            )

        res = compute_running_average(ext.values)
        if self.strike is not None:
            diff = (self.strike - res.final_average) if self.is_put else (res.final_average - self.strike)
            val = self.quantity * (max(diff, Decimal("0")) if self.is_option else diff)
        else:
            val = self.quantity * res.final_average
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=val,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(f"final_average={res.final_average}", f"count={res.observation_count}"),
        )
