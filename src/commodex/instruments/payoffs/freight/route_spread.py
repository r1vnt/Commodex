"""Freight route spread payoff — difference between two compatible freight routes (Section 23.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType, PayoffRight
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from ..vanilla.intrinsic import call_intrinsic_per_unit, put_intrinsic_per_unit
from .base import BaseFreightPayoff, FreightQuantityBasis

__all__ = ("FreightRouteSpreadPayoff",)


@dataclass(frozen=True, kw_only=True)
class FreightRouteSpreadPayoff(BaseFreightPayoff):
    """Linear or optional spread between two compatible freight routes: ``Q * (a1*R1 - a2*R2 - K)``."""

    long_route_rate_key: str
    short_route_rate_key: str
    long_route_basis: FreightQuantityBasis | None = None
    short_route_basis: FreightQuantityBasis | None = None
    long_ratio: Decimal = Decimal("1")
    short_ratio: Decimal = Decimal("1")
    strike_spread: Decimal = Decimal("0")
    contract_quantity: Decimal | None = Decimal("1")
    contract_quantity_key: str | None = None
    option_type: PayoffRight | None = None  # None = linear spread; CALL/PUT = route spread option

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "long_route_rate_key", _text(self.long_route_rate_key, "long_route_rate_key"))
        object.__setattr__(self, "short_route_rate_key", _text(self.short_route_rate_key, "short_route_rate_key"))
        lb = (
            self.quantity_basis
            if self.long_route_basis is None
            else (
                self.long_route_basis
                if isinstance(self.long_route_basis, FreightQuantityBasis)
                else FreightQuantityBasis(str(self.long_route_basis))
            )
        )
        sb = (
            self.quantity_basis
            if self.short_route_basis is None
            else (
                self.short_route_basis
                if isinstance(self.short_route_basis, FreightQuantityBasis)
                else FreightQuantityBasis(str(self.short_route_basis))
            )
        )
        if lb is not sb:
            raise ValueError(
                f"Incompatible freight route bases for spread: long_route_basis={lb.value!r} != short_route_basis={sb.value!r}"
            )
        object.__setattr__(self, "long_route_basis", lb)
        object.__setattr__(self, "short_route_basis", sb)
        object.__setattr__(self, "long_ratio", _exact_decimal(self.long_ratio, "long_ratio"))
        object.__setattr__(self, "short_ratio", _exact_decimal(self.short_ratio, "short_ratio"))
        object.__setattr__(self, "strike_spread", _exact_decimal(self.strike_spread, "strike_spread"))
        if self.contract_quantity is not None:
            cq = _exact_decimal(self.contract_quantity, "contract_quantity")
            if cq < Decimal("0"):
                raise ValueError("contract_quantity must be >= 0")
            object.__setattr__(self, "contract_quantity", cq)
        if self.contract_quantity_key is not None:
            object.__setattr__(self, "contract_quantity_key", _text(self.contract_quantity_key, "contract_quantity_key"))
        if self.contract_quantity is None and self.contract_quantity_key is None:
            raise ValueError("FreightRouteSpreadPayoff requires contract_quantity or contract_quantity_key")
        if self.option_type is not None:
            ot = self.option_type if isinstance(self.option_type, PayoffRight) else PayoffRight(str(self.option_type))
            object.__setattr__(self, "option_type", ot)

    def get_underlying_references(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((self.long_route_rate_key, self.short_route_rate_key)))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:long_route",
                dependency_kind="observable",
                target_reference=self.long_route_rate_key,
            ),
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:short_route",
                dependency_kind="observable",
                target_reference=self.short_route_rate_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        r1, ok1 = resolve_linear_input(context, self.long_route_rate_key)
        r2, ok2 = resolve_linear_input(context, self.short_route_rate_key)
        qty, ok_q = resolve_linear_input(
            context,
            self.contract_quantity_key,
            static_value=None if self.contract_quantity_key is not None else self.contract_quantity,
            is_parameter=True,
        )
        missing = [
            *([] if (ok1 and r1 is not None) else [self.long_route_rate_key]),
            *([] if (ok2 and r2 is not None) else [self.short_route_rate_key]),
            *([] if (ok_q and qty is not None) else [self.contract_quantity_key or "contract_quantity"]),
        ]
        if missing or r1 is None or r2 is None or qty is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if (r1 is not None or r2 is not None) else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        spread = self.long_ratio * r1 - self.short_ratio * r2
        if self.option_type is None:
            per_unit = spread - self.strike_spread
        elif self.option_type is PayoffRight.CALL:
            per_unit = call_intrinsic_per_unit(spread, self.strike_spread)
        else:
            per_unit = put_intrinsic_per_unit(spread, self.strike_spread)

        signed = apply_rounding(
            qty * per_unit * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=qty * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(f"route_spread={format(spread.normalize(), 'f')}",),
        )
