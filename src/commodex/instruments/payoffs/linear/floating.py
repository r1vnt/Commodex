"""Floating linear payoff ``Pi = Q * (factor * S + spread)`` (Section 7.1)."""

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

__all__ = ("FloatingPayoff",)


@dataclass(frozen=True, kw_only=True)
class FloatingPayoff(BaseLinearPayoff):
    """Single-reference floating linear payoff ``Pi = sign * Q * multiplier * (factor * S + spread)``."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.LINEAR, PayoffCapability.SCALAR, PayoffCapability.TERMINAL}
    )

    reference_price_key: str
    quantity: Decimal | None = None
    quantity_reference: str | None = None
    contract_multiplier: Decimal = Decimal("1")
    participation_factor: Decimal = Decimal("1")
    spread: Decimal = Decimal("0")
    price_unit: str | None = None
    quantity_unit: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "reference_price_key", _text(self.reference_price_key, "reference_price_key"))
        q = _exact_decimal(self.quantity, "quantity") if self.quantity is not None else None
        if q is not None and q < Decimal("0"):
            raise ValueError(f"quantity must be >= 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("FloatingPayoff requires either quantity or quantity_reference")
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        object.__setattr__(self, "participation_factor", _exact_decimal(self.participation_factor, "participation_factor"))
        object.__setattr__(self, "spread", _exact_decimal(self.spread, "spread"))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:price",
                dependency_kind="observable",
                target_reference=self.reference_price_key,
            )
        ]
        if self.quantity_reference is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:quantity",
                    dependency_kind="observable",
                    target_reference=self.quantity_reference,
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
        missing: list[str] = []

        price, ok_p = resolve_linear_input(context, self.reference_price_key, expected_unit=self.price_unit)
        if not ok_p or price is None:
            missing.append(self.reference_price_key)

        qty, ok_q = resolve_linear_input(
            context, self.quantity_reference, static_value=self.quantity, expected_unit=self.quantity_unit
        )
        if not ok_q or qty is None:
            missing.append(self.quantity_reference or "quantity")

        if missing:
            return build_linear_result(
                payoff_id=self.payoff_id,
                mode=mode,
                signed_value=None,
                currency=self.output_currency,
                status=EvaluationStatus.UNRESOLVED,
                unresolved=tuple(missing),
            )

        assert price is not None and qty is not None
        self._validate_price_sign(price, "reference price")
        if qty < Decimal("0"):
            raise ValueError(f"Resolved quantity must be >= 0 (got {qty})")

        scaled_price = apply_quotation_scale(price, self.quotation_scale)
        eff_price = scaled_price * self.participation_factor + self.spread
        eff_price = apply_quantity_tiers(eff_price, qty * self.contract_multiplier, self.quantity_tiers)
        eff_price = apply_cap_floor(eff_price, self.cap_floor, target="price")

        total_qty = qty * self.contract_multiplier
        raw = total_qty * eff_price
        final, fx_missing = self._finalize_amount(raw, context)
        if fx_missing:
            return build_linear_result(
                payoff_id=self.payoff_id,
                mode=mode,
                signed_value=None,
                currency=self.output_currency,
                quantity=total_qty,
                status=EvaluationStatus.UNRESOLVED,
                unresolved=fx_missing,
            )
        return build_linear_result(
            payoff_id=self.payoff_id,
            mode=mode,
            signed_value=final,
            currency=self.output_currency,
            quantity=total_qty,
        )
