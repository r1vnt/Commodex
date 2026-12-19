"""Ship-or-pay pipeline/transport commitment payoff (Section 22.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..quantity.deficiency import compute_deficiency_quantity
from ..types import PayoffResult
from .base import BaseTransportationPayoff

__all__ = ("ShipOrPayPayoff",)


@dataclass(frozen=True, kw_only=True)
class ShipOrPayPayoff(BaseTransportationPayoff):
    """Shipper pays tariff on shipped volume plus ship-or-pay deficiency on ``max(min_volume - shipped, 0)``."""

    shipped_quantity_key: str
    minimum_committed_quantity: Decimal
    tariff_rate: Decimal
    deficiency_rate: Decimal | None = None  # Defaults to tariff_rate

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "shipped_quantity_key", _text(self.shipped_quantity_key, "shipped_quantity_key"))
        mcq = _exact_decimal(self.minimum_committed_quantity, "minimum_committed_quantity")
        tr = _exact_decimal(self.tariff_rate, "tariff_rate")
        if mcq < Decimal("0") or tr < Decimal("0"):
            raise ValueError("minimum_committed_quantity and tariff_rate must be >= 0")
        object.__setattr__(self, "minimum_committed_quantity", mcq)
        object.__setattr__(self, "tariff_rate", tr)
        dr = _exact_decimal(self.deficiency_rate, "deficiency_rate") if self.deficiency_rate is not None else tr
        if dr < Decimal("0"):
            raise ValueError("deficiency_rate must be >= 0")
        object.__setattr__(self, "deficiency_rate", dr)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        shipped, ok_s = resolve_linear_input(context, self.shipped_quantity_key)
        if not ok_s or shipped is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.shipped_quantity_key,),
            )
        def_q = compute_deficiency_quantity(shipped, self.minimum_committed_quantity)
        assert self.deficiency_rate is not None
        total = shipped * self.tariff_rate + def_q * self.deficiency_rate
        signed = apply_rounding(
            total * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=shipped * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"shipped_quantity={format(shipped.normalize(), 'f')}",
                f"deficiency_quantity={format(def_q.normalize(), 'f')}",
            ),
        )
