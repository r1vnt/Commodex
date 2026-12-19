"""Quantity-weighted linear payoff ``Pi = (S_bar_Q - K) * sum(Q_i)`` for physical/PPA deliveries (Section 7.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..enums import EvaluationStatus
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import (
    BaseLinearPayoff,
    _extract_mode,
    apply_cap_floor,
    apply_quantity_tiers,
    apply_quotation_scale,
    build_linear_result,
    resolve_linear_input,
    validate_contract_multiplier,
)

__all__ = (
    "QuantityWeightedSlice",
    "QuantityWeightedLinearPayoff",
)


@dataclass(frozen=True, slots=True)
class QuantityWeightedSlice:
    """Single observation slice pairing a price reference with its delivered/metered quantity."""

    slice_id: str
    price_reference: str
    quantity: Decimal | None = None
    quantity_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "slice_id", _text(self.slice_id, "slice_id"))
        object.__setattr__(self, "price_reference", _text(self.price_reference, "price_reference"))
        q = _exact_decimal(self.quantity, "quantity") if self.quantity is not None else None
        if q is not None and q < Decimal("0"):
            raise ValueError(f"QuantityWeightedSlice.quantity must be >= 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("QuantityWeightedSlice requires either quantity or quantity_reference")


@dataclass(frozen=True, kw_only=True)
class QuantityWeightedLinearPayoff(BaseLinearPayoff):
    """Volume-weighted linear payoff ``Pi = sign * Q_total * (S_bar_Q - K)`` where ``S_bar_Q = sum(Q_i S_i) / sum(Q_i)``."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.LINEAR, PayoffCapability.QUANTITY, PayoffCapability.PATH_DEPENDENT}
    )

    slices: tuple[QuantityWeightedSlice, ...]
    strike_price: Decimal = Decimal("0")
    contract_multiplier: Decimal = Decimal("1")
    price_unit: str | None = None
    quantity_unit: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        sl = tuple(self.slices)
        if not sl:
            raise ValueError("QuantityWeightedLinearPayoff requires at least one QuantityWeightedSlice")
        for item in sl:
            if not isinstance(item, QuantityWeightedSlice):
                raise TypeError("All slices must be QuantityWeightedSlice instances")
        object.__setattr__(self, "slices", sl)
        object.__setattr__(self, "strike_price", _exact_decimal(self.strike_price, "strike_price"))
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for s in self.slices:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:{s.slice_id}:price",
                    dependency_kind="observable",
                    target_reference=s.price_reference,
                )
            )
            if s.quantity_reference is not None:
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{s.slice_id}:quantity",
                        dependency_kind="observable",
                        target_reference=s.quantity_reference,
                    )
                )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        mode = _extract_mode(context)
        missing: list[str] = []
        weighted_price_sum = Decimal("0")
        total_qty = Decimal("0")

        for s in self.slices:
            p_val, ok_p = resolve_linear_input(context, s.price_reference, expected_unit=self.price_unit)
            if not ok_p or p_val is None:
                missing.append(s.price_reference)
            q_val, ok_q = resolve_linear_input(
                context, s.quantity_reference, static_value=s.quantity, expected_unit=self.quantity_unit
            )
            if not ok_q or q_val is None:
                missing.append(s.quantity_reference or f"{s.slice_id}:quantity")
            if ok_p and ok_q and p_val is not None and q_val is not None:
                self._validate_price_sign(p_val, f"slice {s.slice_id} price")
                if q_val < Decimal("0"):
                    raise ValueError(f"Slice {s.slice_id!r} quantity must be >= 0 (got {q_val})")
                weighted_price_sum += p_val * q_val
                total_qty += q_val

        if missing:
            return build_linear_result(
                payoff_id=self.payoff_id,
                mode=mode,
                signed_value=None,
                currency=self.output_currency,
                status=EvaluationStatus.UNRESOLVED,
                unresolved=tuple(dict.fromkeys(missing)),
            )

        scaled_qty = total_qty * self.contract_multiplier
        if total_qty == Decimal("0"):
            final, fx_missing = self._finalize_amount(Decimal("0"), context)
            if fx_missing:
                return build_linear_result(
                    payoff_id=self.payoff_id,
                    mode=mode,
                    signed_value=None,
                    currency=self.output_currency,
                    quantity=Decimal("0"),
                    status=EvaluationStatus.UNRESOLVED,
                    unresolved=fx_missing,
                )
            return build_linear_result(
                payoff_id=self.payoff_id,
                mode=mode,
                signed_value=final,
                currency=self.output_currency,
                quantity=Decimal("0"),
                diagnostics=("vwap=0",),
            )

        vwap = apply_quotation_scale(weighted_price_sum / total_qty, self.quotation_scale)
        k_eff = apply_quantity_tiers(apply_quotation_scale(self.strike_price, self.quotation_scale), scaled_qty, self.quantity_tiers)
        vwap = apply_cap_floor(vwap, self.cap_floor, target="price")
        raw = scaled_qty * (vwap - k_eff)

        final, fx_missing = self._finalize_amount(raw, context)
        if fx_missing:
            return build_linear_result(
                payoff_id=self.payoff_id,
                mode=mode,
                signed_value=None,
                currency=self.output_currency,
                quantity=scaled_qty,
                status=EvaluationStatus.UNRESOLVED,
                unresolved=fx_missing,
            )
        return build_linear_result(
            payoff_id=self.payoff_id,
            mode=mode,
            signed_value=final,
            currency=self.output_currency,
            quantity=scaled_qty,
            diagnostics=(f"vwap={format(vwap.normalize(), 'f')}",),
        )
