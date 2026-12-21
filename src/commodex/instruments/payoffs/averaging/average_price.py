"""Average-price (fixed-strike) Asian payoff ``Q * max(A - K, 0)`` / ``Q * max(K - A, 0)`` (Section 9.2 & 9.4)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, ExerciseTreatment, PayoffOutcomeType, PayoffRight
from ..linear.base import _extract_mode, apply_quotation_scale, apply_rounding, resolve_linear_input
from ...observables.fixings.fixing_series import FixingSeries
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from ..vanilla.base import _extract_exercise_decision
from ..vanilla.intrinsic import call_intrinsic_per_unit, put_intrinsic_per_unit
from .base import BaseAveragingPayoff, resolve_averaging_source
from .discrete import DiscreteAveragingSpec, evaluate_discrete_average
from .partial_fixing import decompose_partial_average
from .trimmed import TrimmedRule

__all__ = ("AveragePricePayoff",)


@dataclass(frozen=True, kw_only=True)
class AveragePricePayoff(BaseAveragingPayoff):
    """Fixed-strike Asian option ``Q * max(A - K, 0)`` (Call) or ``Q * max(K - A, 0)`` (Put) (Section 9.2)."""

    series_key: str
    strike_price: Decimal | None = None
    strike_reference: str | None = None
    quantity: Decimal | None = None
    quantity_reference: str | None = None
    expected_fixing_count: int | None = None
    trim_rule: TrimmedRule | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "series_key", _text(self.series_key, "series_key"))
        k = _exact_decimal(self.strike_price, "strike_price") if self.strike_price is not None else None
        object.__setattr__(self, "strike_price", k)
        if self.strike_reference is not None:
            object.__setattr__(self, "strike_reference", _text(self.strike_reference, "strike_reference"))
        if self.strike_price is None and self.strike_reference is None:
            raise ValueError("AveragePricePayoff requires either strike_price or strike_reference")
        q = _exact_decimal(self.quantity, "quantity") if self.quantity is not None else None
        if q is not None and q < Decimal("0"):
            raise ValueError("quantity must be >= 0")
        object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("AveragePricePayoff requires either quantity or quantity_reference")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:series",
                dependency_kind="observable",
                target_reference=self.series_key,
            )
        ]
        if self.strike_reference is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:strike",
                    dependency_kind="parameter",
                    target_reference=self.strike_reference,
                )
            )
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

        src = resolve_averaging_source(context, self.series_key)
        if src is None:
            missing.append(self.series_key)

        k_val, ok_k = resolve_linear_input(
            context, self.strike_reference, static_value=self.strike_price, is_parameter=True
        )
        if not ok_k or k_val is None:
            missing.append(self.strike_reference or "strike_price")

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

        assert k_val is not None and q_val is not None
        if not self.allow_negative_strikes and k_val < Decimal("0"):
            raise ValueError(f"Negative strike ({k_val}) disallowed when allow_negative_strikes=False")

        trim = self.trim_rule or (TrimmedRule(trim_fraction=self.trim_fraction) if self.trim_fraction > 0 else None)
        avg_res = evaluate_discrete_average(
            src,
            spec=DiscreteAveragingSpec(
                method=self.averaging_method,
                unit=self.price_unit,
                currency=self.currency,
                expected_count=self.expected_fixing_count,
                revision_policy=self.revision_policy,
                require_all_final=self.require_all_final,
                trim_rule=trim,
            ),
        )

        # Strict Section 9.4 guard: partially realised fixing series MUST NOT produce a final contractual payoff!
        if not avg_res.is_complete or avg_res.value is None:
            diag = [
                f"accepted_count={avg_res.observation_count}",
                f"expected_count={avg_res.expected_count}",
                f"realised_weight={format(avg_res.realised_weight.normalize(), 'f')}",
                f"outstanding_weight={format(avg_res.outstanding_weight.normalize(), 'f')}",
                f"total_weight={format(avg_res.total_weight.normalize(), 'f')}",
                f"revision_policy={self.revision_policy}",
            ]
            if isinstance(src, FixingSeries):
                decomp = decompose_partial_average(
                    src, revision_policy=self.revision_policy, require_all_final=self.require_all_final
                )
                diag.append(f"realised_weighted_sum={format(decomp.realised_weighted_sum.normalize(), 'f')}")
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if avg_res.observation_count > 0 else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=avg_res.unresolved_ids or (self.series_key,),
                diagnostics=tuple(diag),
            )

        if not self.allow_negative_prices and avg_res.value < Decimal("0"):
            raise ValueError(f"Negative realised average ({avg_res.value}) disallowed")

        a_eff = apply_quotation_scale(avg_res.value, self.quotation_scale)
        k_eff = apply_quotation_scale(k_val, self.quotation_scale)
        total_qty = q_val * self.contract_multiplier

        per_unit = (
            call_intrinsic_per_unit(a_eff, k_eff)
            if self.right is PayoffRight.CALL
            else put_intrinsic_per_unit(a_eff, k_eff)
        )

        # Explicit exercise gating if configured
        dec = _extract_exercise_decision(context)
        if self.exercise_treatment is ExerciseTreatment.EXPLICIT:
            if dec is None:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.UNRESOLVED,
                    mode=mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=("exercise_decision",),
                    diagnostics=(f"realised_average={format(a_eff.normalize(), 'f')}",),
                )
            if not dec.exercised:
                per_unit = Decimal("0")
        elif dec is not None and not dec.exercised:
            per_unit = Decimal("0")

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
                f"averaging_method={self.averaging_method.value}",
                f"realised_average={format(a_eff.normalize(), 'f')}",
                f"payoff_per_unit={format(per_unit.normalize(), 'f')}",
                f"all_final={str(avg_res.all_final).lower()}",
            ),
        )
