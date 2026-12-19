"""Fixed-width trailing rolling averages along an observation path (Section 31.1)."""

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
    "RollingAverageResult",
    "compute_rolling_average",
    "RollingAveragePayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RollingAverageResult:
    """Trailing fixed-window averages across an observation path."""

    window_size: int
    window_averages: tuple[Decimal, ...]
    latest_average: Decimal
    max_window_average: Decimal
    min_window_average: Decimal


def compute_rolling_average(values: Sequence[Decimal], *, window_size: int) -> RollingAverageResult:
    """Compute exact trailing ``window_size`` arithmetic averages across ``values``."""
    if isinstance(window_size, bool) or not isinstance(window_size, int) or window_size <= 0:
        raise ValueError("window_size must be a positive int")
    vs = [_exact_decimal(v, "path_value") for v in values]
    if len(vs) < window_size:
        raise ValueError(f"Path length ({len(vs)}) is shorter than window_size ({window_size})")

    w_dec = Decimal(window_size)
    avgs = tuple(
        sum(vs[i : i + window_size], Decimal("0")) / w_dec
        for i in range(len(vs) - window_size + 1)
    )
    return RollingAverageResult(
        window_size=window_size,
        window_averages=avgs,
        latest_average=avgs[-1],
        max_window_average=max(avgs),
        min_window_average=min(avgs),
    )


@dataclass(frozen=True, kw_only=True)
class RollingAveragePayoff(NonLinearPayoff):
    """Payoff referencing the latest (or extrema of) trailing ``window_size`` rolling averages."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.NON_LINEAR, PayoffCapability.PATH_DEPENDENT, PayoffCapability.SCALAR}
    )

    path_key: str
    window_size: int
    currency: str
    selection: str = "latest"  # "latest", "max", "min"
    strike: Decimal | None = None
    quantity: Decimal = Decimal("1")
    expected_length: int | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "path_key", _text(self.path_key, "path_key"))
        if isinstance(self.window_size, bool) or not isinstance(self.window_size, int) or self.window_size <= 0:
            raise ValueError("window_size must be a positive int")
        if self.selection not in ("latest", "max", "min"):
            raise ValueError("selection must be 'latest', 'max', or 'min'")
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
        if not ext.is_complete or len(ext.values) < self.window_size:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if ext.values else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.path_key,),
            )

        res = compute_rolling_average(ext.values, window_size=self.window_size)
        chosen = {
            "latest": res.latest_average,
            "max": res.max_window_average,
            "min": res.min_window_average,
        }[self.selection]
        val = self.quantity * (chosen - self.strike if self.strike is not None else chosen)
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=val,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(f"rolling_selection={self.selection}", f"window_size={self.window_size}", f"value={chosen}"),
        )
