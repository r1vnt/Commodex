"""Amortising multi-period linear swap payoff with monotonically declining quantities (Section 7.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ..base import PayoffCapability
from ..types import PayoffDependency, PayoffResult
from .base import BaseLinearPayoff, LinearDirection, LinearPeriodSpec
from .fixed_floating import FixedFloatingSwapPayoff

__all__ = ("AmortisingLinearPayoff",)


@dataclass(frozen=True, kw_only=True)
class AmortisingLinearPayoff(BaseLinearPayoff):
    """Multi-period linear swap whose fixed period quantities monotonically decline (``Q_1 >= ... >= Q_n`` and ``Q_1 > Q_n``)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.LINEAR, PayoffCapability.PERIODIC, PayoffCapability.COMPOSITE}
    )

    periods: tuple[LinearPeriodSpec, ...]
    floating_direction: LinearDirection = LinearDirection.RECEIVE
    fixed_direction: LinearDirection = LinearDirection.PAY
    contract_multiplier: Decimal = Decimal("1")
    price_unit: str | None = None
    quantity_unit: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        ps = tuple(self.periods)
        if len(ps) < 2:
            raise ValueError("AmortisingLinearPayoff requires at least 2 periods")
        quantities: list[Decimal] = []
        for p in ps:
            if p.quantity is None:
                raise ValueError(f"Amortising period {p.period_id!r} must declare an explicit numeric quantity")
            quantities.append(p.quantity)
        for idx in range(1, len(quantities)):
            if quantities[idx] > quantities[idx - 1]:
                raise ValueError(
                    f"Amortising quantity schedule must be non-increasing "
                    f"(period {idx} qty {quantities[idx]} > prior {quantities[idx - 1]})"
                )
        if quantities[0] <= quantities[-1]:
            raise ValueError("Amortising quantity schedule must decline strictly from first period to last period")
        object.__setattr__(self, "periods", ps)

    def _as_swap(self) -> FixedFloatingSwapPayoff:
        return FixedFloatingSwapPayoff(
            payoff_id=self.payoff_id,
            currency=self.currency,
            direction=self.direction,
            quotation_scale=self.quotation_scale,
            cap_floor=self.cap_floor,
            rounding=self.rounding,
            allow_negative_prices=self.allow_negative_prices,
            settlement_currency=self.settlement_currency,
            fx_reference=self.fx_reference,
            fixed_fx_rate=self.fixed_fx_rate,
            quantity_tiers=self.quantity_tiers,
            periods=self.periods,
            floating_direction=self.floating_direction,
            fixed_direction=self.fixed_direction,
            contract_multiplier=self.contract_multiplier,
            price_unit=self.price_unit,
            quantity_unit=self.quantity_unit,
        )

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return self._as_swap().get_dependencies()

    def evaluate(self, context: Any) -> PayoffResult:
        return self._as_swap().evaluate(context)
