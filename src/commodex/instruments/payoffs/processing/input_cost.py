"""Total feedstock and energy input cost payoff for a processing plant (Section 22.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..types import PayoffResult
from .base import BaseProcessingPayoff, ProcessStreamSpec

__all__ = ("ProcessInputCostPayoff",)


@dataclass(frozen=True, kw_only=True)
class ProcessInputCostPayoff(BaseProcessingPayoff):
    """Computes total input feedstock + energy cost ``sum_i (Q_run * a_i) * P_i``."""

    input_streams: tuple[ProcessStreamSpec, ...]

    def __post_init__(self) -> None:
        super().__post_init__()
        ins = tuple(self.input_streams)
        if not ins:
            raise ValueError("ProcessInputCostPayoff requires at least one input_stream")
        for s in ins:
            if not isinstance(s, ProcessStreamSpec):
                raise TypeError("All input_streams must be ProcessStreamSpec instances")
        object.__setattr__(self, "input_streams", ins)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        rq, q_miss = self._resolve_run_quantity(context)
        missing: list[str] = list(q_miss)
        total = Decimal("0")
        resolved = 0

        for s in self.input_streams:
            px, p_miss = s.resolve_price(context)
            if p_miss or px is None:
                missing.extend(p_miss)
                continue
            resolved += 1
            if rq is not None:
                total += rq * s.ratio_per_run_unit * px

        if missing or rq is None:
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
