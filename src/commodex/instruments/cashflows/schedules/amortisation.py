"""Principal amortisation schedules (straight-line, bullet, balloon, annuity, custom) with exact conservation."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from enum import StrEnum

from ..money import _exact_decimal, resolve_currency_unit
from .accrual_periods import AccrualPeriodEntry

__all__ = (
    "AmortisationMethod",
    "AmortisationPeriod",
    "generate_amortisation_schedule",
)


class AmortisationMethod(StrEnum):
    """Principal repayment profile across financing periods."""

    STRAIGHT_LINE = "straight_line"
    BULLET = "bullet"
    BALLOON = "balloon"
    ANNUITY = "annuity"
    CUSTOM = "custom"


@dataclass(frozen=True, slots=True, kw_only=True)
class AmortisationPeriod:
    """Single principal and interest amortisation period."""

    period_index: int
    accrual_start: date
    accrual_end: date
    payment_date: date
    currency: str
    year_fraction: Decimal
    opening_principal: Decimal
    principal_repayment: Decimal
    interest_amount: Decimal
    total_payment: Decimal
    closing_principal: Decimal
    is_balloon: bool = False


def generate_amortisation_schedule(
    principal: Decimal | int | str,
    currency: str,
    periods: Sequence[AccrualPeriodEntry],
    *,
    method: AmortisationMethod = AmortisationMethod.STRAIGHT_LINE,
    annual_rate: Decimal | int | str = Decimal("0"),
    balloon_amount: Decimal | int | str | None = None,
    custom_repayments: Sequence[Decimal | int | str] | None = None,
    decimal_places: int = 2,
) -> tuple[AmortisationPeriod, ...]:
    """Generate an exact principal/interest amortisation schedule over ``periods``.

    Guarantees ``sum(p.principal_repayment) == principal`` and ``closing_principal[-1] == 0``.
    """
    init_principal = _exact_decimal(principal, "principal")
    if init_principal <= Decimal("0"):
        raise ValueError(f"principal must be > 0 (got {init_principal})")
    resolved_ccy = resolve_currency_unit(currency).unit
    if not periods:
        raise ValueError("periods must be non-empty")
    for p in periods:
        if not isinstance(p, AccrualPeriodEntry):
            raise TypeError("periods must contain AccrualPeriodEntry instances")

    meth = method if isinstance(method, AmortisationMethod) else AmortisationMethod(str(method))
    rate = _exact_decimal(annual_rate, "annual_rate")
    if isinstance(decimal_places, bool) or not isinstance(decimal_places, int) or decimal_places < 0:
        raise ValueError(f"decimal_places must be an int >= 0 (got {decimal_places!r})")
    quantum = Decimal(10) ** (-decimal_places)

    n = len(periods)
    repayments: list[Decimal] = []

    if meth is AmortisationMethod.BULLET:
        repayments = [Decimal("0")] * (n - 1) + [init_principal]
    elif meth is AmortisationMethod.STRAIGHT_LINE:
        base_repay = (init_principal / Decimal(n)).quantize(quantum, rounding=ROUND_HALF_UP)
        repayments = [base_repay] * (n - 1)
        repayments.append(init_principal - sum(repayments, Decimal("0")))
    elif meth is AmortisationMethod.BALLOON:
        if balloon_amount is None:
            raise ValueError("AmortisationMethod.BALLOON requires an explicit balloon_amount")
        balloon = _exact_decimal(balloon_amount, "balloon_amount")
        if balloon <= Decimal("0") or balloon > init_principal:
            raise ValueError(f"balloon_amount must lie in (0, principal] (got {balloon})")
        amortised_part = init_principal - balloon
        if n == 1:
            repayments = [init_principal]
        else:
            step = (amortised_part / Decimal(n)).quantize(quantum, rounding=ROUND_HALF_UP)
            repayments = [step] * (n - 1)
            repayments.append(init_principal - sum(repayments, Decimal("0")))
    elif meth is AmortisationMethod.CUSTOM:
        if custom_repayments is None or len(custom_repayments) != n:
            raise ValueError(f"AmortisationMethod.CUSTOM requires exactly {n} custom_repayments")
        repayments = [_exact_decimal(x, "custom_repayment") for x in custom_repayments]
        if any(r < Decimal("0") for r in repayments):
            raise ValueError("custom_repayments cannot contain negative values")
        if sum(repayments, Decimal("0")) != init_principal:
            raise ValueError(
                f"Sum of custom_repayments ({sum(repayments, Decimal('0'))}) must equal principal ({init_principal})"
            )
    elif meth is AmortisationMethod.ANNUITY:
        if rate == Decimal("0"):
            base_repay = (init_principal / Decimal(n)).quantize(quantum, rounding=ROUND_HALF_UP)
            repayments = [base_repay] * (n - 1)
            repayments.append(init_principal - sum(repayments, Decimal("0")))
        else:
            # Solve exact level payment P_level such that PV of level payments equals init_principal
            discount = Decimal("1")
            pv_factor = Decimal("0")
            for p in periods:
                discount = discount / (Decimal("1") + rate * p.year_fraction)
                pv_factor += discount
            level_payment = (init_principal / pv_factor).quantize(quantum, rounding=ROUND_HALF_UP)
            remaining = init_principal
            for idx, p in enumerate(periods):
                interest = (remaining * rate * p.year_fraction).quantize(quantum, rounding=ROUND_HALF_UP)
                if idx == n - 1:
                    repay = remaining
                else:
                    repay = level_payment - interest
                    if repay < Decimal("0"):
                        repay = Decimal("0")
                    if repay > remaining:
                        repay = remaining
                repayments.append(repay)
                remaining -= repay

    schedule: list[AmortisationPeriod] = []
    remaining = init_principal
    for idx, (p, repay) in enumerate(zip(periods, repayments)):
        interest = (remaining * rate * p.year_fraction).quantize(quantum, rounding=ROUND_HALF_UP)
        closing = remaining - repay
        if closing < Decimal("0"):
            raise ValueError(f"Principal repayment ({repay}) exceeds opening principal ({remaining}) at period {idx}")
        schedule.append(
            AmortisationPeriod(
                period_index=idx,
                accrual_start=p.accrual_start,
                accrual_end=p.accrual_end,
                payment_date=p.payment_date,
                currency=resolved_ccy,
                year_fraction=p.year_fraction,
                opening_principal=remaining,
                principal_repayment=repay,
                interest_amount=interest,
                total_payment=repay + interest,
                closing_principal=closing,
                is_balloon=(meth is AmortisationMethod.BALLOON and idx == n - 1),
            )
        )
        remaining = closing
    return tuple(schedule)
