"""Time charter hire payoff ``R_hire * T_eligible * (1 - commission)`` with off-hire deductions (Section 23.1)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from ....core.calendar.durations import elapsed_hours
from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import HOURS_PER_DAY, BaseFreightPayoff, FreightQuantityBasis

__all__ = (
    "OffHirePeriod",
    "compute_eligible_hire_days",
    "TimeCharterPayoff",
)


def _req_utc(dt: datetime | UTCTimestamp, name: str) -> datetime:
    if isinstance(dt, UTCTimestamp):
        return dt.value
    if isinstance(dt, datetime):
        return UTCTimestamp(dt).value
    raise TypeError(f"{name} must be a timezone-aware datetime or UTCTimestamp")


@dataclass(frozen=True, slots=True, kw_only=True)
class OffHirePeriod:
    """Explicit contractual off-hire interval reducing eligible time-charter hire duration."""

    start_at: datetime
    end_at: datetime
    reason: str
    deduction_fraction: Decimal = Decimal("1")

    def __post_init__(self) -> None:
        s = _req_utc(self.start_at, "start_at")
        e = _req_utc(self.end_at, "end_at")
        if e < s:
            raise ValueError("OffHirePeriod end_at cannot precede start_at")
        frac = _exact_decimal(self.deduction_fraction, "deduction_fraction")
        if frac < Decimal("0") or frac > Decimal("1"):
            raise ValueError("deduction_fraction must lie in [0, 1]")
        object.__setattr__(self, "start_at", s)
        object.__setattr__(self, "end_at", e)
        object.__setattr__(self, "reason", _text(self.reason, "reason"))
        object.__setattr__(self, "deduction_fraction", frac)

    @property
    def off_hire_days(self) -> Decimal:
        hrs = elapsed_hours(self.start_at, self.end_at, as_decimal=True)
        assert isinstance(hrs, Decimal)
        return (hrs / HOURS_PER_DAY) * self.deduction_fraction


def compute_eligible_hire_days(
    delivery_at: datetime,
    redelivery_at: datetime,
    *,
    off_hire_periods: tuple[OffHirePeriod, ...] = (),
) -> tuple[Decimal, Decimal]:
    """Return ``(eligible_hire_days, off_hire_days)`` using Core exact UTC duration counting."""
    s = _req_utc(delivery_at, "delivery_at")
    e = _req_utc(redelivery_at, "redelivery_at")
    if e < s:
        raise ValueError("redelivery_at cannot precede delivery_at")
    gross_hrs = elapsed_hours(s, e, as_decimal=True)
    assert isinstance(gross_hrs, Decimal)
    gross_days = gross_hrs / HOURS_PER_DAY
    off_days = sum((p.off_hire_days for p in off_hire_periods), Decimal("0"))
    if off_days > gross_days:
        raise ValueError(f"Total off-hire days ({off_days}) exceed gross charter duration ({gross_days})")
    return gross_days - off_days, off_days


@dataclass(frozen=True, kw_only=True)
class TimeCharterPayoff(BaseFreightPayoff):
    """Time charter settlement: ``R_hire * T_eligible * (1 - address_commission) + ballast_bonus``."""

    quantity_basis: FreightQuantityBasis = FreightQuantityBasis.DAYS
    quantity_unit: str = "day"
    daily_hire_rate: Decimal | None = None
    daily_hire_rate_key: str | None = None
    # Supply either explicit eligible days OR delivery/redelivery UTC instants
    eligible_days: Decimal | None = None
    eligible_days_key: str | None = None
    delivery_at: datetime | None = None
    redelivery_at: datetime | None = None
    off_hire_periods: tuple[OffHirePeriod, ...] = ()
    off_hire_days: Decimal = Decimal("0")
    off_hire_days_key: str | None = None
    address_commission_rate: Decimal = Decimal("0")
    ballast_bonus: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.daily_hire_rate is not None:
            r = _exact_decimal(self.daily_hire_rate, "daily_hire_rate")
            if r < Decimal("0"):
                raise ValueError("daily_hire_rate must be >= 0")
            object.__setattr__(self, "daily_hire_rate", r)
        if self.daily_hire_rate_key is not None:
            object.__setattr__(self, "daily_hire_rate_key", _text(self.daily_hire_rate_key, "daily_hire_rate_key"))
        if self.daily_hire_rate is None and self.daily_hire_rate_key is None:
            raise ValueError("TimeCharterPayoff requires daily_hire_rate or daily_hire_rate_key")

        if self.eligible_days is not None:
            ed = _exact_decimal(self.eligible_days, "eligible_days")
            if ed < Decimal("0"):
                raise ValueError("eligible_days must be >= 0")
            object.__setattr__(self, "eligible_days", ed)
        if self.eligible_days_key is not None:
            object.__setattr__(self, "eligible_days_key", _text(self.eligible_days_key, "eligible_days_key"))
        if self.delivery_at is not None or self.redelivery_at is not None:
            if self.delivery_at is None or self.redelivery_at is None:
                raise ValueError("Provide both delivery_at and redelivery_at when computing charter duration from timestamps")
            d = _req_utc(self.delivery_at, "delivery_at")
            r_dt = _req_utc(self.redelivery_at, "redelivery_at")
            if r_dt < d:
                raise ValueError("redelivery_at cannot precede delivery_at")
            object.__setattr__(self, "delivery_at", d)
            object.__setattr__(self, "redelivery_at", r_dt)
        if self.eligible_days is None and self.eligible_days_key is None and self.delivery_at is None:
            raise ValueError("TimeCharterPayoff requires eligible_days, eligible_days_key, or delivery_at/redelivery_at")

        ohp = tuple(self.off_hire_periods)
        for p in ohp:
            if not isinstance(p, OffHirePeriod):
                raise TypeError("off_hire_periods must contain OffHirePeriod instances")
        object.__setattr__(self, "off_hire_periods", ohp)
        ohd = _exact_decimal(self.off_hire_days, "off_hire_days")
        if ohd < Decimal("0"):
            raise ValueError("off_hire_days must be >= 0")
        object.__setattr__(self, "off_hire_days", ohd)
        if self.off_hire_days_key is not None:
            object.__setattr__(self, "off_hire_days_key", _text(self.off_hire_days_key, "off_hire_days_key"))
        ac = _exact_decimal(self.address_commission_rate, "address_commission_rate")
        if ac < Decimal("0") or ac >= Decimal("1"):
            raise ValueError("address_commission_rate must lie in [0, 1)")
        object.__setattr__(self, "address_commission_rate", ac)
        object.__setattr__(self, "ballast_bonus", _exact_decimal(self.ballast_bonus, "ballast_bonus"))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for name, key in (
            ("daily_hire_rate", self.daily_hire_rate_key),
            ("eligible_days", self.eligible_days_key),
            ("off_hire_days", self.off_hire_days_key),
        ):
            if key is not None:
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{name}",
                        dependency_kind="observable",
                        target_reference=key,
                    )
                )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        rate, ok_r = resolve_linear_input(
            context,
            self.daily_hire_rate_key,
            static_value=None if self.daily_hire_rate_key is not None else self.daily_hire_rate,
            is_parameter=True,
        )
        missing: list[str] = [] if (ok_r and rate is not None) else [self.daily_hire_rate_key or "daily_hire_rate"]

        days: Decimal | None = None
        off_days_used = Decimal("0")
        if self.delivery_at is not None and self.redelivery_at is not None:
            days, off_days_used = compute_eligible_hire_days(
                self.delivery_at, self.redelivery_at, off_hire_periods=self.off_hire_periods
            )
            extra_oh, ok_oh = resolve_linear_input(
                context,
                self.off_hire_days_key,
                static_value=None if self.off_hire_days_key is not None else self.off_hire_days,
                is_parameter=True,
            )
            if not ok_oh or extra_oh is None:
                missing.append(self.off_hire_days_key or "off_hire_days")
            else:
                if extra_oh > days:
                    raise ValueError(f"off_hire_days ({extra_oh}) exceed available hire days ({days})")
                days -= extra_oh
                off_days_used += extra_oh
        else:
            raw_days, ok_d = resolve_linear_input(
                context,
                self.eligible_days_key,
                static_value=None if self.eligible_days_key is not None else self.eligible_days,
                is_parameter=True,
            )
            extra_oh, ok_oh = resolve_linear_input(
                context,
                self.off_hire_days_key,
                static_value=None if self.off_hire_days_key is not None else self.off_hire_days,
                is_parameter=True,
            )
            if not ok_d or raw_days is None:
                missing.append(self.eligible_days_key or "eligible_days")
            if not ok_oh or extra_oh is None:
                missing.append(self.off_hire_days_key or "off_hire_days")
            if raw_days is not None and extra_oh is not None:
                if extra_oh > raw_days:
                    raise ValueError(f"off_hire_days ({extra_oh}) exceed gross charter days ({raw_days})")
                days = raw_days - extra_oh
                off_days_used = extra_oh

        if missing or rate is None or days is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(missing)),
            )

        gross_hire = rate * days
        net_hire = gross_hire * (Decimal("1") - self.address_commission_rate) + self.ballast_bonus
        signed = apply_rounding(
            net_hire * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=days * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"eligible_hire_days={format(days.normalize(), 'f')}",
                f"off_hire_days={format(off_days_used.normalize(), 'f')}",
            ),
        )
