"""Fixed-floating commodity swap payoff ``C_i = Q_i * (S_bar_i - K_i)`` preserving every period (Section 7.5)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ..base import PayoffCapability
from ..enums import EvaluationStatus
from ..types import PayoffDependency, PayoffResult
from .base import (
    BaseLinearPayoff,
    LinearDirection,
    LinearPeriodSpec,
    _extract_mode,
    apply_cap_floor,
    apply_quantity_tiers,
    apply_quotation_scale,
    build_linear_result,
    resolve_linear_input,
    validate_contract_multiplier,
)

__all__ = ("FixedFloatingSwapPayoff",)


@dataclass(frozen=True, kw_only=True)
class FixedFloatingSwapPayoff(BaseLinearPayoff):
    """Fixed-floating swap ``C_i = Q_i * (floating_sign * S_bar_i + fixed_sign * K_i)`` preserving each period."""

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
        if not ps:
            raise ValueError("FixedFloatingSwapPayoff requires at least one LinearPeriodSpec")
        seen_ids: set[str] = set()
        for p in ps:
            if not isinstance(p, LinearPeriodSpec):
                raise TypeError("All periods must be LinearPeriodSpec instances")
            if p.period_id in seen_ids:
                raise ValueError(f"Duplicate period_id {p.period_id!r}")
            seen_ids.add(p.period_id)
            if p.reference_key is None:
                raise ValueError(f"Period {p.period_id!r} requires reference_key for floating leg")
            if p.fixed_price is None and p.fixed_price_reference is None:
                raise ValueError(f"Period {p.period_id!r} requires fixed_price or fixed_price_reference")
        object.__setattr__(self, "periods", ps)
        fl_d = (
            self.floating_direction
            if isinstance(self.floating_direction, LinearDirection)
            else LinearDirection(str(self.floating_direction))
        )
        fx_d = (
            self.fixed_direction
            if isinstance(self.fixed_direction, LinearDirection)
            else LinearDirection(str(self.fixed_direction))
        )
        object.__setattr__(self, "floating_direction", fl_d)
        object.__setattr__(self, "fixed_direction", fx_d)
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for p in self.periods:
            assert p.reference_key is not None
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:{p.period_id}:floating",
                    dependency_kind="observable",
                    target_reference=p.reference_key,
                )
            )
            if p.fixed_price_reference is not None:
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{p.period_id}:fixed",
                        dependency_kind="parameter",
                        target_reference=p.fixed_price_reference,
                    )
                )
            if p.quantity_reference is not None:
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{p.period_id}:quantity",
                        dependency_kind="observable",
                        target_reference=p.quantity_reference,
                    )
                )
        if self.fx_reference is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:fx",
                    dependency_kind="fx",
                    target_reference=self.fx_reference,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        mode = _extract_mode(context)
        period_results: list[PayoffResult] = []
        all_missing: list[str] = []
        resolved_sum = Decimal("0")
        resolved_qty = Decimal("0")
        resolved_count = 0

        for p in self.periods:
            p_missing: list[str] = []
            s_val, ok_s = resolve_linear_input(context, p.reference_key, expected_unit=self.price_unit)
            if not ok_s or s_val is None:
                p_missing.append(p.reference_key or f"{p.period_id}:floating")

            k_val, ok_k = resolve_linear_input(
                context,
                p.fixed_price_reference,
                static_value=p.fixed_price,
                expected_unit=self.price_unit,
                is_parameter=True,
            )
            if not ok_k or k_val is None:
                p_missing.append(p.fixed_price_reference or f"{p.period_id}:fixed")

            q_val, ok_q = resolve_linear_input(
                context, p.quantity_reference, static_value=p.quantity, expected_unit=self.quantity_unit
            )
            if not ok_q or q_val is None:
                p_missing.append(p.quantity_reference or f"{p.period_id}:quantity")

            if p_missing:
                all_missing.extend(p_missing)
                period_results.append(
                    build_linear_result(
                        payoff_id=f"{self.payoff_id}:{p.period_id}",
                        mode=mode,
                        signed_value=None,
                        currency=self.output_currency,
                        status=EvaluationStatus.UNRESOLVED,
                        unresolved=tuple(p_missing),
                    )
                )
                continue

            assert s_val is not None and k_val is not None and q_val is not None
            self._validate_price_sign(s_val, f"period {p.period_id} floating price")
            self._validate_price_sign(k_val, f"period {p.period_id} fixed price")
            if q_val < Decimal("0"):
                raise ValueError(f"Period {p.period_id!r} quantity must be >= 0 (got {q_val})")

            eff_qty = q_val * self.contract_multiplier
            s_eff = apply_cap_floor(apply_quotation_scale(s_val, self.quotation_scale), self.cap_floor, target="price")
            k_eff = apply_quantity_tiers(apply_quotation_scale(k_val, self.quotation_scale), eff_qty, self.quantity_tiers)

            leg_unit_net = (self.floating_direction.sign * s_eff) + (self.fixed_direction.sign * k_eff)
            raw_period = eff_qty * leg_unit_net

            # Apply overall payoff direction + payoff cap/floor + FX + rounding per period
            final_period, fx_missing = self._finalize_amount(raw_period, context)
            if fx_missing:
                all_missing.extend(fx_missing)
                period_results.append(
                    build_linear_result(
                        payoff_id=f"{self.payoff_id}:{p.period_id}",
                        mode=mode,
                        signed_value=None,
                        currency=self.output_currency,
                        quantity=eff_qty,
                        status=EvaluationStatus.UNRESOLVED,
                        unresolved=fx_missing,
                    )
                )
                continue

            assert final_period is not None
            resolved_count += 1
            resolved_sum += final_period
            resolved_qty += eff_qty
            period_results.append(
                build_linear_result(
                    payoff_id=f"{self.payoff_id}:{p.period_id}",
                    mode=mode,
                    signed_value=final_period,
                    currency=self.output_currency,
                    quantity=eff_qty,
                )
            )

        if resolved_count == len(self.periods):
            status = EvaluationStatus.COMPLETE
            agg_val: Decimal | None = resolved_sum
        elif resolved_count > 0:
            status = EvaluationStatus.PARTIAL
            agg_val = None
        else:
            status = EvaluationStatus.UNRESOLVED
            agg_val = None

        return build_linear_result(
            payoff_id=self.payoff_id,
            mode=mode,
            signed_value=agg_val,
            currency=self.output_currency,
            quantity=resolved_qty if resolved_count == len(self.periods) else None,
            status=status,
            component_results=tuple(period_results),
            unresolved=tuple(dict.fromkeys(all_missing)),
        )
