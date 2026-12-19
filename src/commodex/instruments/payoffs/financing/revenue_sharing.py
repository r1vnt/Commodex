"""Revenue sharing payoff — flat or tiered share of recognised commodity revenue (Section 26.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseFinancingPayoff

__all__ = (
    "RevenueShareTier",
    "RevenueSharingPayoff",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class RevenueShareTier:
    """Progressive revenue-sharing tier applying ``share_fraction`` above ``from_revenue``."""

    from_revenue: Decimal
    share_fraction: Decimal  # Fraction in [0, 1]

    def __post_init__(self) -> None:
        fr = _exact_decimal(self.from_revenue, "from_revenue")
        sf = _exact_decimal(self.share_fraction, "share_fraction")
        if fr < _ZERO:
            raise ValueError("from_revenue must be >= 0")
        if sf < _ZERO or sf > Decimal("1"):
            raise ValueError("share_fraction must lie in [0, 1]")
        object.__setattr__(self, "from_revenue", fr)
        object.__setattr__(self, "share_fraction", sf)


@dataclass(frozen=True, kw_only=True)
class RevenueSharingPayoff(BaseFinancingPayoff):
    """Contractual percentage (flat or progressively tiered) of specified recognised revenue."""

    recognised_revenue_key: str
    share_fraction: Decimal = _ZERO  # Flat share when tiers is empty
    hurdle_revenue: Decimal = _ZERO  # Revenue deductible before sharing applies
    tiers: tuple[RevenueShareTier, ...] = ()
    payment_cap: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "recognised_revenue_key", _text(self.recognised_revenue_key, "recognised_revenue_key"))
        sf = _exact_decimal(self.share_fraction, "share_fraction")
        if sf < _ZERO or sf > Decimal("1"):
            raise ValueError("share_fraction must lie in [0, 1]")
        object.__setattr__(self, "share_fraction", sf)
        hr = _exact_decimal(self.hurdle_revenue, "hurdle_revenue")
        if hr < _ZERO:
            raise ValueError("hurdle_revenue must be >= 0")
        object.__setattr__(self, "hurdle_revenue", hr)
        ts = tuple(self.tiers)
        for t in ts:
            if not isinstance(t, RevenueShareTier):
                raise TypeError("tiers must contain RevenueShareTier instances")
        object.__setattr__(self, "tiers", ts)
        if not ts and sf == _ZERO:
            raise ValueError("RevenueSharingPayoff requires positive share_fraction or non-empty tiers")
        if self.payment_cap is not None:
            pc = _exact_decimal(self.payment_cap, "payment_cap")
            if pc < _ZERO:
                raise ValueError("payment_cap must be >= 0")
            object.__setattr__(self, "payment_cap", pc)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:recognised_revenue",
                dependency_kind="observable",
                target_reference=self.recognised_revenue_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        rev, ok_r = resolve_linear_input(context, self.recognised_revenue_key)
        if not ok_r or rev is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.recognised_revenue_key,),
            )

        eligible_rev = max(rev - self.hurdle_revenue, _ZERO)
        if not self.tiers:
            amt = eligible_rev * self.share_fraction
        else:
            ordered = sorted(self.tiers, key=lambda t: t.from_revenue)
            amt = _ZERO
            for idx, tier in enumerate(ordered):
                if eligible_rev <= tier.from_revenue:
                    break
                upper = ordered[idx + 1].from_revenue if idx + 1 < len(ordered) else eligible_rev
                band = min(eligible_rev, upper) - tier.from_revenue
                if band > _ZERO:
                    amt += band * tier.share_fraction

        if self.payment_cap is not None and amt > self.payment_cap:
            amt = self.payment_cap
        signed = apply_rounding(
            amt * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=eligible_rev * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(f"eligible_revenue={format(eligible_rev.normalize(), 'f')}",),
        )
