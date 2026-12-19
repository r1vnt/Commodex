"""Fixed-strike lookback call payoff ``Q * max(M_T - K, 0)`` (Section 12)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import PayoffRight
from ..linear.base import _extract_mode, apply_quotation_scale, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from ..vanilla.intrinsic import call_intrinsic_per_unit
from .base import BaseLookbackPayoff

__all__ = ("FixedStrikeLookbackCallPayoff",)


@dataclass(frozen=True, kw_only=True)
class FixedStrikeLookbackCallPayoff(BaseLookbackPayoff):
    """Fixed-strike lookback call ``Q * max(M_T - K, 0)`` where ``M_T = max_{t in W} S_t``."""

    right: PayoffRight = PayoffRight.CALL
    strike_price: Decimal | None = None
    strike_reference: str | None = None
    quantity: Decimal | None = None
    quantity_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "right", PayoffRight.CALL)
        super().__post_init__()
        k = _exact_decimal(self.strike_price, "strike_price") if self.strike_price is not None else None
        object.__setattr__(self, "strike_price", k)
        if self.strike_reference is not None:
            object.__setattr__(self, "strike_reference", _text(self.strike_reference, "strike_reference"))
        if self.strike_price is None and self.strike_reference is None:
            raise ValueError("FixedStrikeLookbackCallPayoff requires strike_price or strike_reference")
        q = _exact_decimal(self.quantity, "quantity") if self.quantity is not None else None
        if q is not None and q < Decimal("0"):
            raise ValueError("quantity must be >= 0")
        object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("FixedStrikeLookbackCallPayoff requires quantity or quantity_reference")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:path",
                dependency_kind="observable",
                target_reference=self.path_key,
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
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        mode = _extract_mode(context)
        extrema = self.resolve_extrema(context)

        missing: list[str] = []
        k_val, ok_k = resolve_linear_input(context, self.strike_reference, static_value=self.strike_price, is_parameter=True)
        if not ok_k or k_val is None:
            missing.append(self.strike_reference or "strike_price")
        q_val, ok_q = resolve_linear_input(context, self.quantity_reference, static_value=self.quantity)
        if not ok_q or q_val is None:
            missing.append(self.quantity_reference or "quantity")

        if not extrema.is_complete or extrema.final_maximum is None or missing:
            return self._build_partial_result(
                extrema=extrema, mode=mode, context=context, extra_unresolved=tuple(missing)
            )

        assert k_val is not None and q_val is not None
        m_eff = apply_quotation_scale(extrema.final_maximum, self.quotation_scale)
        k_eff = apply_quotation_scale(k_val, self.quotation_scale)
        per_unit = call_intrinsic_per_unit(m_eff, k_eff)
        return self._build_complete_result(
            per_unit=per_unit,
            total_qty=q_val * self.contract_multiplier,
            extrema=extrema,
            mode=mode,
            context=context,
        )
