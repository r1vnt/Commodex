"""Freight option payoff — call/put on eligible freight-rate reference or route average (Section 23.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..averaging.arithmetic import compute_arithmetic_average
from ..enums import EvaluationStatus, PayoffOutcomeType, PayoffRight
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from ..vanilla.intrinsic import call_intrinsic_per_unit, put_intrinsic_per_unit
from .base import BaseFreightPayoff

__all__ = ("FreightOptionPayoff",)


@dataclass(frozen=True, kw_only=True)
class FreightOptionPayoff(BaseFreightPayoff):
    """Freight option: ``Q * max(R_bar - K, 0)`` (call) or ``Q * max(K - R_bar, 0)`` (put)."""

    option_type: PayoffRight
    strike_rate: Decimal
    reference_rate_key: str | None = None
    route_rate_keys: tuple[str, ...] = ()
    contract_quantity: Decimal | None = Decimal("1")
    contract_quantity_key: str | None = None
    payoff_cap_per_unit: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        ot = self.option_type if isinstance(self.option_type, PayoffRight) else PayoffRight(str(self.option_type))
        object.__setattr__(self, "option_type", ot)
        object.__setattr__(self, "strike_rate", _exact_decimal(self.strike_rate, "strike_rate"))
        if self.reference_rate_key is not None:
            object.__setattr__(self, "reference_rate_key", _text(self.reference_rate_key, "reference_rate_key"))
        rks = tuple(_text(k, "route_rate_key") for k in self.route_rate_keys)
        object.__setattr__(self, "route_rate_keys", rks)
        if self.reference_rate_key is None and not rks:
            raise ValueError("FreightOptionPayoff requires reference_rate_key or route_rate_keys")
        if self.contract_quantity is not None:
            cq = _exact_decimal(self.contract_quantity, "contract_quantity")
            if cq < Decimal("0"):
                raise ValueError("contract_quantity must be >= 0")
            object.__setattr__(self, "contract_quantity", cq)
        if self.contract_quantity_key is not None:
            object.__setattr__(self, "contract_quantity_key", _text(self.contract_quantity_key, "contract_quantity_key"))
        if self.contract_quantity is None and self.contract_quantity_key is None:
            raise ValueError("FreightOptionPayoff requires contract_quantity or contract_quantity_key")
        if self.payoff_cap_per_unit is not None:
            cap = _exact_decimal(self.payoff_cap_per_unit, "payoff_cap_per_unit")
            if cap < Decimal("0"):
                raise ValueError("payoff_cap_per_unit must be >= 0")
            object.__setattr__(self, "payoff_cap_per_unit", cap)

    def get_underlying_references(self) -> tuple[str, ...]:
        if self.route_rate_keys:
            return tuple(dict.fromkeys(self.route_rate_keys))
        assert self.reference_rate_key is not None
        return (self.reference_rate_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return tuple(
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:rate:{ref}",
                dependency_kind="observable",
                target_reference=ref,
            )
            for ref in self.get_underlying_references()
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        r_bar: Decimal | None = None
        missing: list[str] = []
        resolved_count = 0

        if self.route_rate_keys:
            vals: list[Decimal] = []
            for k in self.route_rate_keys:
                v, ok = resolve_linear_input(context, k)
                if ok and v is not None:
                    vals.append(v)
                    resolved_count += 1
                else:
                    missing.append(k)
            if not missing:
                r_bar = compute_arithmetic_average(vals).value
        else:
            v, ok = resolve_linear_input(context, self.reference_rate_key)
            if ok and v is not None:
                r_bar = v
                resolved_count += 1
            else:
                missing.append(self.reference_rate_key or "reference_rate")

        qty, ok_q = resolve_linear_input(
            context,
            self.contract_quantity_key,
            static_value=None if self.contract_quantity_key is not None else self.contract_quantity,
            is_parameter=True,
        )
        if not ok_q or qty is None:
            missing.append(self.contract_quantity_key or "contract_quantity")

        if missing or r_bar is None or qty is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if resolved_count > 0 else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(missing)),
            )

        per_unit = (
            call_intrinsic_per_unit(r_bar, self.strike_rate)
            if self.option_type is PayoffRight.CALL
            else put_intrinsic_per_unit(r_bar, self.strike_rate)
        )
        if self.payoff_cap_per_unit is not None and per_unit > self.payoff_cap_per_unit:
            per_unit = self.payoff_cap_per_unit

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
            diagnostics=(
                f"option_type={self.option_type.value}",
                f"settlement_rate={format(r_bar.normalize(), 'f')}",
                f"intrinsic_per_unit={format(per_unit.normalize(), 'f')}",
            ),
        )
