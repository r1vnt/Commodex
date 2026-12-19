"""Autocallable structured payoff with explicit schedule, coupons, and non-extinguishing termination (Section 28.4)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseStructuredPayoff, resolve_structured_value
from .termination import TerminationPolicy, TerminationReason, TerminationState

__all__ = (
    "AutocallCouponPolicy",
    "AutocallObservationSpec",
    "AutocallablePayoff",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


class AutocallCouponPolicy(StrEnum):
    """Coupon payment policy across autocall observation dates."""

    NONE = "none"
    FIXED = "fixed"  # Unconditional coupon on each live period
    CONTINGENT = "contingent"  # Paid if observation >= coupon_barrier
    MEMORY = "memory"  # Unpaid coupons retained and paid on next period meeting coupon_barrier


@dataclass(frozen=True, slots=True, kw_only=True)
class AutocallObservationSpec:
    """Single scheduled observation date in an autocallable structure."""

    period_id: str
    observation_key: str
    autocall_barrier: Decimal | None = None  # Price/level triggering early redemption (None on non-callable dates)
    coupon_barrier: Decimal | None = None  # Price/level for contingent/memory coupon
    coupon_rate: Decimal = _ZERO  # Coupon rate as fraction of notional
    redemption_rate: Decimal = _ONE  # Principal redemption rate upon autocall (e.g. 1.0 = 100%)

    def __post_init__(self) -> None:
        object.__setattr__(self, "period_id", _text(self.period_id, "period_id"))
        object.__setattr__(self, "observation_key", _text(self.observation_key, "observation_key"))
        if self.autocall_barrier is not None:
            object.__setattr__(self, "autocall_barrier", _exact_decimal(self.autocall_barrier, "autocall_barrier"))
        if self.coupon_barrier is not None:
            object.__setattr__(self, "coupon_barrier", _exact_decimal(self.coupon_barrier, "coupon_barrier"))
        cr = _exact_decimal(self.coupon_rate, "coupon_rate")
        rr = _exact_decimal(self.redemption_rate, "redemption_rate")
        if cr < _ZERO or rr < _ZERO:
            raise ValueError("coupon_rate and redemption_rate must be >= 0")
        object.__setattr__(self, "coupon_rate", cr)
        object.__setattr__(self, "redemption_rate", rr)


@dataclass(frozen=True, kw_only=True)
class AutocallablePayoff(BaseStructuredPayoff):
    """Autocallable note with explicit observation schedule, coupon policy, and termination state.

    Cancels future scheduled observations upon autocall while NEVER extinguishing previously
    accrued or paid coupon obligations.
    """

    observations: tuple[AutocallObservationSpec, ...]
    initial_level: Decimal
    coupon_policy: AutocallCouponPolicy = AutocallCouponPolicy.MEMORY
    maturity_protection_barrier: Decimal | None = None  # Downside knock-in / European put barrier at maturity
    barrier_inclusive: bool = True
    prior_accrued_unpaid: Decimal = _ZERO  # Previously accrued obligations preserved on termination

    def __post_init__(self) -> None:
        super().__post_init__()
        obs = tuple(self.observations)
        if not obs:
            raise ValueError("AutocallablePayoff requires at least one AutocallObservationSpec")
        for o in obs:
            if not isinstance(o, AutocallObservationSpec):
                raise TypeError("observations must contain AutocallObservationSpec instances")
        object.__setattr__(self, "observations", obs)
        il = _exact_decimal(self.initial_level, "initial_level")
        if il <= _ZERO:
            raise ValueError("initial_level must be > 0")
        object.__setattr__(self, "initial_level", il)
        cp = (
            self.coupon_policy
            if isinstance(self.coupon_policy, AutocallCouponPolicy)
            else AutocallCouponPolicy(str(self.coupon_policy))
        )
        object.__setattr__(self, "coupon_policy", cp)
        if self.maturity_protection_barrier is not None:
            object.__setattr__(
                self,
                "maturity_protection_barrier",
                _exact_decimal(self.maturity_protection_barrier, "maturity_protection_barrier"),
            )
        pau = _exact_decimal(self.prior_accrued_unpaid, "prior_accrued_unpaid")
        if pau < _ZERO:
            raise ValueError("prior_accrued_unpaid must be >= 0")
        object.__setattr__(self, "prior_accrued_unpaid", pau)

    def get_underlying_references(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(o.observation_key for o in self.observations))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return tuple(
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:{o.period_id}",
                dependency_kind="observable",
                target_reference=o.observation_key,
            )
            for o in self.observations
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        total_coupons = self.prior_accrued_unpaid
        memory_unpaid = _ZERO
        autocalled = False
        autocall_period: str | None = None
        redemption_amt = _ZERO
        comp_results: list[PayoffResult] = []
        cancelled: list[str] = []
        unresolved: list[str] = []
        last_spot: Decimal | None = None
        realised = 0

        for idx, o in enumerate(self.observations):
            if autocalled:
                cancelled.append(o.period_id)
                continue

            spot, ok = resolve_structured_value(context, o.observation_key)
            if not ok or spot is None:
                unresolved.append(o.observation_key)
                continue
            realised += 1
            last_spot = spot

            # Coupon determination
            period_coupon = _ZERO
            base_coupon = self.notional * o.coupon_rate
            if self.coupon_policy is AutocallCouponPolicy.FIXED:
                period_coupon = base_coupon
            elif self.coupon_policy in (AutocallCouponPolicy.CONTINGENT, AutocallCouponPolicy.MEMORY):
                cb = o.coupon_barrier if o.coupon_barrier is not None else o.autocall_barrier
                hit_c = True if cb is None else ((spot >= cb) if self.barrier_inclusive else (spot > cb))
                if hit_c:
                    period_coupon = base_coupon + (memory_unpaid if self.coupon_policy is AutocallCouponPolicy.MEMORY else _ZERO)
                    memory_unpaid = _ZERO
                elif self.coupon_policy is AutocallCouponPolicy.MEMORY:
                    memory_unpaid += base_coupon

            total_coupons += period_coupon

            # Autocall trigger check
            period_red = _ZERO
            if o.autocall_barrier is not None:
                hit_ac = (spot >= o.autocall_barrier) if self.barrier_inclusive else (spot > o.autocall_barrier)
                if hit_ac:
                    autocalled = True
                    autocall_period = o.period_id
                    period_red = self.notional * o.redemption_rate
                    redemption_amt = period_red

            comp_results.append(
                PayoffResult(
                    payoff_id=f"{self.payoff_id}:{o.period_id}",
                    status=EvaluationStatus.COMPLETE,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=period_coupon + period_red,
                    currency=self.currency,
                    unit=self.currency,
                )
            )

        if unresolved:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if realised > 0 else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(unresolved)),
                component_results=tuple(comp_results),
            )

        # Terminal redemption if never autocalled
        if not autocalled:
            assert last_spot is not None
            if self.maturity_protection_barrier is not None and last_spot < self.maturity_protection_barrier:
                redemption_amt = self.notional * (last_spot / self.initial_level)
            else:
                redemption_amt = self.notional

        total = total_coupons + redemption_amt
        tstate = TerminationState(
            is_terminated=True,
            terminated_at_period=autocall_period if autocalled else self.observations[-1].period_id,
            reason=TerminationReason.AUTOCALL if autocalled else TerminationReason.MATURITY,
            policy=TerminationPolicy.CANCEL_FUTURE_KEEP_ACCRUED,
            preserved_accrued_amount=total_coupons,
            cancelled_period_ids=tuple(cancelled),
        )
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
            component_results=tuple(comp_results),
            resulting_state=tstate.to_payoff_state(f"{self.payoff_id}:termination"),
            diagnostics=(
                f"autocalled={autocalled}",
                f"total_coupons={format(total_coupons.normalize(), 'f')}",
                f"redemption_amount={format(redemption_amt.normalize(), 'f')}",
            ),
        )
