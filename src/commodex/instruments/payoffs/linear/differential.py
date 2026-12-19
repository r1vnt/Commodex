"""Physical and financial price differential linear payoff ``Pi = Q * (S + D - K)`` (Section 7.1)."""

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

__all__ = ("PriceDifferentialPayoff",)


@dataclass(frozen=True, kw_only=True)
class PriceDifferentialPayoff(BaseLinearPayoff):
    """Physical/financial differential payoff ``Pi = sign * Q * multiplier * (S_ref + D - K)``."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.LINEAR, PayoffCapability.SCALAR, PayoffCapability.TERMINAL}
    )

    reference_price_key: str
    differential: Decimal | None = None
    differential_reference: str | None = None
    strike_price: Decimal = Decimal("0")
    quantity: Decimal | None = None
    quantity_reference: str | None = None
    contract_multiplier: Decimal = Decimal("1")
    price_unit: str | None = None
    quantity_unit: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "reference_price_key", _text(self.reference_price_key, "reference_price_key"))
        d = _exact_decimal(self.differential, "differential") if self.differential is not None else None
        object.__setattr__(self, "differential", d)
        if self.differential_reference is not None:
            object.__setattr__(self, "differential_reference", _text(self.differential_reference, "differential_reference"))
        if self.differential is None and self.differential_reference is None:
            raise ValueError("PriceDifferentialPayoff requires either differential or differential_reference")
        object.__setattr__(self, "strike_price", _exact_decimal(self.strike_price, "strike_price"))
        q = _exact_decimal(self.quantity, "quantity") if self.quantity is not None else None
        if q is not None and q < Decimal("0"):
            raise ValueError(f"quantity must be >= 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("PriceDifferentialPayoff requires either quantity or quantity_reference")
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:reference",
                dependency_kind="observable",
                target_reference=self.reference_price_key,
            )
        ]
        if self.differential_reference is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:differential",
                    dependency_kind="observable",
                    target_reference=self.differential_reference,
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
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        mode = _extract_mode(context)
        missing: list[str] = []

        ref, ok_r = resolve_linear_input(context, self.reference_price_key, expected_unit=self.price_unit)
        if not ok_r or ref is None:
            missing.append(self.reference_price_key)
        diff, ok_d = resolve_linear_input(
            context, self.differential_reference, static_value=self.differential, expected_unit=self.price_unit
        )
        if not ok_d or diff is None:
            missing.append(self.differential_reference or "differential")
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

        assert ref is not None and diff is not None and qty is not None
        self._validate_price_sign(ref, "reference price")

        total_qty = qty * self.contract_multiplier
        eff_price = apply_quotation_scale(ref + diff, self.quotation_scale)
        eff_price = apply_quantity_tiers(eff_price, total_qty, self.quantity_tiers)
        eff_price = apply_cap_floor(eff_price, self.cap_floor, target="price")
        raw = total_qty * (eff_price - self.strike_price)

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
