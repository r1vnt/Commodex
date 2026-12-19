"""Contractual deductibles (straight, franchise, percentage) for loss and parametric coverage (Section 27)."""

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
from .base import BaseInsurancePayoff, ExternalClaimEligibility, resolve_external_claim_eligibility

__all__ = (
    "DeductibleKind",
    "DeductibleSpec",
    "apply_deductible",
    "DeductiblePayoff",
)

_ZERO = Decimal("0")


class DeductibleKind(StrEnum):
    """Contractual deductible treatment."""

    STRAIGHT = "straight"  # max(L - D, 0)
    FRANCHISE = "franchise"  # L if L > D else 0
    PERCENTAGE_OF_LOSS = "percentage_of_loss"  # max(L - d * L, 0)
    PERCENTAGE_OF_INSURED_VALUE = "percentage_of_insured_value"  # max(L - d * V, 0)


@dataclass(frozen=True, slots=True, kw_only=True)
class DeductibleSpec:
    """Explicit contractual deductible specification."""

    kind: DeductibleKind = DeductibleKind.STRAIGHT
    amount: Decimal = _ZERO  # Currency amount (STRAIGHT/FRANCHISE) or fraction in [0, 1) (PERCENTAGE_*)
    insured_value: Decimal | None = None  # Required for PERCENTAGE_OF_INSURED_VALUE

    def __post_init__(self) -> None:
        dk = self.kind if isinstance(self.kind, DeductibleKind) else DeductibleKind(str(self.kind))
        object.__setattr__(self, "kind", dk)
        amt = _exact_decimal(self.amount, "amount")
        if amt < _ZERO:
            raise ValueError("Deductible amount must be >= 0")
        if dk in (DeductibleKind.PERCENTAGE_OF_LOSS, DeductibleKind.PERCENTAGE_OF_INSURED_VALUE) and amt >= Decimal("1"):
            raise ValueError(f"Percentage deductible fraction must lie in [0, 1) (got {amt})")
        object.__setattr__(self, "amount", amt)
        if self.insured_value is not None:
            iv = _exact_decimal(self.insured_value, "insured_value")
            if iv < _ZERO:
                raise ValueError("insured_value must be >= 0")
            object.__setattr__(self, "insured_value", iv)
        if dk is DeductibleKind.PERCENTAGE_OF_INSURED_VALUE and self.insured_value is None:
            raise ValueError("PERCENTAGE_OF_INSURED_VALUE requires insured_value")


def apply_deductible(
    loss: Decimal,
    spec: DeductibleSpec | None,
    *,
    insured_value_override: Decimal | None = None,
) -> tuple[Decimal, Decimal]:
    """Return ``(net_loss_after_deductible, absorbed_deductible)``."""
    lv = _exact_decimal(loss, "loss")
    if lv <= _ZERO or spec is None:
        return max(lv, _ZERO), _ZERO
    if spec.kind is DeductibleKind.STRAIGHT:
        absorbed = min(lv, spec.amount)
        return lv - absorbed, absorbed
    if spec.kind is DeductibleKind.FRANCHISE:
        return (lv, _ZERO) if lv > spec.amount else (_ZERO, lv)
    if spec.kind is DeductibleKind.PERCENTAGE_OF_LOSS:
        absorbed = lv * spec.amount
        return lv - absorbed, absorbed
    iv = insured_value_override if insured_value_override is not None else spec.insured_value
    assert iv is not None
    d_amt = _exact_decimal(iv, "insured_value") * spec.amount
    absorbed = min(lv, d_amt)
    return lv - absorbed, absorbed


@dataclass(frozen=True, kw_only=True)
class DeductiblePayoff(BaseInsurancePayoff):
    """Applies a :class:`DeductibleSpec` to an underlying insurance payoff or loss key."""

    deductible: DeductibleSpec
    underlying_payoff: BaseInsurancePayoff | None = None
    loss_key: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.deductible, DeductibleSpec):
            raise TypeError("deductible must be a DeductibleSpec")
        if self.underlying_payoff is not None and not isinstance(self.underlying_payoff, BaseInsurancePayoff):
            raise TypeError("underlying_payoff must be a BaseInsurancePayoff")
        if self.loss_key is not None:
            object.__setattr__(self, "loss_key", _text(self.loss_key, "loss_key"))
        if self.underlying_payoff is None and self.loss_key is None:
            raise ValueError("DeductiblePayoff requires underlying_payoff or loss_key")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        if self.underlying_payoff is not None:
            return self.underlying_payoff.get_dependencies()
        assert self.loss_key is not None
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:loss",
                dependency_kind="insurance_input",
                target_reference=self.loss_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        elig, elig_miss = resolve_external_claim_eligibility(context, self.claim_eligibility_key)
        if elig is ExternalClaimEligibility.PENDING:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(elig_miss or "claim_eligibility",),
            )
        if elig is ExternalClaimEligibility.INELIGIBLE:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=_ZERO,
                currency=self.currency,
                unit=self.currency,
                diagnostics=("claim_eligibility=ineligible",),
            )

        comp: tuple[PayoffResult, ...] = ()
        if self.underlying_payoff is not None:
            inner = self.underlying_payoff.evaluate(context)
            comp = (inner,)
            if inner.status is not EvaluationStatus.COMPLETE or inner.value is None:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=inner.status,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=inner.unresolved_requirements,
                    component_results=comp,
                )
            gross = inner.value
        else:
            lv, ok = resolve_linear_input(context, self.loss_key)
            if not ok or lv is None:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.UNRESOLVED,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=(self.loss_key or "loss",),
                )
            gross = lv

        net, absorbed = apply_deductible(gross, self.deductible)
        signed = apply_rounding(
            net * self.coinsurance_share * self.contract_multiplier * self.position_side.sign,
            self.rounding,
            unit=self.currency,
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            currency=self.currency,
            unit=self.currency,
            component_results=comp,
            diagnostics=(
                f"deductible_kind={self.deductible.kind.value}",
                f"absorbed_deductible={format(absorbed.normalize(), 'f')}",
            ),
        )
