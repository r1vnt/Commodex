"""Multi-period strip/schedule linear payoff preserving each period independently (Section 7.1 & 7.5)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ..base import PayoffCapability
from ..enums import EvaluationStatus
from ..types import PayoffDependency, PayoffResult
from .base import (
    BaseLinearPayoff,
    _extract_mode,
    apply_rounding,
    build_linear_result,
)

__all__ = ("MultiPeriodLinearPayoff",)


@dataclass(frozen=True, kw_only=True)
class MultiPeriodLinearPayoff(BaseLinearPayoff):
    """Strip of independent linear period payoffs preserving every period result in ``component_results``."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.LINEAR, PayoffCapability.PERIODIC, PayoffCapability.COMPOSITE}
    )

    periods: tuple[BaseLinearPayoff, ...]

    def __post_init__(self) -> None:
        super().__post_init__()
        ps = tuple(self.periods)
        if not ps:
            raise ValueError("MultiPeriodLinearPayoff requires at least one period payoff")
        seen: set[str] = set()
        for p in ps:
            if not isinstance(p, BaseLinearPayoff):
                raise TypeError("All periods must be BaseLinearPayoff instances")
            if p.payoff_id in seen:
                raise ValueError(f"Duplicate period payoff_id {p.payoff_id!r}")
            seen.add(p.payoff_id)
            if p.output_currency != self.currency:
                raise ValueError(
                    f"Period {p.payoff_id!r} outputs {p.output_currency!r}, expected strip currency {self.currency!r}"
                )
        object.__setattr__(self, "periods", ps)

    def get_components(self) -> tuple[BaseLinearPayoff, ...]:
        return self.periods

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for p in self.periods:
            deps.extend(p.get_dependencies())
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        mode = _extract_mode(context)
        results: list[PayoffResult] = []
        unresolved: list[str] = []
        total_signed = Decimal("0")
        total_gross = Decimal("0")
        total_qty = Decimal("0")
        all_have_qty = True
        resolved_count = 0

        for period in self.periods:
            res = period.evaluate(context)
            results.append(res)
            if res.status is EvaluationStatus.COMPLETE and res.value is not None:
                resolved_count += 1
                total_signed += res.value
                total_gross += abs(res.value)
                if isinstance(res.quantity, Decimal):
                    total_qty += res.quantity
                else:
                    all_have_qty = False
            else:
                unresolved.extend(res.unresolved_requirements)

        if resolved_count == len(self.periods):
            status = EvaluationStatus.COMPLETE
            final_val, fx_missing = self._finalize_amount(total_signed, context)
            if fx_missing:
                return build_linear_result(
                    payoff_id=self.payoff_id,
                    mode=mode,
                    signed_value=None,
                    currency=self.output_currency,
                    status=EvaluationStatus.PARTIAL,
                    component_results=tuple(results),
                    unresolved=fx_missing,
                )
            agg_val = apply_rounding(final_val, self.rounding, unit=self.output_currency) if final_val is not None else None
        elif resolved_count > 0:
            status = EvaluationStatus.PARTIAL
            agg_val = None
        else:
            status = EvaluationStatus.UNRESOLVED
            agg_val = None

        return build_linear_result(
            payoff_id=self.payoff_id,
            mode=mode,
            signed_value=agg_val,
            currency=self.output_currency,
            quantity=(total_qty if resolved_count == len(self.periods) and all_have_qty else None),
            status=status,
            component_results=tuple(results),
            unresolved=tuple(dict.fromkeys(unresolved)),
            diagnostics=(f"period_gross_sum={format(total_gross.normalize(), 'f')}",),
        )
