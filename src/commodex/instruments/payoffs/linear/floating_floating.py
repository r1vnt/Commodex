"""Floating-floating commodity swap payoff ``C_i = Q_i * (A_i - B_i - K_i)`` with independent leg normalisation (Section 7.6)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..enums import EvaluationStatus
from ..primitives.dimensional import validate_unit_string
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import (
    BaseLinearPayoff,
    LinearDirection,
    LinearPeriodSpec,
    QuotationScale,
    _extract_mode,
    _normalize_ccy,
    apply_cap_floor,
    apply_quotation_scale,
    build_linear_result,
    resolve_linear_input,
    validate_contract_multiplier,
)

__all__ = (
    "FloatingLegBasis",
    "FloatingFloatingSwapPayoff",
)


@dataclass(frozen=True, slots=True)
class FloatingLegBasis:
    """Independent currency, unit, FX reference, quotation scale, and direction for one floating leg."""

    currency: str
    direction: LinearDirection = LinearDirection.RECEIVE
    price_unit: str | None = None
    quotation_scale: QuotationScale | None = None
    fx_reference: str | None = None
    fixed_fx_rate: Decimal | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "FloatingLegBasis.currency"))
        d = self.direction if isinstance(self.direction, LinearDirection) else LinearDirection(str(self.direction))
        object.__setattr__(self, "direction", d)
        if self.price_unit is not None:
            u = _text(self.price_unit, "price_unit")
            validate_unit_string(u)
            object.__setattr__(self, "price_unit", u)
        if self.fx_reference is not None:
            object.__setattr__(self, "fx_reference", _text(self.fx_reference, "fx_reference"))
        if self.fixed_fx_rate is not None:
            fx = _exact_decimal(self.fixed_fx_rate, "fixed_fx_rate")
            if fx <= Decimal("0"):
                raise ValueError("FloatingLegBasis.fixed_fx_rate must be > 0")
            object.__setattr__(self, "fixed_fx_rate", fx)


@dataclass(frozen=True, kw_only=True)
class FloatingFloatingSwapPayoff(BaseLinearPayoff):
    """Floating-floating swap ``C_i = Q_i * (A_i - B_i - K_i)`` with independent leg currencies & bases (Section 7.6)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.LINEAR,
            PayoffCapability.PERIODIC,
            PayoffCapability.COMPOSITE,
            PayoffCapability.MULTI_ASSET,
        }
    )

    periods: tuple[LinearPeriodSpec, ...]
    leg_a_basis: FloatingLegBasis
    leg_b_basis: FloatingLegBasis
    contract_multiplier: Decimal = Decimal("1")
    quantity_unit: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        ps = tuple(self.periods)
        if not ps:
            raise ValueError("FloatingFloatingSwapPayoff requires at least one LinearPeriodSpec")
        seen: set[str] = set()
        for p in ps:
            if not isinstance(p, LinearPeriodSpec):
                raise TypeError("All periods must be LinearPeriodSpec instances")
            if p.period_id in seen:
                raise ValueError(f"Duplicate period_id {p.period_id!r}")
            seen.add(p.period_id)
            if p.reference_key is None or p.secondary_reference_key is None:
                raise ValueError(
                    f"Period {p.period_id!r} requires both reference_key (A_i) and secondary_reference_key (B_i)"
                )
        object.__setattr__(self, "periods", ps)
        if not isinstance(self.leg_a_basis, FloatingLegBasis) or not isinstance(self.leg_b_basis, FloatingLegBasis):
            raise TypeError("leg_a_basis and leg_b_basis must be FloatingLegBasis instances")
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))

    def _resolve_leg_fx(self, basis: FloatingLegBasis, context: Any) -> tuple[Decimal | None, bool, str | None]:
        if basis.currency == self.currency:
            return Decimal("1"), True, None
        if basis.fixed_fx_rate is not None:
            return basis.fixed_fx_rate, True, None
        if basis.fx_reference is None:
            raise ValueError(
                f"Floating leg currency {basis.currency!r} differs from swap currency {self.currency!r} "
                "without fx_reference or fixed_fx_rate"
            )
        val, ok = resolve_linear_input(context, basis.fx_reference)
        if ok and val is not None and val <= Decimal("0"):
            raise ValueError(f"Leg FX rate {basis.fx_reference!r} must be strictly positive (got {val})")
        return val, ok, basis.fx_reference

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for p in self.periods:
            assert p.reference_key is not None and p.secondary_reference_key is not None
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:{p.period_id}:leg_a",
                    dependency_kind="observable",
                    target_reference=p.reference_key,
                )
            )
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:{p.period_id}:leg_b",
                    dependency_kind="observable",
                    target_reference=p.secondary_reference_key,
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
        for label, basis in (("leg_a_fx", self.leg_a_basis), ("leg_b_fx", self.leg_b_basis)):
            if basis.fx_reference is not None:
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{label}",
                        dependency_kind="fx",
                        target_reference=basis.fx_reference,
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

        fx_a, ok_fxa, ref_fxa = self._resolve_leg_fx(self.leg_a_basis, context)
        fx_b, ok_fxb, ref_fxb = self._resolve_leg_fx(self.leg_b_basis, context)

        for p in self.periods:
            p_missing: list[str] = []
            a_val, ok_a = resolve_linear_input(context, p.reference_key, expected_unit=self.leg_a_basis.price_unit)
            if not ok_a or a_val is None:
                p_missing.append(p.reference_key or f"{p.period_id}:leg_a")
            b_val, ok_b = resolve_linear_input(
                context, p.secondary_reference_key, expected_unit=self.leg_b_basis.price_unit
            )
            if not ok_b or b_val is None:
                p_missing.append(p.secondary_reference_key or f"{p.period_id}:leg_b")
            q_val, ok_q = resolve_linear_input(
                context, p.quantity_reference, static_value=p.quantity, expected_unit=self.quantity_unit
            )
            if not ok_q or q_val is None:
                p_missing.append(p.quantity_reference or f"{p.period_id}:quantity")
            if not ok_fxa or fx_a is None:
                p_missing.append(ref_fxa or "leg_a_fx")
            if not ok_fxb or fx_b is None:
                p_missing.append(ref_fxb or "leg_b_fx")

            k_val = Decimal("0")
            if p.fixed_price is not None or p.fixed_price_reference is not None:
                k_res, ok_k = resolve_linear_input(
                    context, p.fixed_price_reference, static_value=p.fixed_price, is_parameter=True
                )
                if not ok_k or k_res is None:
                    p_missing.append(p.fixed_price_reference or f"{p.period_id}:spread")
                else:
                    k_val = k_res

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

            assert a_val is not None and b_val is not None and q_val is not None and fx_a is not None and fx_b is not None
            self._validate_price_sign(a_val, f"period {p.period_id} leg A")
            self._validate_price_sign(b_val, f"period {p.period_id} leg B")

            a_norm = apply_quotation_scale(a_val, self.leg_a_basis.quotation_scale) * fx_a
            b_norm = apply_quotation_scale(b_val, self.leg_b_basis.quotation_scale) * fx_b
            spread_unit = (self.leg_a_basis.direction.sign * a_norm) + (self.leg_b_basis.direction.sign * b_norm) - k_val
            spread_unit = apply_cap_floor(spread_unit, self.cap_floor, target="price")

            eff_qty = q_val * self.contract_multiplier
            raw_period = eff_qty * spread_unit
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
