"""Rate-based linear payoff ``Pi = (S - K) * R * H`` and shaped ``sum((S_i - K_i) * R_i * dt_i)`` (Section 7.7)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..enums import EvaluationStatus
from ..primitives.dimensional import convert_dimensional_value, multiply_dimensional, validate_unit_string
from ..primitives.types import DimensionalValue, _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import (
    BaseLinearPayoff,
    _extract_mode,
    apply_cap_floor,
    apply_quotation_scale,
    build_linear_result,
    resolve_linear_input,
)

__all__ = (
    "DeliveryInterval",
    "RateBasedLinearPayoff",
)


@dataclass(frozen=True, slots=True)
class DeliveryInterval:
    """Single constant-rate delivery interval ``(R_i, dt_i, S_i, K_i)`` for power, gas, or pipeline flows."""

    interval_id: str
    duration: Decimal
    duration_unit: str = "hours"
    rate: Decimal | None = None
    rate_reference: str | None = None
    rate_unit: str = "MW"
    price_reference: str | None = None
    fixed_price: Decimal | None = None
    fixed_price_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "interval_id", _text(self.interval_id, "interval_id"))
        dur = _exact_decimal(self.duration, "duration")
        if dur < Decimal("0"):
            raise ValueError(f"DeliveryInterval.duration must be >= 0 (got {dur})")
        object.__setattr__(self, "duration", dur)
        du = _text(self.duration_unit, "duration_unit")
        validate_unit_string(du)
        object.__setattr__(self, "duration_unit", du)

        r = _exact_decimal(self.rate, "rate") if self.rate is not None else None
        if r is not None and r < Decimal("0"):
            raise ValueError(f"DeliveryInterval.rate must be >= 0 (got {r})")
        object.__setattr__(self, "rate", r)
        if self.rate_reference is not None:
            object.__setattr__(self, "rate_reference", _text(self.rate_reference, "rate_reference"))
        if self.rate is None and self.rate_reference is None:
            raise ValueError("DeliveryInterval requires either rate or rate_reference")
        ru = _text(self.rate_unit, "rate_unit")
        validate_unit_string(ru)
        object.__setattr__(self, "rate_unit", ru)

        if self.price_reference is not None:
            object.__setattr__(self, "price_reference", _text(self.price_reference, "price_reference"))
        fp = _exact_decimal(self.fixed_price, "fixed_price") if self.fixed_price is not None else None
        object.__setattr__(self, "fixed_price", fp)
        if self.fixed_price_reference is not None:
            object.__setattr__(self, "fixed_price_reference", _text(self.fixed_price_reference, "fixed_price_reference"))


@dataclass(frozen=True, kw_only=True)
class RateBasedLinearPayoff(BaseLinearPayoff):
    """Constant-rate ``(S - K) * R * H`` or shaped ``sum_i (S_i - K_i) * R_i * dt_i`` payoff (Section 7.7)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.LINEAR, PayoffCapability.PERIODIC, PayoffCapability.QUANTITY}
    )

    intervals: tuple[DeliveryInterval, ...]
    default_price_reference: str | None = None
    default_fixed_price: Decimal | None = None
    energy_unit: str = "MWh"
    price_unit: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        ivs = tuple(self.intervals)
        if not ivs:
            raise ValueError("RateBasedLinearPayoff requires at least one DeliveryInterval")
        seen: set[str] = set()
        for iv in ivs:
            if not isinstance(iv, DeliveryInterval):
                raise TypeError("All intervals must be DeliveryInterval instances")
            if iv.interval_id in seen:
                raise ValueError(f"Duplicate interval_id {iv.interval_id!r}")
            seen.add(iv.interval_id)
        object.__setattr__(self, "intervals", ivs)
        if self.default_price_reference is not None:
            object.__setattr__(self, "default_price_reference", _text(self.default_price_reference, "default_price_reference"))
        if self.default_fixed_price is not None:
            object.__setattr__(self, "default_fixed_price", _exact_decimal(self.default_fixed_price, "default_fixed_price"))
        eu = _text(self.energy_unit, "energy_unit")
        validate_unit_string(eu)
        object.__setattr__(self, "energy_unit", eu)

        for iv in ivs:
            if iv.price_reference is None and self.default_price_reference is None:
                raise ValueError(f"Interval {iv.interval_id!r} requires price_reference or default_price_reference")
            if iv.fixed_price is None and iv.fixed_price_reference is None and self.default_fixed_price is None:
                raise ValueError(
                    f"Interval {iv.interval_id!r} requires fixed_price, fixed_price_reference, or default_fixed_price"
                )

    @classmethod
    def constant_rate(
        cls,
        *,
        payoff_id: str,
        price_reference: str,
        fixed_price: Decimal,
        rate: Decimal,
        duration: Decimal,
        currency: str,
        rate_unit: str = "MW",
        duration_unit: str = "hours",
        energy_unit: str = "MWh",
        **kwargs: Any,
    ) -> RateBasedLinearPayoff:
        """Convenience constructor for single constant-rate contract ``(S - K) * R * H``."""
        return cls(
            payoff_id=payoff_id,
            currency=currency,
            energy_unit=energy_unit,
            intervals=(
                DeliveryInterval(
                    interval_id="delivery",
                    rate=rate,
                    rate_unit=rate_unit,
                    duration=duration,
                    duration_unit=duration_unit,
                    price_reference=price_reference,
                    fixed_price=fixed_price,
                ),
            ),
            **kwargs,
        )

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        seen_keys: set[tuple[str, str]] = set()
        for iv in self.intervals:
            p_key = iv.price_reference or self.default_price_reference
            if p_key is not None and ("observable", p_key) not in seen_keys:
                seen_keys.add(("observable", p_key))
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{iv.interval_id}:price",
                        dependency_kind="observable",
                        target_reference=p_key,
                    )
                )
            if iv.rate_reference is not None and ("observable", iv.rate_reference) not in seen_keys:
                seen_keys.add(("observable", iv.rate_reference))
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{iv.interval_id}:rate",
                        dependency_kind="observable",
                        target_reference=iv.rate_reference,
                    )
                )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        mode = _extract_mode(context)
        interval_results: list[PayoffResult] = []
        all_missing: list[str] = []
        total_amount = Decimal("0")
        total_energy = Decimal("0")
        resolved_count = 0

        for iv in self.intervals:
            iv_missing: list[str] = []
            p_key = iv.price_reference or self.default_price_reference
            s_val, ok_s = resolve_linear_input(context, p_key, expected_unit=self.price_unit)
            if not ok_s or s_val is None:
                iv_missing.append(p_key or f"{iv.interval_id}:price")

            k_static = iv.fixed_price if iv.fixed_price is not None else self.default_fixed_price
            k_val, ok_k = resolve_linear_input(
                context, iv.fixed_price_reference, static_value=k_static, expected_unit=self.price_unit, is_parameter=True
            )
            if not ok_k or k_val is None:
                iv_missing.append(iv.fixed_price_reference or f"{iv.interval_id}:fixed_price")

            r_val, ok_r = resolve_linear_input(context, iv.rate_reference, static_value=iv.rate, expected_unit=iv.rate_unit)
            if not ok_r or r_val is None:
                iv_missing.append(iv.rate_reference or f"{iv.interval_id}:rate")

            if iv_missing:
                all_missing.extend(iv_missing)
                interval_results.append(
                    build_linear_result(
                        payoff_id=f"{self.payoff_id}:{iv.interval_id}",
                        mode=mode,
                        signed_value=None,
                        currency=self.output_currency,
                        status=EvaluationStatus.UNRESOLVED,
                        unresolved=tuple(iv_missing),
                    )
                )
                continue

            assert s_val is not None and k_val is not None and r_val is not None
            self._validate_price_sign(s_val, f"interval {iv.interval_id} price")
            self._validate_price_sign(k_val, f"interval {iv.interval_id} fixed price")
            if r_val < Decimal("0"):
                raise ValueError(f"Interval {iv.interval_id!r} delivery rate must be >= 0 (got {r_val})")

            # Full Core Units dimensional multiplication: e.g. MW * hours -> MWh
            qty_dim = multiply_dimensional(
                DimensionalValue(r_val, iv.rate_unit),
                DimensionalValue(iv.duration, iv.duration_unit),
            )
            if qty_dim.unit != self.energy_unit:
                qty_dim = convert_dimensional_value(qty_dim, self.energy_unit)
            energy_qty = qty_dim.value

            s_eff = apply_cap_floor(apply_quotation_scale(s_val, self.quotation_scale), self.cap_floor, target="price")
            k_eff = apply_quotation_scale(k_val, self.quotation_scale)
            raw_iv = (s_eff - k_eff) * energy_qty

            final_iv, fx_missing = self._finalize_amount(raw_iv, context)
            if fx_missing:
                all_missing.extend(fx_missing)
                interval_results.append(
                    build_linear_result(
                        payoff_id=f"{self.payoff_id}:{iv.interval_id}",
                        mode=mode,
                        signed_value=None,
                        currency=self.output_currency,
                        quantity=energy_qty,
                        status=EvaluationStatus.UNRESOLVED,
                        unresolved=fx_missing,
                    )
                )
                continue

            assert final_iv is not None
            resolved_count += 1
            total_amount += final_iv
            total_energy += energy_qty
            interval_results.append(
                build_linear_result(
                    payoff_id=f"{self.payoff_id}:{iv.interval_id}",
                    mode=mode,
                    signed_value=final_iv,
                    currency=self.output_currency,
                    quantity=energy_qty,
                    diagnostics=(f"energy_unit={self.energy_unit}",),
                )
            )

        if resolved_count == len(self.intervals):
            status = EvaluationStatus.COMPLETE
            agg_val: Decimal | None = total_amount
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
            quantity=total_energy if resolved_count == len(self.intervals) else None,
            status=status,
            component_results=tuple(interval_results),
            unresolved=tuple(dict.fromkeys(all_missing)),
            diagnostics=(f"energy_unit={self.energy_unit}",),
        )
