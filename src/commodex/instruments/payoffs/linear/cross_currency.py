"""Cross-currency linear payoff converting via an observed FX fixing at price or payoff stage (Section 7.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..enums import EvaluationStatus
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import (
    BaseLinearPayoff,
    _extract_mode,
    _normalize_ccy,
    apply_cap_floor,
    apply_quotation_scale,
    apply_rounding,
    build_linear_result,
    resolve_linear_input,
    validate_contract_multiplier,
)

__all__ = (
    "CrossCurrencyStage",
    "CrossCurrencyLinearPayoff",
)


class CrossCurrencyStage(StrEnum):
    """Contractual stage at which observed FX conversion is applied."""

    PRICE = "price"    # Convert S into settlement_currency before subtracting strike K (K in settlement_currency)
    PAYOFF = "payoff"  # Compute Q * (S - K) in underlying currency, then convert cash amount at FX fixing


@dataclass(frozen=True, kw_only=True)
class CrossCurrencyLinearPayoff(BaseLinearPayoff):
    """Cross-currency linear payoff converting via an observed FX fixing (never silently mixing currencies)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.LINEAR, PayoffCapability.MULTI_ASSET, PayoffCapability.TERMINAL}
    )

    reference_price_key: str
    strike_price: Decimal
    quantity: Decimal | None = None
    quantity_reference: str | None = None
    contract_multiplier: Decimal = Decimal("1")
    conversion_stage: CrossCurrencyStage = CrossCurrencyStage.PAYOFF
    price_unit: str | None = None
    quantity_unit: str | None = None

    def __post_init__(self) -> None:
        if self.settlement_currency is None:
            raise ValueError("CrossCurrencyLinearPayoff requires settlement_currency")
        object.__setattr__(self, "settlement_currency", _normalize_ccy(self.settlement_currency, "settlement_currency"))
        if self.fx_reference is None:
            raise ValueError("CrossCurrencyLinearPayoff requires an observed fx_reference")
        super().__post_init__()
        if self.settlement_currency == self.currency:
            raise ValueError("CrossCurrencyLinearPayoff requires settlement_currency != underlying currency")
        object.__setattr__(self, "reference_price_key", _text(self.reference_price_key, "reference_price_key"))
        object.__setattr__(self, "strike_price", _exact_decimal(self.strike_price, "strike_price"))
        q = _exact_decimal(self.quantity, "quantity") if self.quantity is not None else None
        if q is not None and q < Decimal("0"):
            raise ValueError(f"quantity must be >= 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("CrossCurrencyLinearPayoff requires either quantity or quantity_reference")
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        stage = (
            self.conversion_stage
            if isinstance(self.conversion_stage, CrossCurrencyStage)
            else CrossCurrencyStage(str(self.conversion_stage))
        )
        object.__setattr__(self, "conversion_stage", stage)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        assert self.fx_reference is not None
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:price",
                dependency_kind="observable",
                target_reference=self.reference_price_key,
            ),
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:fx",
                dependency_kind="fx",
                target_reference=self.fx_reference,
            ),
        ]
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

        spot, ok_s = resolve_linear_input(context, self.reference_price_key, expected_unit=self.price_unit)
        if not ok_s or spot is None:
            missing.append(self.reference_price_key)
        qty, ok_q = resolve_linear_input(
            context, self.quantity_reference, static_value=self.quantity, expected_unit=self.quantity_unit
        )
        if not ok_q or qty is None:
            missing.append(self.quantity_reference or "quantity")
        fx, ok_fx = self._resolve_fx_rate(context)
        if not ok_fx or fx is None:
            missing.append(self.fx_reference or "fx_rate")

        if missing:
            return build_linear_result(
                payoff_id=self.payoff_id,
                mode=mode,
                signed_value=None,
                currency=self.output_currency,
                status=EvaluationStatus.UNRESOLVED,
                unresolved=tuple(missing),
            )

        assert spot is not None and qty is not None and fx is not None
        self._validate_price_sign(spot, "reference price")
        total_qty = qty * self.contract_multiplier
        s_scaled = apply_quotation_scale(spot, self.quotation_scale)

        if self.conversion_stage is CrossCurrencyStage.PRICE:
            s_conv = apply_cap_floor(s_scaled * fx, self.cap_floor, target="price")
            raw = self.direction.sign * total_qty * (s_conv - self.strike_price)
            raw = apply_cap_floor(raw, self.cap_floor, target="payoff")
            final = apply_rounding(raw, self.rounding, unit=self.output_currency)
        else:
            s_eff = apply_cap_floor(s_scaled, self.cap_floor, target="price")
            k_eff = apply_quotation_scale(self.strike_price, self.quotation_scale)
            raw = self.direction.sign * total_qty * (s_eff - k_eff)
            raw = apply_cap_floor(raw, self.cap_floor, target="payoff")
            final = apply_rounding(raw * fx, self.rounding, unit=self.output_currency)

        return build_linear_result(
            payoff_id=self.payoff_id,
            mode=mode,
            signed_value=final,
            currency=self.output_currency,
            quantity=total_qty,
            diagnostics=(
                f"underlying_currency={self.currency}",
                f"conversion_stage={self.conversion_stage.value}",
                f"fx_rate={format(fx.normalize(), 'f')}",
            ),
        )
