"""Configurable commodity Accumulator payoff with leverage, knock-out, guaranteed periods, and quantity caps (Section 28.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseStructuredPayoff, resolve_structured_value
from .termination import TerminationReason, TerminationState

__all__ = (
    "AccumulatorFixingSpec",
    "AccumulatorPayoff",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class AccumulatorFixingSpec:
    """Single fixing date inside an accumulator or decumulator schedule."""

    period_id: str
    price_key: str
    base_quantity: Decimal | None = None
    strike: Decimal | None = None
    knock_out_barrier: Decimal | None = None
    is_guaranteed: bool = False  # Guaranteed fixings survive knock-out

    def __post_init__(self) -> None:
        object.__setattr__(self, "period_id", _text(self.period_id, "period_id"))
        object.__setattr__(self, "price_key", _text(self.price_key, "price_key"))
        if self.base_quantity is not None:
            bq = _exact_decimal(self.base_quantity, "base_quantity")
            if bq < _ZERO:
                raise ValueError("base_quantity must be >= 0")
            object.__setattr__(self, "base_quantity", bq)
        if self.strike is not None:
            object.__setattr__(self, "strike", _exact_decimal(self.strike, "strike"))
        if self.knock_out_barrier is not None:
            object.__setattr__(self, "knock_out_barrier", _exact_decimal(self.knock_out_barrier, "knock_out_barrier"))


@dataclass(frozen=True, kw_only=True)
class AccumulatorPayoff(BaseStructuredPayoff):
    """Configurable commodity accumulator: buys ``q`` when ``S_t >= K`` and ``m * q`` when ``S_t < K``.

    Supports:
    - Configurable quantity multipliers (``above_strike_multiplier`` & ``below_strike_multiplier``)
    - Upward knock-out barrier (terminating non-guaranteed future fixings while preserving prior accumulations)
    - Guaranteed initial fixing periods
    - Cumulative maximum quantity ceiling
    - Cash-equivalent differential ``C_t = q_t * (S_t - K)`` or composite physical + cash representation
    """

    fixings: tuple[AccumulatorFixingSpec, ...]
    strike: Decimal
    base_quantity: Decimal
    above_strike_multiplier: Decimal = Decimal("1")
    below_strike_multiplier: Decimal = Decimal("2")  # Classic 2x geared accumulator when S_t < K
    knock_out_barrier: Decimal | None = None
    knock_out_inclusive: bool = True
    strike_boundary_inclusive: bool = True  # S_t >= K uses above_strike_multiplier
    max_cumulative_quantity: Decimal | None = None
    physical_delivery: bool = False  # True -> COMPOSITE (quantity + cash differential), False -> CASH

    def __post_init__(self) -> None:
        super().__post_init__()
        fs = tuple(self.fixings)
        if not fs:
            raise ValueError("AccumulatorPayoff requires at least one AccumulatorFixingSpec")
        for f in fs:
            if not isinstance(f, AccumulatorFixingSpec):
                raise TypeError("fixings must contain AccumulatorFixingSpec instances")
        object.__setattr__(self, "fixings", fs)
        object.__setattr__(self, "strike", _exact_decimal(self.strike, "strike"))
        bq = _exact_decimal(self.base_quantity, "base_quantity")
        am = _exact_decimal(self.above_strike_multiplier, "above_strike_multiplier")
        bm = _exact_decimal(self.below_strike_multiplier, "below_strike_multiplier")
        if bq < _ZERO or am < _ZERO or bm < _ZERO:
            raise ValueError("base_quantity and quantity multipliers must be >= 0")
        object.__setattr__(self, "base_quantity", bq)
        object.__setattr__(self, "above_strike_multiplier", am)
        object.__setattr__(self, "below_strike_multiplier", bm)
        if self.knock_out_barrier is not None:
            object.__setattr__(self, "knock_out_barrier", _exact_decimal(self.knock_out_barrier, "knock_out_barrier"))
        if self.max_cumulative_quantity is not None:
            mcq = _exact_decimal(self.max_cumulative_quantity, "max_cumulative_quantity")
            if mcq < _ZERO:
                raise ValueError("max_cumulative_quantity must be >= 0")
            object.__setattr__(self, "max_cumulative_quantity", mcq)

    def get_underlying_references(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(f.price_key for f in self.fixings))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return tuple(
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:{f.period_id}",
                dependency_kind="observable",
                target_reference=f.price_key,
            )
            for f in self.fixings
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        total_cash = _ZERO
        total_qty = _ZERO
        comp_results: list[PayoffResult] = []
        unresolved: list[str] = []
        cancelled: list[str] = []
        knocked_out = False
        ko_period: str | None = None
        realised = 0

        for f in self.fixings:
            if knocked_out and not f.is_guaranteed:
                cancelled.append(f.period_id)
                continue
            if self.max_cumulative_quantity is not None and total_qty >= self.max_cumulative_quantity:
                cancelled.append(f.period_id)
                continue

            spot, ok = resolve_structured_value(context, f.price_key)
            if not ok or spot is None:
                unresolved.append(f.price_key)
                continue
            realised += 1

            k = f.strike if f.strike is not None else self.strike
            ko = f.knock_out_barrier if f.knock_out_barrier is not None else self.knock_out_barrier
            bq = f.base_quantity if f.base_quantity is not None else self.base_quantity

            # Check upward knock-out barrier
            if ko is not None:
                hit_ko = (spot >= ko) if self.knock_out_inclusive else (spot > ko)
                if hit_ko:
                    knocked_out = True
                    ko_period = f.period_id
                    if not f.is_guaranteed:
                        cancelled.append(f.period_id)
                        continue

            is_above = (spot >= k) if self.strike_boundary_inclusive else (spot > k)
            q_t = bq * (self.above_strike_multiplier if is_above else self.below_strike_multiplier)
            if self.max_cumulative_quantity is not None:
                remaining_cap = max(self.max_cumulative_quantity - total_qty, _ZERO)
                q_t = min(q_t, remaining_cap)

            c_t = q_t * (spot - k)
            total_qty += q_t
            total_cash += c_t
            comp_results.append(
                PayoffResult(
                    payoff_id=f"{self.payoff_id}:{f.period_id}",
                    status=EvaluationStatus.COMPLETE,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=c_t,
                    quantity=q_t,
                    currency=self.currency,
                    unit=self.currency,
                )
            )

        if unresolved:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if realised > 0 else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.COMPOSITE if self.physical_delivery else PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                quantity=total_qty * self.contract_multiplier,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(unresolved)),
                component_results=tuple(comp_results),
            )

        tstate = TerminationState(
            is_terminated=knocked_out,
            terminated_at_period=ko_period,
            reason=TerminationReason.KNOCK_OUT if knocked_out else TerminationReason.NONE,
            preserved_accrued_amount=total_cash,
            cancelled_period_ids=tuple(cancelled),
        )
        signed = apply_rounding(
            total_cash * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.COMPOSITE if self.physical_delivery else PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=total_qty * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            component_results=tuple(comp_results),
            resulting_state=tstate.to_payoff_state(f"{self.payoff_id}:state"),
            diagnostics=(
                f"accumulated_quantity={format(total_qty.normalize(), 'f')}",
                f"knocked_out={knocked_out}",
            ),
        )
