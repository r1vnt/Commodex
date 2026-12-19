"""Externally supplied environmental eligibility adjustment payoff (Section 25.1).

Eligibility decisions MUST be externally supplied; Payoffs never independently decide
regulatory or registry eligibility.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseEnvironmentalPayoff, resolve_environmental_object

__all__ = (
    "ExternalEligibilityStatus",
    "EligibilityAdjustmentPayoff",
)

_ZERO = Decimal("0")


class ExternalEligibilityStatus(StrEnum):
    """Externally attested registry/regulatory eligibility determination."""

    ELIGIBLE = "eligible"
    PARTIALLY_ELIGIBLE = "partially_eligible"
    INELIGIBLE = "ineligible"
    PENDING = "pending"


@dataclass(frozen=True, kw_only=True)
class EligibilityAdjustmentPayoff(BaseEnvironmentalPayoff):
    """Applies contractual price discount or replacement penalty based on externally supplied eligibility status."""

    eligibility_status_key: str
    quantity: Decimal | None = None
    quantity_key: str | None = None
    ineligible_fraction_key: str | None = None  # Required when status == PARTIALLY_ELIGIBLE
    adjustment_rate_per_unit: Decimal | None = None  # Discount or replacement cost per ineligible unit
    adjustment_rate_key: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "eligibility_status_key", _text(self.eligibility_status_key, "eligibility_status_key"))
        if self.quantity is not None:
            q = _exact_decimal(self.quantity, "quantity")
            if q < _ZERO:
                raise ValueError("quantity must be >= 0")
            object.__setattr__(self, "quantity", q)
        if self.quantity_key is not None:
            object.__setattr__(self, "quantity_key", _text(self.quantity_key, "quantity_key"))
        if self.quantity is None and self.quantity_key is None:
            raise ValueError("EligibilityAdjustmentPayoff requires quantity or quantity_key")
        if self.ineligible_fraction_key is not None:
            object.__setattr__(
                self, "ineligible_fraction_key", _text(self.ineligible_fraction_key, "ineligible_fraction_key")
            )
        if self.adjustment_rate_per_unit is not None:
            ar = _exact_decimal(self.adjustment_rate_per_unit, "adjustment_rate_per_unit")
            if ar < _ZERO:
                raise ValueError("adjustment_rate_per_unit must be >= 0")
            object.__setattr__(self, "adjustment_rate_per_unit", ar)
        if self.adjustment_rate_key is not None:
            object.__setattr__(self, "adjustment_rate_key", _text(self.adjustment_rate_key, "adjustment_rate_key"))
        if self.adjustment_rate_per_unit is None and self.adjustment_rate_key is None:
            raise ValueError("EligibilityAdjustmentPayoff requires adjustment_rate_per_unit or adjustment_rate_key")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:eligibility",
                dependency_kind="regulatory_external_input",
                target_reference=self.eligibility_status_key,
            )
        ]
        if self.adjustment_rate_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:adjustment_rate",
                    dependency_kind="observable",
                    target_reference=self.adjustment_rate_key,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        raw_st, ok_s = resolve_environmental_object(context, self.eligibility_status_key)
        if not ok_s or raw_st is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.eligibility_status_key,),
            )

        status = (
            raw_st
            if isinstance(raw_st, ExternalEligibilityStatus)
            else ExternalEligibilityStatus(str(raw_st))
        )
        if status is ExternalEligibilityStatus.PENDING:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.eligibility_status_key,),
                diagnostics=("eligibility_status=pending",),
            )

        q, ok_q = resolve_linear_input(
            context,
            self.quantity_key,
            static_value=None if self.quantity_key is not None else self.quantity,
            is_parameter=True,
        )
        rate, ok_r = resolve_linear_input(
            context,
            self.adjustment_rate_key,
            static_value=None if self.adjustment_rate_key is not None else self.adjustment_rate_per_unit,
            is_parameter=True,
        )
        missing = [
            *([] if (ok_q and q is not None) else [self.quantity_key or "quantity"]),
            *([] if (ok_r and rate is not None) else [self.adjustment_rate_key or "adjustment_rate"]),
        ]

        inelig_frac: Decimal | None = None
        if status is ExternalEligibilityStatus.ELIGIBLE:
            inelig_frac = _ZERO
        elif status is ExternalEligibilityStatus.INELIGIBLE:
            inelig_frac = Decimal("1")
        else:
            if self.ineligible_fraction_key is None:
                raise ValueError("PARTIALLY_ELIGIBLE requires ineligible_fraction_key on EligibilityAdjustmentPayoff")
            f, ok_f = resolve_linear_input(context, self.ineligible_fraction_key)
            if not ok_f or f is None:
                missing.append(self.ineligible_fraction_key)
            else:
                if f < _ZERO or f > Decimal("1"):
                    raise ValueError(f"ineligible_fraction must lie in [0, 1] (got {f})")
                inelig_frac = f

        if missing or q is None or rate is None or inelig_frac is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        inelig_qty = q * inelig_frac
        adj = -inelig_qty * rate
        signed = apply_rounding(
            adj * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=inelig_qty * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"eligibility_status={status.value}",
                f"ineligible_quantity={format(inelig_qty.normalize(), 'f')}",
            ),
        )
