"""Multiple-window averaging structure combining distinct benchmark averaging periods (Section 9.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType, PayoffRight
from ..linear.base import _extract_mode, apply_quotation_scale, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from ..vanilla.intrinsic import call_intrinsic_per_unit, put_intrinsic_per_unit
from .base import (
    AverageEvaluationResult,
    AveragingMethod,
    BaseAveragingPayoff,
    resolve_averaging_source,
)
from .discrete import DiscreteAveragingSpec, evaluate_discrete_average
from .trimmed import TrimmedRule

__all__ = (
    "AveragingWindowSpec",
    "MultipleWindowsAveragingPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class AveragingWindowSpec:
    """Single averaging window referencing an independent observation series and weight."""

    window_id: str
    series_key: str
    weight: Decimal = Decimal("1")
    method: AveragingMethod = AveragingMethod.ARITHMETIC
    expected_count: int | None = None
    trim_rule: TrimmedRule | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "window_id", _text(self.window_id, "window_id"))
        object.__setattr__(self, "series_key", _text(self.series_key, "series_key"))
        object.__setattr__(self, "weight", _exact_decimal(self.weight, "weight"))
        m = self.method if isinstance(self.method, AveragingMethod) else AveragingMethod(str(self.method))
        object.__setattr__(self, "method", m)


@dataclass(frozen=True, kw_only=True)
class MultipleWindowsAveragingPayoff(BaseAveragingPayoff):
    """Combines multiple averaging windows ``A_comb = sum(w_k * A_k) / sum(|w_k|)`` (or net sum) into an Asian payoff."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.PATH_DEPENDENT,
            PayoffCapability.MULTI_ASSET,
            PayoffCapability.COMPOSITE,
        }
    )

    windows: tuple[AveragingWindowSpec, ...]
    strike_price: Decimal
    quantity: Decimal
    normalise_by_weight_sum: bool = True

    def __post_init__(self) -> None:
        super().__post_init__()
        ws = tuple(self.windows)
        if not ws:
            raise ValueError("MultipleWindowsAveragingPayoff requires at least one AveragingWindowSpec")
        seen: set[str] = set()
        for w in ws:
            if not isinstance(w, AveragingWindowSpec):
                raise TypeError("All windows must be AveragingWindowSpec instances")
            if w.window_id in seen:
                raise ValueError(f"Duplicate window_id {w.window_id!r}")
            seen.add(w.window_id)
        object.__setattr__(self, "windows", ws)
        object.__setattr__(self, "strike_price", _exact_decimal(self.strike_price, "strike_price"))
        q = _exact_decimal(self.quantity, "quantity")
        if q < Decimal("0"):
            raise ValueError("quantity must be >= 0")
        object.__setattr__(self, "quantity", q)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return tuple(
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:{w.window_id}",
                dependency_kind="observable",
                target_reference=w.series_key,
            )
            for w in self.windows
        )

    def evaluate(self, context: Any) -> PayoffResult:
        mode = _extract_mode(context)
        window_results: list[PayoffResult] = []
        unresolved: list[str] = []
        weighted_sum = Decimal("0")
        weight_total = Decimal("0")
        resolved_windows = 0

        for w in self.windows:
            src = resolve_averaging_source(context, w.series_key)
            if src is None:
                unresolved.append(w.series_key)
                window_results.append(
                    PayoffResult(
                        payoff_id=f"{self.payoff_id}:{w.window_id}",
                        status=EvaluationStatus.UNRESOLVED,
                        mode=mode,
                        value=None,
                        currency=self.currency,
                        unresolved_requirements=(w.series_key,),
                    )
                )
                continue

            avg_res: AverageEvaluationResult = evaluate_discrete_average(
                src,
                spec=DiscreteAveragingSpec(
                    method=w.method,
                    unit=self.price_unit,
                    currency=self.currency,
                    expected_count=w.expected_count,
                    revision_policy=self.revision_policy,
                    require_all_final=self.require_all_final,
                    trim_rule=w.trim_rule,
                ),
            )
            if not avg_res.is_complete or avg_res.value is None:
                unresolved.extend(avg_res.unresolved_ids or (w.series_key,))
                window_results.append(
                    PayoffResult(
                        payoff_id=f"{self.payoff_id}:{w.window_id}",
                        status=EvaluationStatus.PARTIAL if avg_res.observation_count > 0 else EvaluationStatus.UNRESOLVED,
                        mode=mode,
                        value=None,
                        currency=self.currency,
                        unresolved_requirements=avg_res.unresolved_ids or (w.series_key,),
                    )
                )
                continue

            resolved_windows += 1
            weighted_sum += w.weight * avg_res.value
            weight_total += w.weight
            window_results.append(
                PayoffResult(
                    payoff_id=f"{self.payoff_id}:{w.window_id}",
                    status=EvaluationStatus.COMPLETE,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=mode,
                    value=avg_res.value,
                    currency=self.currency,
                    diagnostics=(f"window_weight={format(w.weight.normalize(), 'f')}",),
                )
            )

        if resolved_windows < len(self.windows):
            status = EvaluationStatus.PARTIAL if resolved_windows > 0 else EvaluationStatus.UNRESOLVED
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=status,
                mode=mode,
                value=None,
                currency=self.currency,
                component_results=tuple(window_results),
                unresolved_requirements=tuple(dict.fromkeys(unresolved)),
            )

        if self.normalise_by_weight_sum:
            if weight_total == Decimal("0"):
                raise ValueError("Sum of window weights cannot be zero when normalise_by_weight_sum=True")
            combined_avg = weighted_sum / weight_total
        else:
            combined_avg = weighted_sum

        a_eff = apply_quotation_scale(combined_avg, self.quotation_scale)
        k_eff = apply_quotation_scale(self.strike_price, self.quotation_scale)
        per_unit = (
            call_intrinsic_per_unit(a_eff, k_eff)
            if self.right is PayoffRight.CALL
            else put_intrinsic_per_unit(a_eff, k_eff)
        )
        total_qty = self.quantity * self.contract_multiplier
        signed = apply_rounding(
            per_unit * total_qty * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=mode,
            value=signed,
            quantity=total_qty,
            currency=self.currency,
            unit=self.currency,
            component_results=tuple(window_results),
            diagnostics=(
                f"combined_average={format(a_eff.normalize(), 'f')}",
                f"payoff_per_unit={format(per_unit.normalize(), 'f')}",
            ),
        )
