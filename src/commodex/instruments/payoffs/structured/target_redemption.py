"""Target Redemption structure (TARF / TARN) with explicit cumulative target state (Section 28.3)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult, PayoffState
from .base import BaseStructuredPayoff, extract_state_as_of, resolve_structured_value

__all__ = (
    "TargetFinalObservationTreatment",
    "TargetPeriodSpec",
    "TargetRedemptionState",
    "TargetRedemptionPayoff",
)

_ZERO = Decimal("0")


class TargetFinalObservationTreatment(StrEnum):
    """Contractual rule for the observation that reaches or exceeds the cumulative target."""

    FULL_PAYMENT = "full_payment"  # Pay the target-reaching observation in full
    CLIP_TO_TARGET = "clip_to_target"  # Cap the final positive payment to the remaining target
    NO_EXCESS_TERMINATE = "no_excess_terminate"  # Pay 0 on the breaching period and terminate


@dataclass(frozen=True, slots=True, kw_only=True)
class TargetPeriodSpec:
    """Single fixing period inside a Target Redemption Forward / Note."""

    period_id: str
    price_key: str
    strike: Decimal | None = None
    quantity: Decimal | None = None
    downside_leverage: Decimal | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "period_id", _text(self.period_id, "period_id"))
        object.__setattr__(self, "price_key", _text(self.price_key, "price_key"))
        if self.strike is not None:
            object.__setattr__(self, "strike", _exact_decimal(self.strike, "strike"))
        if self.quantity is not None:
            q = _exact_decimal(self.quantity, "quantity")
            if q < _ZERO:
                raise ValueError("quantity must be >= 0")
            object.__setattr__(self, "quantity", q)
        if self.downside_leverage is not None:
            dl = _exact_decimal(self.downside_leverage, "downside_leverage")
            if dl < _ZERO:
                raise ValueError("downside_leverage must be >= 0")
            object.__setattr__(self, "downside_leverage", dl)


@dataclass(frozen=True, slots=True, kw_only=True)
class TargetRedemptionState:
    """Explicit immutable state for target redemption structures (Section 28.3)."""

    cumulative_qualifying: Decimal
    target_amount: Decimal
    remaining_target: Decimal
    is_terminated: bool
    terminated_at_period: str | None = None
    final_observation_clipped_by: Decimal = _ZERO
    cancelled_period_ids: tuple[str, ...] = ()
    post_termination_obligations: tuple[str, ...] = ()

    def to_payoff_state(
        self,
        state_id: str = "target_redemption_state",
        *,
        as_of: datetime | None = None,
    ) -> PayoffState:
        ts = as_of if as_of is not None else datetime(1970, 1, 1, tzinfo=timezone.utc)
        return PayoffState(
            state_id=state_id,
            as_of=ts,
            values={
                "cumulative_qualifying": self.cumulative_qualifying,
                "target_amount": self.target_amount,
                "remaining_target": self.remaining_target,
                "is_terminated": self.is_terminated,
                "terminated_at_period": self.terminated_at_period,
                "final_observation_clipped_by": self.final_observation_clipped_by,
                "cancelled_period_ids": self.cancelled_period_ids,
                "post_termination_obligations": self.post_termination_obligations,
            },
        )

    @classmethod
    def from_payoff_state(cls, state: PayoffState) -> TargetRedemptionState:
        v = state.values
        return cls(
            cumulative_qualifying=_exact_decimal(v.get("cumulative_qualifying", _ZERO), "cumulative_qualifying"),
            target_amount=_exact_decimal(v.get("target_amount", _ZERO), "target_amount"),
            remaining_target=_exact_decimal(v.get("remaining_target", _ZERO), "remaining_target"),
            is_terminated=bool(v.get("is_terminated", False)),
            terminated_at_period=v.get("terminated_at_period"),
            final_observation_clipped_by=_exact_decimal(
                v.get("final_observation_clipped_by", _ZERO), "final_observation_clipped_by"
            ),
            cancelled_period_ids=tuple(v.get("cancelled_period_ids", ())),
            post_termination_obligations=tuple(v.get("post_termination_obligations", ())),
        )


@dataclass(frozen=True, kw_only=True)
class TargetRedemptionPayoff(BaseStructuredPayoff):
    """Target Redemption Forward / Note (TARF / TARN) terminating when cumulative qualifying gains hit target."""

    periods: tuple[TargetPeriodSpec, ...]
    target_amount: Decimal
    strike: Decimal
    quantity: Decimal = Decimal("1")
    downside_leverage: Decimal = Decimal("1")  # Multiplier on negative periods (e.g. 2.0 for leveraged TARF)
    is_buyer: bool = True  # True: gain when S_t > K; False: gain when S_t < K
    final_observation_treatment: TargetFinalObservationTreatment = TargetFinalObservationTreatment.CLIP_TO_TARGET
    prior_cumulative_qualifying: Decimal = _ZERO
    post_termination_redemption: Decimal = _ZERO  # e.g. principal return upon TARN redemption

    def __post_init__(self) -> None:
        super().__post_init__()
        ps = tuple(self.periods)
        if not ps:
            raise ValueError("TargetRedemptionPayoff requires at least one TargetPeriodSpec")
        for p in ps:
            if not isinstance(p, TargetPeriodSpec):
                raise TypeError("periods must contain TargetPeriodSpec instances")
        object.__setattr__(self, "periods", ps)
        ta = _exact_decimal(self.target_amount, "target_amount")
        if ta <= _ZERO:
            raise ValueError("target_amount must be > 0")
        object.__setattr__(self, "target_amount", ta)
        object.__setattr__(self, "strike", _exact_decimal(self.strike, "strike"))
        q = _exact_decimal(self.quantity, "quantity")
        dl = _exact_decimal(self.downside_leverage, "downside_leverage")
        pcq = _exact_decimal(self.prior_cumulative_qualifying, "prior_cumulative_qualifying")
        ptr = _exact_decimal(self.post_termination_redemption, "post_termination_redemption")
        if q < _ZERO or dl < _ZERO or pcq < _ZERO or ptr < _ZERO:
            raise ValueError("quantity, downside_leverage, prior_cumulative_qualifying, and post_termination_redemption must be >= 0")
        object.__setattr__(self, "quantity", q)
        object.__setattr__(self, "downside_leverage", dl)
        object.__setattr__(self, "prior_cumulative_qualifying", pcq)
        object.__setattr__(self, "post_termination_redemption", ptr)
        fot = (
            self.final_observation_treatment
            if isinstance(self.final_observation_treatment, TargetFinalObservationTreatment)
            else TargetFinalObservationTreatment(str(self.final_observation_treatment))
        )
        object.__setattr__(self, "final_observation_treatment", fot)

    def get_underlying_references(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(p.price_key for p in self.periods))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return tuple(
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:{p.period_id}",
                dependency_kind="observable",
                target_reference=p.price_key,
            )
            for p in self.periods
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        cum_qual = self.prior_cumulative_qualifying
        terminated = cum_qual >= self.target_amount
        term_period: str | None = None
        clipped_by = _ZERO
        total_cash = _ZERO
        comp_results: list[PayoffResult] = []
        unresolved: list[str] = []
        cancelled: list[str] = []
        realised = 0

        for p in self.periods:
            if terminated:
                cancelled.append(p.period_id)
                continue

            spot, ok = resolve_structured_value(context, p.price_key)
            if not ok or spot is None:
                unresolved.append(p.price_key)
                continue
            realised += 1

            k = p.strike if p.strike is not None else self.strike
            q = p.quantity if p.quantity is not None else self.quantity
            dl = p.downside_leverage if p.downside_leverage is not None else self.downside_leverage
            raw_diff = (spot - k) if self.is_buyer else (k - spot)

            if raw_diff >= _ZERO:
                gain = q * raw_diff
                remaining = max(self.target_amount - cum_qual, _ZERO)
                if cum_qual + gain >= self.target_amount:
                    terminated = True
                    term_period = p.period_id
                    if self.final_observation_treatment is TargetFinalObservationTreatment.CLIP_TO_TARGET:
                        clipped_by = gain - remaining
                        period_cash = remaining
                        cum_qual = self.target_amount
                    elif self.final_observation_treatment is TargetFinalObservationTreatment.FULL_PAYMENT:
                        period_cash = gain
                        cum_qual += gain
                    else:
                        clipped_by = gain
                        period_cash = _ZERO
                        cum_qual = self.target_amount
                else:
                    period_cash = gain
                    cum_qual += gain
            else:
                # Negative periods settle with downside leverage and do not erode positive qualifying target
                period_cash = q * raw_diff * dl

            total_cash += period_cash
            comp_results.append(
                PayoffResult(
                    payoff_id=f"{self.payoff_id}:{p.period_id}",
                    status=EvaluationStatus.COMPLETE,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=period_cash,
                    quantity=q,
                    currency=self.currency,
                    unit=self.currency,
                )
            )

        if unresolved:
            rem = max(self.target_amount - cum_qual, _ZERO)
            st = TargetRedemptionState(
                cumulative_qualifying=cum_qual,
                target_amount=self.target_amount,
                remaining_target=rem,
                is_terminated=terminated,
                terminated_at_period=term_period,
                final_observation_clipped_by=clipped_by,
                cancelled_period_ids=tuple(cancelled),
            )
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if realised > 0 else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(unresolved)),
                component_results=tuple(comp_results),
                resulting_state=st.to_payoff_state(f"{self.payoff_id}:state", as_of=extract_state_as_of(context)),
            )

        post_obs: tuple[str, ...] = ()
        if terminated and self.post_termination_redemption > _ZERO:
            total_cash += self.post_termination_redemption
            post_obs = (f"post_termination_redemption={format(self.post_termination_redemption.normalize(), 'f')}",)

        rem = max(self.target_amount - cum_qual, _ZERO)
        state = TargetRedemptionState(
            cumulative_qualifying=cum_qual,
            target_amount=self.target_amount,
            remaining_target=rem,
            is_terminated=terminated,
            terminated_at_period=term_period,
            final_observation_clipped_by=clipped_by,
            cancelled_period_ids=tuple(cancelled),
            post_termination_obligations=post_obs,
        )
        signed = apply_rounding(
            total_cash * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            currency=self.currency,
            unit=self.currency,
            component_results=tuple(comp_results),
            resulting_state=state.to_payoff_state(f"{self.payoff_id}:state", as_of=extract_state_as_of(context)),
            diagnostics=(
                f"cumulative_qualifying={format(cum_qual.normalize(), 'f')}",
                f"remaining_target={format(rem.normalize(), 'f')}",
                f"terminated={terminated}",
            ),
        )
