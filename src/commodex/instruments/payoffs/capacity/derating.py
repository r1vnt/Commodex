"""De-rated capacity payoff (ELCC / thermal derating ``Q_derated = delta * Q_nameplate``) (Section 22.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffResult
from .reservation_fee import ReservationFeePayoff, compute_reservation_fee

__all__ = ("DeratedCapacityPayoff",)


@dataclass(frozen=True, kw_only=True)
class DeratedCapacityPayoff(ReservationFeePayoff):
    """Capacity reservation payment on de-rated capacity ``Q_derated = derating_factor * Q_nameplate``."""

    derating_factor: Decimal | None = Decimal("1")
    derating_factor_key: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.derating_factor is not None:
            df = _exact_decimal(self.derating_factor, "derating_factor")
            if df < Decimal("0") or df > Decimal("1"):
                raise ValueError("derating_factor must lie in [0, 1]")
            object.__setattr__(self, "derating_factor", df)
        if self.derating_factor_key is not None:
            object.__setattr__(self, "derating_factor_key", _text(self.derating_factor_key, "derating_factor_key"))
        if self.derating_factor is None and self.derating_factor_key is None:
            raise ValueError("DeratedCapacityPayoff requires derating_factor or derating_factor_key")

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q, ok_q = resolve_linear_input(
            context, self.reserved_capacity_key, static_value=self.reserved_capacity, is_parameter=True
        )
        df, ok_d = resolve_linear_input(
            context,
            self.derating_factor_key,
            static_value=None if self.derating_factor_key is not None else self.derating_factor,
            is_parameter=True,
        )
        if not ok_q or q is None or not ok_d or df is None:
            miss = [*([] if (ok_q and q is not None) else [self.reserved_capacity_key or "reserved_capacity"]), *([] if (ok_d and df is not None) else [self.derating_factor_key or "derating_factor"])]
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(miss),
            )
        if df < Decimal("0") or df > Decimal("1"):
            raise ValueError(f"Resolved derating_factor must lie in [0, 1] (got {df})")

        derated_q = q * df
        amt, miss = compute_reservation_fee(derated_q, self.rate_spec, billing_periods=self.billing_periods, context=context)
        if miss or amt is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=miss,
            )
        signed = apply_rounding(
            amt * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=derated_q * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"derating_factor={format(df.normalize(), 'f')}",
                f"derated_capacity={format(derated_q.normalize(), 'f')}",
            ),
        )
