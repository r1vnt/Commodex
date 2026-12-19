"""Vessel detention, deviation, and operational delay compensation payoff (Section 23.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...observables.logistics.types import WaitingReason
from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseFreightPayoff, FreightQuantityBasis, LaytimeTimeUnit, convert_time_duration

__all__ = ("FreightDelayPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class FreightDelayPayoff(BaseFreightPayoff):
    """Detention / delay compensation: ``R_delay * max(T_delay - T_franchise, 0) + Q_bunker * P_bunker``."""

    quantity_basis: FreightQuantityBasis = FreightQuantityBasis.DAYS
    quantity_unit: str = "day"
    delay_reason: WaitingReason = WaitingReason.CHARTERER_ORDERS
    delay_duration_key: str
    delay_duration_unit: LaytimeTimeUnit = LaytimeTimeUnit.HOURS
    delay_rate: Decimal | None = None
    delay_rate_key: str | None = None
    rate_time_unit: LaytimeTimeUnit = LaytimeTimeUnit.DAYS
    franchise_duration: Decimal = _ZERO  # Free grace period in delay_duration_unit
    extra_bunker_quantity_key: str | None = None
    bunker_price_key: str | None = None
    fixed_bunker_price: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        dr_enum = (
            self.delay_reason
            if isinstance(self.delay_reason, WaitingReason)
            else WaitingReason(str(self.delay_reason))
        )
        object.__setattr__(self, "delay_reason", dr_enum)
        object.__setattr__(self, "delay_duration_key", _text(self.delay_duration_key, "delay_duration_key"))
        ddu = (
            self.delay_duration_unit
            if isinstance(self.delay_duration_unit, LaytimeTimeUnit)
            else LaytimeTimeUnit(str(self.delay_duration_unit))
        )
        rtu = (
            self.rate_time_unit
            if isinstance(self.rate_time_unit, LaytimeTimeUnit)
            else LaytimeTimeUnit(str(self.rate_time_unit))
        )
        object.__setattr__(self, "delay_duration_unit", ddu)
        object.__setattr__(self, "rate_time_unit", rtu)
        if self.delay_rate is not None:
            r = _exact_decimal(self.delay_rate, "delay_rate")
            if r < _ZERO:
                raise ValueError("delay_rate must be >= 0")
            object.__setattr__(self, "delay_rate", r)
        if self.delay_rate_key is not None:
            object.__setattr__(self, "delay_rate_key", _text(self.delay_rate_key, "delay_rate_key"))
        if self.delay_rate is None and self.delay_rate_key is None:
            raise ValueError("FreightDelayPayoff requires delay_rate or delay_rate_key")
        fd = _exact_decimal(self.franchise_duration, "franchise_duration")
        if fd < _ZERO:
            raise ValueError("franchise_duration must be >= 0")
        object.__setattr__(self, "franchise_duration", fd)
        if self.extra_bunker_quantity_key is not None:
            object.__setattr__(
                self, "extra_bunker_quantity_key", _text(self.extra_bunker_quantity_key, "extra_bunker_quantity_key")
            )
            if self.bunker_price_key is None and self.fixed_bunker_price is None:
                raise ValueError("extra_bunker_quantity_key requires bunker_price_key or fixed_bunker_price")
        if self.bunker_price_key is not None:
            object.__setattr__(self, "bunker_price_key", _text(self.bunker_price_key, "bunker_price_key"))
        if self.fixed_bunker_price is not None:
            fbp = _exact_decimal(self.fixed_bunker_price, "fixed_bunker_price")
            if fbp < _ZERO:
                raise ValueError("fixed_bunker_price must be >= 0")
            object.__setattr__(self, "fixed_bunker_price", fbp)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:delay_duration",
                dependency_kind="logistics_observable",
                target_reference=self.delay_duration_key,
            )
        ]
        if self.extra_bunker_quantity_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:extra_bunker",
                    dependency_kind="logistics_observable",
                    target_reference=self.extra_bunker_quantity_key,
                )
            )
        if self.bunker_price_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:bunker_price",
                    dependency_kind="observable",
                    target_reference=self.bunker_price_key,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        dur, ok_d = resolve_linear_input(context, self.delay_duration_key)
        rate, ok_r = resolve_linear_input(
            context,
            self.delay_rate_key,
            static_value=None if self.delay_rate_key is not None else self.delay_rate,
            is_parameter=True,
        )
        missing = [
            *([] if (ok_d and dur is not None) else [self.delay_duration_key]),
            *([] if (ok_r and rate is not None) else [self.delay_rate_key or "delay_rate"]),
        ]

        bunker_cost = _ZERO
        if self.extra_bunker_quantity_key is not None:
            qb, ok_qb = resolve_linear_input(context, self.extra_bunker_quantity_key)
            pb, ok_pb = resolve_linear_input(
                context,
                self.bunker_price_key,
                static_value=None if self.bunker_price_key is not None else self.fixed_bunker_price,
                is_parameter=True,
            )
            if not ok_qb or qb is None:
                missing.append(self.extra_bunker_quantity_key)
            if not ok_pb or pb is None:
                missing.append(self.bunker_price_key or "bunker_price")
            if qb is not None and pb is not None:
                bunker_cost = qb * pb

        if missing or dur is None or rate is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(missing)),
            )
        if dur < _ZERO:
            raise ValueError("delay_duration cannot be negative")

        billable_raw = max(dur - self.franchise_duration, _ZERO)
        billable = convert_time_duration(billable_raw, self.delay_duration_unit, self.rate_time_unit)
        total = billable * rate + bunker_cost
        signed = apply_rounding(
            total * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=billable * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"delay_reason={self.delay_reason.value}",
                f"billable_delay={format(billable.normalize(), 'f')}",
                f"bunker_cost={format(bunker_cost.normalize(), 'f')}",
            ),
        )
