"""Total primary output revenue payoff for a processing plant (Section 22.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..types import PayoffResult
from .base import BaseProcessingPayoff, ProcessStreamSpec
from .yield_adjustment import YieldAdjustmentSpec, resolve_effective_yield

__all__ = ("ProcessOutputRevenuePayoff",)


@dataclass(frozen=True, kw_only=True)
class ProcessOutputRevenuePayoff(BaseProcessingPayoff):
    """Computes total output product revenue ``sum_j (Q_run * y_j * yield_mult) * P_j``."""

    output_streams: tuple[ProcessStreamSpec, ...]
    yield_adjustment: YieldAdjustmentSpec | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        outs = tuple(self.output_streams)
        if not outs:
            raise ValueError("ProcessOutputRevenuePayoff requires at least one output_stream")
        for s in outs:
            if not isinstance(s, ProcessStreamSpec):
                raise TypeError("All output_streams must be ProcessStreamSpec instances")
        object.__setattr__(self, "output_streams", outs)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        rq, q_miss = self._resolve_run_quantity(context)
        ym, y_miss = resolve_effective_yield(self.yield_adjustment, context)
        missing: list[str] = [*q_miss, *y_miss]
        total = Decimal("0")
        resolved = 0

        for s in self.output_streams:
            px, p_miss = s.resolve_price(context)
            if p_miss or px is None:
                missing.extend(p_miss)
                continue
            resolved += 1
            if rq is not None and ym is not None:
                total += rq * s.ratio_per_run_unit * ym * px

        if missing or rq is None or ym is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if resolved > 0 else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(missing)),
            )

        signed = apply_rounding(
            total * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=rq * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
        )
