"""Floating-strike lookback call payoff ``Q * max(S_T - m_T, 0)`` (Section 12)."""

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

__all__ = ("FloatingStrikeLookbackCallPayoff",)


@dataclass(frozen=True, kw_only=True)
class FloatingStrikeLookbackCallPayoff(BaseLookbackPayoff):
    """Floating-strike lookback call ``Q * max(S_T - m_T, 0)`` where ``m_T = min_{t in W} S_t``."""

    right: PayoffRight = PayoffRight.CALL
    terminal_price_key: str
    quantity: Decimal | None = None
    quantity_reference: str | None = None
    strike_adjustment: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        object.__setattr__(self, "right", PayoffRight.CALL)
        super().__post_init__()
        object.__setattr__(self, "terminal_price_key", _text(self.terminal_price_key, "terminal_price_key"))
        q = _exact_decimal(self.quantity, "quantity") if self.quantity is not None else None
        if q is not None and q < Decimal("0"):
            raise ValueError("quantity must be >= 0")
        object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("FloatingStrikeLookbackCallPayoff requires quantity or quantity_reference")
        object.__setattr__(self, "strike_adjustment", _exact_decimal(self.strike_adjustment, "strike_adjustment"))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:path",
                dependency_kind="observable",
                target_reference=self.path_key,
            ),
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:terminal",
                dependency_kind="observable",
                target_reference=self.terminal_price_key,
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
        extrema = self.resolve_extrema(context)

        missing: list[str] = []
        s_t, ok_s = resolve_linear_input(context, self.terminal_price_key)
        if not ok_s or s_t is None:
            missing.append(self.terminal_price_key)
        q_val, ok_q = resolve_linear_input(context, self.quantity_reference, static_value=self.quantity)
        if not ok_q or q_val is None:
            missing.append(self.quantity_reference or "quantity")

        if not extrema.is_complete or extrema.final_minimum is None or missing:
            return self._build_partial_result(
                extrema=extrema, mode=mode, context=context, extra_unresolved=tuple(missing)
            )

        assert s_t is not None and q_val is not None
        s_eff = apply_quotation_scale(s_t, self.quotation_scale)
        m_eff = apply_quotation_scale(extrema.final_minimum, self.quotation_scale) + self.strike_adjustment
        per_unit = call_intrinsic_per_unit(s_eff, m_eff)
        return self._build_complete_result(
            per_unit=per_unit,
            total_qty=q_val * self.contract_multiplier,
            extrema=extrema,
            mode=mode,
            context=context,
            extra_diagnostics=(f"S_T={format(s_eff.normalize(), 'f')}",),
        )
