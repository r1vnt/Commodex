"""Parametric protection payoff ``Pi = C * 1_{X in A}``, graduated ramps, and stepped tiers (Section 27)."""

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
from .aggregate_limit import apply_aggregate_limit
from .base import BaseInsurancePayoff, ExternalClaimEligibility, resolve_external_claim_eligibility
from .payout_limit import apply_payout_limit

__all__ = (
    "ParametricPayoutMode",
    "ParametricTriggerDirection",
    "ParametricStepTier",
    "evaluate_parametric_index",
    "ParametricPayoff",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


class ParametricPayoutMode(StrEnum):
    """Payout schedule shape once a parametric trigger index breaches thresholds."""

    BINARY = "binary"  # Fixed payout C if X in A, else 0
    GRADUATED_LINEAR = "graduated_linear"  # Linear ramp from trigger_level (0%) to exhaustion_level (100% of C)
    STEPPED_TIERS = "stepped_tiers"  # Discrete step payouts at progressively deeper trigger levels


class ParametricTriggerDirection(StrEnum):
    """Direction of trigger breach defining the event set A."""

    ABOVE = "above"  # X > trigger
    AT_OR_ABOVE = "at_or_above"  # X >= trigger
    BELOW = "below"  # X < trigger
    AT_OR_BELOW = "at_or_below"  # X <= trigger
    IN_RANGE = "in_range"  # lower <= X <= upper


@dataclass(frozen=True, slots=True, kw_only=True)
class ParametricStepTier:
    """Single discrete tier for ``STEPPED_TIERS`` parametric payouts (highest breached tier applies)."""

    threshold: Decimal
    payout_amount: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "threshold", _exact_decimal(self.threshold, "threshold"))
        pa = _exact_decimal(self.payout_amount, "payout_amount")
        if pa < _ZERO:
            raise ValueError("payout_amount must be >= 0")
        object.__setattr__(self, "payout_amount", pa)


def evaluate_parametric_index(
    index_value: Decimal,
    *,
    payout_mode: ParametricPayoutMode,
    trigger_direction: ParametricTriggerDirection,
    payout_amount: Decimal = _ZERO,
    trigger_level: Decimal | None = None,
    exhaustion_level: Decimal | None = None,
    lower_bound: Decimal | None = None,
    upper_bound: Decimal | None = None,
    step_tiers: tuple[ParametricStepTier, ...] = (),
) -> Decimal:
    """Evaluate exact parametric payout for a single scalar index value X."""
    x = _exact_decimal(index_value, "index_value")
    c = _exact_decimal(payout_amount, "payout_amount")

    if payout_mode is ParametricPayoutMode.BINARY:
        if trigger_direction is ParametricTriggerDirection.IN_RANGE:
            assert lower_bound is not None and upper_bound is not None
            return c if (lower_bound <= x <= upper_bound) else _ZERO
        assert trigger_level is not None
        if trigger_direction is ParametricTriggerDirection.ABOVE:
            return c if x > trigger_level else _ZERO
        if trigger_direction is ParametricTriggerDirection.AT_OR_ABOVE:
            return c if x >= trigger_level else _ZERO
        if trigger_direction is ParametricTriggerDirection.BELOW:
            return c if x < trigger_level else _ZERO
        return c if x <= trigger_level else _ZERO

    if payout_mode is ParametricPayoutMode.GRADUATED_LINEAR:
        assert trigger_level is not None and exhaustion_level is not None
        if trigger_direction in (ParametricTriggerDirection.ABOVE, ParametricTriggerDirection.AT_OR_ABOVE):
            if exhaustion_level <= trigger_level:
                raise ValueError("For upward graduated parametric payoff, exhaustion_level must exceed trigger_level")
            if x <= trigger_level:
                return _ZERO
            frac = min((x - trigger_level) / (exhaustion_level - trigger_level), _ONE)
            return c * frac
        if trigger_direction in (ParametricTriggerDirection.BELOW, ParametricTriggerDirection.AT_OR_BELOW):
            if exhaustion_level >= trigger_level:
                raise ValueError("For downward graduated parametric payoff, exhaustion_level must be below trigger_level")
            if x >= trigger_level:
                return _ZERO
            frac = min((trigger_level - x) / (trigger_level - exhaustion_level), _ONE)
            return c * frac
        raise ValueError("GRADUATED_LINEAR does not support IN_RANGE trigger_direction")

    # STEPPED_TIERS: select maximum payout among all breached tiers
    best = _ZERO
    for tier in step_tiers:
        hit = (
            (x > tier.threshold)
            if trigger_direction is ParametricTriggerDirection.ABOVE
            else (x >= tier.threshold)
            if trigger_direction is ParametricTriggerDirection.AT_OR_ABOVE
            else (x < tier.threshold)
            if trigger_direction is ParametricTriggerDirection.BELOW
            else (x <= tier.threshold)
        )
        if hit and tier.payout_amount > best:
            best = tier.payout_amount
    return best


@dataclass(frozen=True, kw_only=True)
class ParametricPayoff(BaseInsurancePayoff):
    """Parametric protection supporting binary, graduated-linear, stepped tiers, and multi-period aggregate limits."""

    index_key: str | None = None
    period_index_keys: tuple[str, ...] = ()
    payout_mode: ParametricPayoutMode = ParametricPayoutMode.BINARY
    trigger_direction: ParametricTriggerDirection = ParametricTriggerDirection.ABOVE
    payout_amount: Decimal = _ZERO  # Max payout C for BINARY / GRADUATED_LINEAR
    trigger_level: Decimal | None = None
    exhaustion_level: Decimal | None = None
    lower_bound: Decimal | None = None
    upper_bound: Decimal | None = None
    step_tiers: tuple[ParametricStepTier, ...] = ()
    per_occurrence_limit: Decimal | None = None
    aggregate_limit: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.index_key is not None:
            object.__setattr__(self, "index_key", _text(self.index_key, "index_key"))
        pks = tuple(_text(k, "period_index_key") for k in self.period_index_keys)
        if not pks and self.index_key is not None:
            pks = (self.index_key,)
        if not pks:
            raise ValueError("ParametricPayoff requires index_key or period_index_keys")
        object.__setattr__(self, "period_index_keys", pks)

        pm = (
            self.payout_mode
            if isinstance(self.payout_mode, ParametricPayoutMode)
            else ParametricPayoutMode(str(self.payout_mode))
        )
        td = (
            self.trigger_direction
            if isinstance(self.trigger_direction, ParametricTriggerDirection)
            else ParametricTriggerDirection(str(self.trigger_direction))
        )
        object.__setattr__(self, "payout_mode", pm)
        object.__setattr__(self, "trigger_direction", td)
        pa = _exact_decimal(self.payout_amount, "payout_amount")
        if pa < _ZERO:
            raise ValueError("payout_amount must be >= 0")
        object.__setattr__(self, "payout_amount", pa)

        for attr in ("trigger_level", "exhaustion_level", "lower_bound", "upper_bound", "per_occurrence_limit", "aggregate_limit"):
            val = getattr(self, attr)
            if val is not None:
                object.__setattr__(self, attr, _exact_decimal(val, attr))

        tiers = tuple(self.step_tiers)
        for t in tiers:
            if not isinstance(t, ParametricStepTier):
                raise TypeError("step_tiers must contain ParametricStepTier instances")
        object.__setattr__(self, "step_tiers", tiers)

        if pm is ParametricPayoutMode.BINARY:
            if td is ParametricTriggerDirection.IN_RANGE:
                if self.lower_bound is None or self.upper_bound is None or self.lower_bound > self.upper_bound:
                    raise ValueError("IN_RANGE binary parametric payoff requires valid lower_bound <= upper_bound")
            elif self.trigger_level is None:
                raise ValueError("BINARY parametric payoff requires trigger_level")
        elif pm is ParametricPayoutMode.GRADUATED_LINEAR:
            if self.trigger_level is None or self.exhaustion_level is None:
                raise ValueError("GRADUATED_LINEAR parametric payoff requires trigger_level and exhaustion_level")
        else:
            if not tiers:
                raise ValueError("STEPPED_TIERS parametric payoff requires at least one ParametricStepTier")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return tuple(
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:index:{k}",
                dependency_kind="parametric_index",
                target_reference=k,
            )
            for k in self.period_index_keys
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

        period_vals: list[Decimal] = []
        missing: list[str] = []
        for k in self.period_index_keys:
            x, ok = resolve_linear_input(context, k)
            if not ok or x is None:
                missing.append(k)
                continue
            raw_p = evaluate_parametric_index(
                x,
                payout_mode=self.payout_mode,
                trigger_direction=self.trigger_direction,
                payout_amount=self.payout_amount,
                trigger_level=self.trigger_level,
                exhaustion_level=self.exhaustion_level,
                lower_bound=self.lower_bound,
                upper_bound=self.upper_bound,
                step_tiers=self.step_tiers,
            )
            period_vals.append(apply_payout_limit(raw_p, self.per_occurrence_limit))

        if missing:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if period_vals else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        if self.aggregate_limit is not None:
            total = apply_aggregate_limit(period_vals, aggregate_limit=self.aggregate_limit).total_payout
        else:
            total = sum(period_vals, _ZERO)

        signed = apply_rounding(
            total * self.coinsurance_share * self.contract_multiplier * self.position_side.sign,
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
            diagnostics=(
                f"payout_mode={self.payout_mode.value}",
                f"periods_evaluated={len(period_vals)}",
            ),
        )
