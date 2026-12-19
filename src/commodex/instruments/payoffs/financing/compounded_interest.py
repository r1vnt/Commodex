"""Compounded interest accrual ``I = P * (prod_i(1 + r_i * alpha_i) - 1)`` (Section 26.1)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from ...observables.rates.compounding import rate_year_fraction
from ...observables.rates.types import RateObservation
from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import (
    BaseFinancingPayoff,
    resolve_accrual_fraction,
    resolve_financing_object,
    resolve_rate_decimal,
)

__all__ = (
    "CompoundingSubPeriod",
    "compute_compounded_interest",
    "CompoundedInterestPayoff",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


@dataclass(frozen=True, slots=True, kw_only=True)
class CompoundingSubPeriod:
    """Single compounding sub-period ``i`` with dates (or explicit ``accrual_fraction``) and rate reference."""

    period_id: str
    start_date: date | None = None
    end_date: date | None = None
    accrual_fraction: Decimal | None = None
    rate_key: str | None = None
    fixed_rate: Decimal | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "period_id", _text(self.period_id, "period_id"))
        if self.rate_key is not None:
            object.__setattr__(self, "rate_key", _text(self.rate_key, "rate_key"))
        if self.fixed_rate is not None:
            object.__setattr__(self, "fixed_rate", _exact_decimal(self.fixed_rate, "fixed_rate"))
        if self.rate_key is None and self.fixed_rate is None:
            raise ValueError(f"CompoundingSubPeriod {self.period_id!r} requires rate_key or fixed_rate")
        if self.accrual_fraction is not None:
            a = _exact_decimal(self.accrual_fraction, "accrual_fraction")
            if a < _ZERO:
                raise ValueError("accrual_fraction must be >= 0")
            object.__setattr__(self, "accrual_fraction", a)
        elif self.start_date is None or self.end_date is None:
            raise ValueError(f"CompoundingSubPeriod {self.period_id!r} requires accrual_fraction or start_date/end_date")


def compute_compounded_interest(
    principal: Decimal,
    rate_alpha_pairs: Sequence[tuple[Decimal, Decimal]],
    *,
    simple_margin_spread: Decimal = _ZERO,
    total_accrual_fraction: Decimal | None = None,
) -> tuple[Decimal, Decimal]:
    """Compute ``(interest, compound_factor)`` for ``I = P * (prod_i(1 + r_i * alpha_i) - 1) + P * s * alpha_tot``."""
    p = _exact_decimal(principal, "principal")
    if p < _ZERO:
        raise ValueError("principal must be >= 0")
    factor = _ONE
    alpha_sum = _ZERO
    for r, a in rate_alpha_pairs:
        rd = _exact_decimal(r, "rate")
        ad = _exact_decimal(a, "alpha")
        if ad < _ZERO:
            raise ValueError("sub-period accrual fraction cannot be negative")
        factor *= _ONE + rd * ad
        alpha_sum += ad
    comp_interest = p * (factor - _ONE)
    spread = _exact_decimal(simple_margin_spread, "simple_margin_spread")
    tot_alpha = _exact_decimal(total_accrual_fraction, "total_accrual_fraction") if total_accrual_fraction is not None else alpha_sum
    margin_interest = p * spread * tot_alpha
    return comp_interest + margin_interest, factor


@dataclass(frozen=True, kw_only=True)
class CompoundedInterestPayoff(BaseFinancingPayoff):
    """Compounded-in-arrears / successive-period interest accrual ``P * (prod_i(1 + r_i * alpha_i) - 1)``."""

    principal: Decimal | None = None
    principal_key: str | None = None
    # Mode A: explicit sub-periods (fixed or floating rate keys)
    sub_periods: tuple[CompoundingSubPeriod, ...] = ()
    # Mode B: sequence of daily RateObservations (e.g. SOFR/SONIA/ESTR) with period end_date
    daily_observations_key: str | None = None
    period_end_date: date | None = None
    spread: Decimal = _ZERO
    compound_spread: bool = False  # False = standard RFR convention (spread accrued simply); True = compounded inside r_i
    rate_floor: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.principal is not None:
            p = _exact_decimal(self.principal, "principal")
            if p < _ZERO:
                raise ValueError("principal must be >= 0")
            object.__setattr__(self, "principal", p)
        if self.principal_key is not None:
            object.__setattr__(self, "principal_key", _text(self.principal_key, "principal_key"))
        if self.principal is None and self.principal_key is None:
            raise ValueError("CompoundedInterestPayoff requires principal or principal_key")
        sps = tuple(self.sub_periods)
        for sp in sps:
            if not isinstance(sp, CompoundingSubPeriod):
                raise TypeError("sub_periods must contain CompoundingSubPeriod instances")
        object.__setattr__(self, "sub_periods", sps)
        if self.daily_observations_key is not None:
            object.__setattr__(self, "daily_observations_key", _text(self.daily_observations_key, "daily_observations_key"))
            if self.period_end_date is None:
                raise ValueError("daily_observations_key requires period_end_date")
        if not sps and self.daily_observations_key is None:
            raise ValueError("CompoundedInterestPayoff requires sub_periods or daily_observations_key")
        object.__setattr__(self, "spread", _exact_decimal(self.spread, "spread"))
        if self.rate_floor is not None:
            object.__setattr__(self, "rate_floor", _exact_decimal(self.rate_floor, "rate_floor"))

    def get_underlying_references(self) -> tuple[str, ...]:
        refs = [sp.rate_key for sp in self.sub_periods if sp.rate_key is not None]
        if self.daily_observations_key is not None:
            refs.append(self.daily_observations_key)
        return tuple(dict.fromkeys(refs))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return tuple(
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:rate:{ref}",
                dependency_kind="rate_observable",
                target_reference=ref,
            )
            for ref in self.get_underlying_references()
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        p, ok_p = resolve_linear_input(
            context,
            self.principal_key,
            static_value=None if self.principal_key is not None else self.principal,
            is_parameter=True,
        )
        missing: list[str] = [] if (ok_p and p is not None) else [self.principal_key or "principal"]

        pairs: list[tuple[Decimal, Decimal]] = []
        resolved_periods = 0

        if self.sub_periods:
            for sp in self.sub_periods:
                r, ok_r = resolve_rate_decimal(context, sp.rate_key, static_value=sp.fixed_rate)
                if not ok_r or r is None:
                    missing.append(sp.rate_key or f"{sp.period_id}:rate")
                    continue
                eff_r = r + (self.spread if self.compound_spread else _ZERO)
                if self.rate_floor is not None and eff_r < self.rate_floor:
                    eff_r = self.rate_floor
                alpha = resolve_accrual_fraction(
                    start_date=sp.start_date,
                    end_date=sp.end_date,
                    day_count_convention=self.day_count_convention,
                    explicit_accrual_fraction=sp.accrual_fraction,
                )
                pairs.append((eff_r, alpha))
                resolved_periods += 1
        else:
            assert self.daily_observations_key is not None and self.period_end_date is not None
            raw_obs, ok_o = resolve_financing_object(context, self.daily_observations_key)
            if not ok_o or raw_obs is None:
                missing.append(self.daily_observations_key)
            else:
                ordered = sorted(tuple(raw_obs), key=lambda o: o.reference_date)
                for idx, obs in enumerate(ordered):
                    if not isinstance(obs, RateObservation):
                        raise TypeError("daily_observations_key must resolve a sequence of RateObservation")
                    seg_start = obs.reference_date
                    seg_end = ordered[idx + 1].reference_date if idx + 1 < len(ordered) else self.period_end_date
                    alpha = rate_year_fraction(seg_start, seg_end, self.day_count_convention)
                    eff_r = obs.as_decimal_rate + (self.spread if self.compound_spread else _ZERO)
                    if self.rate_floor is not None and eff_r < self.rate_floor:
                        eff_r = self.rate_floor
                    pairs.append((eff_r, alpha))
                    resolved_periods += 1

        if missing or p is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if resolved_periods > 0 else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(missing)),
            )

        interest, factor = compute_compounded_interest(
            p,
            pairs,
            simple_margin_spread=_ZERO if self.compound_spread else self.spread,
        )
        signed = apply_rounding(
            interest * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=p * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"day_count={self.day_count_convention}",
                f"compounded_periods={len(pairs)}",
                f"compound_factor={format(factor.normalize(), 'f')}",
            ),
        )
