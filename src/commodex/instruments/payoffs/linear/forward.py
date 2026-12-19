"""Linear price-difference / forward payoff ``Pi = Q * (S - K)`` (Section 7.3)."""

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
    "ForwardPayoff",
    "evaluate_forward_payoff",
)


@dataclass(frozen=True, kw_only=True)
class ForwardPayoff(BaseLinearPayoff):
    """Linear price-difference payoff ``Pi = sign * Q * multiplier * (S - K)`` (Section 7.3)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.LINEAR, PayoffCapability.SCALAR, PayoffCapability.TERMINAL}
    )

    reference_price_key: str
    strike_price: Decimal | None = None
    strike_reference: str | None = None
    quantity: Decimal | None = None
    quantity_reference: str | None = None
    contract_multiplier: Decimal = Decimal("1")
    price_unit: str | None = None
    quantity_unit: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "reference_price_key", _text(self.reference_price_key, "reference_price_key"))
        k = _exact_decimal(self.strike_price, "strike_price") if self.strike_price is not None else None
        object.__setattr__(self, "strike_price", k)
        if self.strike_reference is not None:
            object.__setattr__(self, "strike_reference", _text(self.strike_reference, "strike_reference"))
        if self.strike_price is None and self.strike_reference is None:
            raise ValueError("ForwardPayoff requires either strike_price or strike_reference")
        q = _exact_decimal(self.quantity, "quantity") if self.quantity is not None else None
        if q is not None and q < Decimal("0"):
            raise ValueError(f"quantity must be >= 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("ForwardPayoff requires either quantity or quantity_reference")
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:price",
                dependency_kind="observable",
                target_reference=self.reference_price_key,
            )
        ]
        if self.strike_reference is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:strike",
                    dependency_kind="parameter",
                    target_reference=self.strike_reference,
                )
            )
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

        spot, ok_s = resolve_linear_input(context, self.reference_price_key, expected_unit=self.price_unit)
        if not ok_s or spot is None:
            missing.append(self.reference_price_key)

        strike, ok_k = resolve_linear_input(
            context, self.strike_reference, static_value=self.strike_price, expected_unit=self.price_unit, is_parameter=True
        )
        if not ok_k or strike is None:
            missing.append(self.strike_reference or "strike_price")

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

        assert spot is not None and strike is not None and qty is not None
        self._validate_price_sign(spot, "reference price")
        self._validate_price_sign(strike, "contractual price")
        if qty < Decimal("0"):
            raise ValueError(f"Resolved quantity must be >= 0 (got {qty})")

        total_qty = qty * self.contract_multiplier
        s_eff = apply_quotation_scale(spot, self.quotation_scale)
        k_eff = apply_quotation_scale(strike, self.quotation_scale)
        k_eff = apply_quantity_tiers(k_eff, total_qty, self.quantity_tiers)
        s_eff = apply_cap_floor(s_eff, self.cap_floor, target="price")

        raw = total_qty * (s_eff - k_eff)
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


def evaluate_forward_payoff(
    *,
    reference_price: Decimal | int | str,
    strike_price: Decimal | int | str,
    quantity: Decimal | int | str,
    currency: str,
    payoff_id: str = "forward",
    **kwargs: Any,
) -> PayoffResult:
    """Functional convenience helper for ``Pi = Q * (S - K)``."""
    p = ForwardPayoff(
        payoff_id=payoff_id,
        reference_price_key="S",
        strike_price=_exact_decimal(strike_price, "strike_price"),
        quantity=_exact_decimal(quantity, "quantity"),
        currency=currency,
        **kwargs,
    )
    return p.evaluate({"S": _exact_decimal(reference_price, "reference_price")})
