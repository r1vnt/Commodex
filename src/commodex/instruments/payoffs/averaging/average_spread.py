"""Average-price spread option payoff ``Q * max(±((w_1*A_1 - w_2*A_2) - K), 0)`` (Section 9.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType, PayoffRight
from ..linear.base import _extract_mode, apply_quotation_scale, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from ..vanilla.intrinsic import call_intrinsic_per_unit, put_intrinsic_per_unit
from .base import AveragingMethod, BaseAveragingPayoff, resolve_averaging_source
from .discrete import DiscreteAveragingSpec, evaluate_discrete_average

__all__ = ("AverageSpreadPayoff",)


@dataclass(frozen=True, kw_only=True)
class AverageSpreadPayoff(BaseAveragingPayoff):
    """Average-price commodity spread option (e.g. CME/ICE average-price crack or calendar spread)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.PATH_DEPENDENT,
            PayoffCapability.MULTI_ASSET,
            PayoffCapability.SCALAR,
        }
    )

    primary_series_key: str
    secondary_series_key: str
    strike_price: Decimal
    quantity: Decimal | None = None
    quantity_reference: str | None = None
    primary_weight: Decimal = Decimal("1")
    secondary_weight: Decimal = Decimal("1")
    secondary_averaging_method: AveragingMethod | None = None
    expected_fixing_count: int | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "primary_series_key", _text(self.primary_series_key, "primary_series_key"))
        object.__setattr__(self, "secondary_series_key", _text(self.secondary_series_key, "secondary_series_key"))
        object.__setattr__(self, "strike_price", _exact_decimal(self.strike_price, "strike_price"))
        object.__setattr__(self, "primary_weight", _exact_decimal(self.primary_weight, "primary_weight"))
        object.__setattr__(self, "secondary_weight", _exact_decimal(self.secondary_weight, "secondary_weight"))
        q = _exact_decimal(self.quantity, "quantity") if self.quantity is not None else None
        if q is not None and q < Decimal("0"):
            raise ValueError("quantity must be >= 0")
        object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("AverageSpreadPayoff requires either quantity or quantity_reference")
        if self.secondary_averaging_method is not None:
            sm = (
                self.secondary_averaging_method
                if isinstance(self.secondary_averaging_method, AveragingMethod)
                else AveragingMethod(str(self.secondary_averaging_method))
            )
            object.__setattr__(self, "secondary_averaging_method", sm)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:leg1",
                dependency_kind="observable",
                target_reference=self.primary_series_key,
            ),
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:leg2",
                dependency_kind="observable",
                target_reference=self.secondary_series_key,
            ),
        ]
        if self.quantity_reference is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:quantity",
                    dependency_kind="observable",
                    target_reference=self.quantity_reference,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        mode = _extract_mode(context)
        missing: list[str] = []

        src1 = resolve_averaging_source(context, self.primary_series_key)
        if src1 is None:
            missing.append(self.primary_series_key)
        src2 = resolve_averaging_source(context, self.secondary_series_key)
        if src2 is None:
            missing.append(self.secondary_series_key)
        q_val, ok_q = resolve_linear_input(context, self.quantity_reference, static_value=self.quantity)
        if not ok_q or q_val is None:
            missing.append(self.quantity_reference or "quantity")

        if missing:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                mode=mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        assert q_val is not None
        avg1 = evaluate_discrete_average(
            src1,
            spec=DiscreteAveragingSpec(
                method=self.averaging_method,
                unit=self.price_unit,
                currency=self.currency,
                expected_count=self.expected_fixing_count,
                revision_policy=self.revision_policy,
                require_all_final=self.require_all_final,
            ),
        )
        avg2 = evaluate_discrete_average(
            src2,
            spec=DiscreteAveragingSpec(
                method=self.secondary_averaging_method or self.averaging_method,
                unit=self.price_unit,
                currency=self.currency,
                expected_count=self.expected_fixing_count,
                revision_policy=self.revision_policy,
                require_all_final=self.require_all_final,
            ),
        )

        if not (avg1.is_complete and avg2.is_complete) or avg1.value is None or avg2.value is None:
            unres = tuple(dict.fromkeys((*avg1.unresolved_ids, *avg2.unresolved_ids)))
            any_obs = avg1.observation_count > 0 or avg2.observation_count > 0
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if any_obs else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=unres or (self.primary_series_key, self.secondary_series_key),
            )

        spread = apply_quotation_scale(
            self.primary_weight * avg1.value - self.secondary_weight * avg2.value, self.quotation_scale
        )
        k_eff = apply_quotation_scale(self.strike_price, self.quotation_scale)
        per_unit = (
            call_intrinsic_per_unit(spread, k_eff)
            if self.right is PayoffRight.CALL
            else put_intrinsic_per_unit(spread, k_eff)
        )
        total_qty = q_val * self.contract_multiplier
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
            diagnostics=(
                f"primary_average={format(avg1.value.normalize(), 'f')}",
                f"secondary_average={format(avg2.value.normalize(), 'f')}",
                f"average_spread={format(spread.normalize(), 'f')}",
                f"payoff_per_unit={format(per_unit.normalize(), 'f')}",
            ),
        )
