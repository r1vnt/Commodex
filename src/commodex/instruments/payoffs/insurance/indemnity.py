"""Indemnity loss coverage payoff ``Pi = min(L_max, max(L - D, 0))`` (Section 27)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .aggregate_limit import apply_aggregate_limit
from .base import BaseInsurancePayoff, ExternalClaimEligibility, resolve_external_claim_eligibility
from .deductible import DeductibleKind, DeductibleSpec, apply_deductible
from .payout_limit import PayoutLimitSpec, apply_payout_limit

__all__ = (
    "compute_indemnity_payout",
    "IndemnityPayoff",
)

_ZERO = Decimal("0")


def compute_indemnity_payout(
    recognised_loss: Decimal,
    *,
    deductible: Decimal | DeductibleSpec = _ZERO,
    payout_limit: Decimal | PayoutLimitSpec | None = None,
    coinsurance_share: Decimal = Decimal("1"),
) -> Decimal:
    """Compute ``coinsurance * min(L_max, max(L - D, 0))`` for an externally recognised eligible loss."""
    spec = deductible if isinstance(deductible, DeductibleSpec) else DeductibleSpec(kind=DeductibleKind.STRAIGHT, amount=deductible)
    after_ded, _ = apply_deductible(recognised_loss, spec)
    limited = apply_payout_limit(after_ded, payout_limit)
    return limited * _exact_decimal(coinsurance_share, "coinsurance_share")


@dataclass(frozen=True, kw_only=True)
class IndemnityPayoff(BaseInsurancePayoff):
    """Indemnity loss coverage ``min(L_max, max(L - D, 0))`` for single or multi-period recognised losses."""

    recognised_loss_key: str | None = None
    period_loss_keys: tuple[str, ...] = ()
    deductible: DeductibleSpec = DeductibleSpec()
    payout_limit: Decimal | None = None  # Per-occurrence limit L_max
    aggregate_limit: Decimal | None = None  # Optional aggregate limit across period_loss_keys
    aggregate_deductible: Decimal = _ZERO

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.recognised_loss_key is not None:
            object.__setattr__(self, "recognised_loss_key", _text(self.recognised_loss_key, "recognised_loss_key"))
        pks = tuple(_text(k, "period_loss_key") for k in self.period_loss_keys)
        if not pks and self.recognised_loss_key is not None:
            pks = (self.recognised_loss_key,)
        if not pks:
            raise ValueError("IndemnityPayoff requires recognised_loss_key or period_loss_keys")
        object.__setattr__(self, "period_loss_keys", pks)
        if not isinstance(self.deductible, DeductibleSpec):
            raise TypeError("deductible must be a DeductibleSpec")
        if self.payout_limit is not None:
            pl = _exact_decimal(self.payout_limit, "payout_limit")
            if pl < _ZERO:
                raise ValueError("payout_limit must be >= 0")
            object.__setattr__(self, "payout_limit", pl)
        if self.aggregate_limit is not None:
            al = _exact_decimal(self.aggregate_limit, "aggregate_limit")
            if al < _ZERO:
                raise ValueError("aggregate_limit must be >= 0")
            object.__setattr__(self, "aggregate_limit", al)
        ad = _exact_decimal(self.aggregate_deductible, "aggregate_deductible")
        if ad < _ZERO:
            raise ValueError("aggregate_deductible must be >= 0")
        object.__setattr__(self, "aggregate_deductible", ad)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:loss:{k}",
                dependency_kind="external_loss_recognition",
                target_reference=k,
            )
            for k in self.period_loss_keys
        ]
        if self.claim_eligibility_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:eligibility",
                    dependency_kind="external_claim_eligibility",
                    target_reference=self.claim_eligibility_key,
                )
            )
        return tuple(deps)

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

        period_payouts: list[Decimal] = []
        missing: list[str] = []
        for k in self.period_loss_keys:
            lv, ok = resolve_linear_input(context, k)
            if not ok or lv is None:
                missing.append(k)
                continue
            period_payouts.append(
                compute_indemnity_payout(
                    lv,
                    deductible=self.deductible,
                    payout_limit=self.payout_limit,
                    coinsurance_share=self.coinsurance_share,
                )
            )

        if missing:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if period_payouts else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        if self.aggregate_limit is not None:
            agg_ev = apply_aggregate_limit(
                period_payouts,
                aggregate_limit=self.aggregate_limit,
                aggregate_deductible=self.aggregate_deductible,
            )
            total = agg_ev.total_payout
        else:
            total = max(sum(period_payouts, _ZERO) - self.aggregate_deductible, _ZERO)

        signed = apply_rounding(
            total * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(f"periods_evaluated={len(period_payouts)}",),
        )
