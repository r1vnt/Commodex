"""Operational / business interruption protection payoff with waiting-period time deductible (Section 27)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseInsurancePayoff, ExternalClaimEligibility, resolve_external_claim_eligibility
from .payout_limit import apply_payout_limit

__all__ = ("InterruptionPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class InterruptionPayoff(BaseInsurancePayoff):
    """Business/plant/pipeline interruption coverage: ``min(L_max, max(T_outage - T_waiting, 0) * R * (1 - residual))``."""

    outage_duration_key: str  # Confirmed interruption duration in contractual time unit (e.g. days or hours)
    indemnity_rate_per_period: Decimal  # Agreed daily or hourly business-interruption indemnity rate
    waiting_period: Decimal = _ZERO  # Time deductible (e.g. 3 days or 72 hours)
    max_indemnity_periods: Decimal | None = None  # Maximum covered duration beyond waiting period
    residual_output_fraction: Decimal = _ZERO  # Partial-outage output fraction in [0, 1)
    residual_output_key: str | None = None
    payout_limit: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "outage_duration_key", _text(self.outage_duration_key, "outage_duration_key"))
        ir = _exact_decimal(self.indemnity_rate_per_period, "indemnity_rate_per_period")
        wp = _exact_decimal(self.waiting_period, "waiting_period")
        ro = _exact_decimal(self.residual_output_fraction, "residual_output_fraction")
        if ir < _ZERO or wp < _ZERO:
            raise ValueError("indemnity_rate_per_period and waiting_period must be >= 0")
        if ro < _ZERO or ro >= Decimal("1"):
            raise ValueError("residual_output_fraction must lie in [0, 1)")
        object.__setattr__(self, "indemnity_rate_per_period", ir)
        object.__setattr__(self, "waiting_period", wp)
        object.__setattr__(self, "residual_output_fraction", ro)
        if self.residual_output_key is not None:
            object.__setattr__(self, "residual_output_key", _text(self.residual_output_key, "residual_output_key"))
        if self.max_indemnity_periods is not None:
            mp = _exact_decimal(self.max_indemnity_periods, "max_indemnity_periods")
            if mp < _ZERO:
                raise ValueError("max_indemnity_periods must be >= 0")
            object.__setattr__(self, "max_indemnity_periods", mp)
        if self.payout_limit is not None:
            pl = _exact_decimal(self.payout_limit, "payout_limit")
            if pl < _ZERO:
                raise ValueError("payout_limit must be >= 0")
            object.__setattr__(self, "payout_limit", pl)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:outage_duration",
                dependency_kind="operational_observable",
                target_reference=self.outage_duration_key,
            )
        ]
        if self.residual_output_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:residual_output",
                    dependency_kind="operational_observable",
                    target_reference=self.residual_output_key,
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
            )

        dur, ok_d = resolve_linear_input(context, self.outage_duration_key)
        res_out, ok_r = resolve_linear_input(
            context,
            self.residual_output_key,
            static_value=None if self.residual_output_key is not None else self.residual_output_fraction,
            is_parameter=True,
        )
        missing = [
            *([] if (ok_d and dur is not None) else [self.outage_duration_key]),
            *([] if (ok_r and res_out is not None) else [self.residual_output_key or "residual_output_fraction"]),
        ]
        if missing or dur is None or res_out is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )
        if dur < _ZERO:
            raise ValueError("outage_duration cannot be negative")
        if res_out < _ZERO or res_out > Decimal("1"):
            raise ValueError("residual_output_fraction must lie in [0, 1]")

        covered_dur = max(dur - self.waiting_period, _ZERO)
        if self.max_indemnity_periods is not None and covered_dur > self.max_indemnity_periods:
            covered_dur = self.max_indemnity_periods
        gross = covered_dur * self.indemnity_rate_per_period * (Decimal("1") - res_out)
        payout = apply_payout_limit(gross, self.payout_limit)
        signed = apply_rounding(
            payout * self.coinsurance_share * self.contract_multiplier * self.position_side.sign,
            self.rounding,
            unit=self.currency,
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=covered_dur * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"covered_interruption_duration={format(covered_dur.normalize(), 'f')}",
                f"waiting_period={format(self.waiting_period.normalize(), 'f')}",
            ),
        )
