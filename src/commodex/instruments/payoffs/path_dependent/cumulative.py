"""Cumulative sum and cumulative threshold/capped path payoffs (Section 31.1)."""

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
    "CumulativeSumResult",
    "compute_cumulative_sum",
    "CumulativePathPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class CumulativeSumResult:
    """Running cumulative series and terminal total."""

    running_totals: tuple[Decimal, ...]
    total: Decimal
    observation_count: int


def compute_cumulative_sum(
    values: Sequence[Decimal],
    *,
    weights: Sequence[Decimal] | None = None,
    initial_total: Decimal = Decimal("0"),
) -> CumulativeSumResult:
    """Compute exact (optionally weighted) running cumulative sums."""
    vs = [_exact_decimal(v, "path_value") for v in values]
    if not vs:
        raise ValueError("Cannot compute cumulative sum on an empty path")
    init = _exact_decimal(initial_total, "initial_total")
    if weights is not None:
        ws = [_exact_decimal(w, "weight") for w in weights]
        if len(ws) != len(vs):
            raise ValueError(f"weights length ({len(ws)}) must match values length ({len(vs)})")
    else:
        ws = [Decimal("1")] * len(vs)

    running: list[Decimal] = []
    acc = init
    for v, w in zip(vs, ws, strict=True):
        acc += v * w
        running.append(acc)
    return CumulativeSumResult(running_totals=tuple(running), total=acc, observation_count=len(vs))


@dataclass(frozen=True, kw_only=True)
class CumulativePathPayoff(NonLinearPayoff):
    """Payoff based on cumulative sum along a path with optional strike, cap, and floor."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.NON_LINEAR, PayoffCapability.PATH_DEPENDENT, PayoffCapability.SCALAR}
    )

    path_key: str
    currency: str
    multiplier: Decimal = Decimal("1")
    strike: Decimal | None = None
    cap: Decimal | None = None
    floor: Decimal | None = None
    positive_part_only: bool = False
    expected_length: int | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "path_key", _text(self.path_key, "path_key"))
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        object.__setattr__(self, "multiplier", _exact_decimal(self.multiplier, "multiplier"))
        if self.strike is not None:
            object.__setattr__(self, "strike", _exact_decimal(self.strike, "strike"))
        if self.cap is not None:
            object.__setattr__(self, "cap", _exact_decimal(self.cap, "cap"))
        if self.floor is not None:
            object.__setattr__(self, "floor", _exact_decimal(self.floor, "floor"))
        if self.cap is not None and self.floor is not None and self.floor > self.cap:
            raise ValueError(f"floor ({self.floor}) cannot exceed cap ({self.cap})")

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

        res = compute_cumulative_sum(ext.values)
        raw = res.total - self.strike if self.strike is not None else res.total
        if self.positive_part_only:
            raw = max(raw, Decimal("0"))
        val = self.multiplier * raw
        if self.floor is not None:
            val = max(val, self.floor)
        if self.cap is not None:
            val = min(val, self.cap)
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=val,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(f"cumulative_total={res.total}", f"count={res.observation_count}"),
        )
