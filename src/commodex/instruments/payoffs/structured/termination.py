"""Explicit termination state and post-termination preservation rules for structured payoffs (Section 28.3/28.4).

Once an eligible termination condition occurs (autocall, knock-out, target redemption, call/put),
future scheduled components are cancelled only where contractual terms require it; previously
accrued or outstanding obligations are NEVER automatically extinguished.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from enum import StrEnum

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from ..types import PayoffState

__all__ = (
    "TerminationReason",
    "TerminationPolicy",
    "TerminationState",
)

_ZERO = Decimal("0")


class TerminationReason(StrEnum):
    """Contractual cause of structured product termination."""

    NONE = "none"
    KNOCK_OUT = "knock_out"
    AUTOCALL = "autocall"
    TARGET_REACHED = "target_reached"
    ISSUER_CALL = "issuer_call"
    HOLDER_PUT = "holder_put"
    CANCELLATION = "cancellation"
    MATURITY = "maturity"


class TerminationPolicy(StrEnum):
    """Treatment of scheduled future and previously accrued obligations upon termination."""

    CANCEL_FUTURE_KEEP_ACCRUED = "cancel_future_keep_accrued"
    KEEP_ALL_WITH_REDEMPTION = "keep_all_with_redemption"
    SETTLE_WITH_BREAK_FEE = "settle_with_break_fee"


@dataclass(frozen=True, slots=True, kw_only=True)
class TerminationState:
    """Immutable audit state capturing early termination while preserving accrued obligations."""

    is_terminated: bool = False
    terminated_at_period: str | None = None
    reason: TerminationReason = TerminationReason.NONE
    policy: TerminationPolicy = TerminationPolicy.CANCEL_FUTURE_KEEP_ACCRUED
    preserved_accrued_amount: Decimal = _ZERO
    cancelled_period_ids: tuple[str, ...] = ()
    post_termination_obligations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.is_terminated, bool):
            raise TypeError("is_terminated must be a bool")
        if self.terminated_at_period is not None:
            object.__setattr__(self, "terminated_at_period", _text(self.terminated_at_period, "terminated_at_period"))
        r = self.reason if isinstance(self.reason, TerminationReason) else TerminationReason(str(self.reason))
        p = self.policy if isinstance(self.policy, TerminationPolicy) else TerminationPolicy(str(self.policy))
        object.__setattr__(self, "reason", r)
        object.__setattr__(self, "policy", p)
        object.__setattr__(
            self, "preserved_accrued_amount", _exact_decimal(self.preserved_accrued_amount, "preserved_accrued_amount")
        )
        object.__setattr__(self, "cancelled_period_ids", tuple(str(x) for x in self.cancelled_period_ids))
        object.__setattr__(self, "post_termination_obligations", tuple(str(x) for x in self.post_termination_obligations))

    def to_payoff_state(
        self,
        state_id: str = "termination_state",
        *,
        as_of: datetime | None = None,
    ) -> PayoffState:
        ts = as_of if as_of is not None else datetime(1970, 1, 1, tzinfo=timezone.utc)
        return PayoffState(
            state_id=state_id,
            as_of=ts,
            values={
                "is_terminated": self.is_terminated,
                "terminated_at_period": self.terminated_at_period,
                "termination_reason": self.reason.value,
                "termination_policy": self.policy.value,
                "preserved_accrued_amount": self.preserved_accrued_amount,
                "cancelled_period_ids": self.cancelled_period_ids,
                "post_termination_obligations": self.post_termination_obligations,
            },
        )

    @classmethod
    def from_payoff_state(cls, state: PayoffState) -> TerminationState:
        v = state.values
        return cls(
            is_terminated=bool(v.get("is_terminated", False)),
            terminated_at_period=v.get("terminated_at_period"),
            reason=TerminationReason(str(v.get("termination_reason", "none"))),
            policy=TerminationPolicy(str(v.get("termination_policy", "cancel_future_keep_accrued"))),
            preserved_accrued_amount=_exact_decimal(v.get("preserved_accrued_amount", _ZERO), "preserved_accrued_amount"),
            cancelled_period_ids=tuple(v.get("cancelled_period_ids", ())),
            post_termination_obligations=tuple(v.get("post_termination_obligations", ())),
        )
