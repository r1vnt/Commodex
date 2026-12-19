"""Transport loss / line-loss adjustment payoff (physical loss volume and optional monetary cost) (Section 22.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffResult
from .base import BaseTransportationPayoff

__all__ = ("TransportLossAdjustmentPayoff",)


@dataclass(frozen=True, kw_only=True)
class TransportLossAdjustmentPayoff(BaseTransportationPayoff):
    """Computes transport/transmission loss ``Q_loss = Q_injected * loss_fraction`` and optional monetary valuation."""

    injected_quantity_key: str
    loss_fraction: Decimal | None = Decimal("0")
    loss_fraction_key: str | None = None
    reference_price_key: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "injected_quantity_key", _text(self.injected_quantity_key, "injected_quantity_key"))
        if self.loss_fraction is not None:
            lf = _exact_decimal(self.loss_fraction, "loss_fraction")
            if lf < Decimal("0") or lf >= Decimal("1"):
                raise ValueError("loss_fraction must lie in [0, 1)")
            object.__setattr__(self, "loss_fraction", lf)
        if self.loss_fraction_key is not None:
            object.__setattr__(self, "loss_fraction_key", _text(self.loss_fraction_key, "loss_fraction_key"))
        if self.loss_fraction is None and self.loss_fraction_key is None:
            raise ValueError("TransportLossAdjustmentPayoff requires loss_fraction or loss_fraction_key")
        if self.reference_price_key is not None:
            object.__setattr__(self, "reference_price_key", _text(self.reference_price_key, "reference_price_key"))

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q_in, ok_q = resolve_linear_input(context, self.injected_quantity_key)
        lf, ok_l = resolve_linear_input(
            context,
            self.loss_fraction_key,
            static_value=None if self.loss_fraction_key is not None else self.loss_fraction,
            is_parameter=True,
        )
        if not ok_q or q_in is None or not ok_l or lf is None:
            miss = [*([] if (ok_q and q_in is not None) else [self.injected_quantity_key]), *([] if (ok_l and lf is not None) else [self.loss_fraction_key or "loss_fraction"])]
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.QUANTITY if self.reference_price_key is None else PayoffOutcomeType.COMPOSITE,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unit=self.quantity_unit,
                unresolved_requirements=tuple(miss),
            )

        q_loss = q_in * lf
        q_deliv = q_in - q_loss
        if self.reference_price_key is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.QUANTITY,
                mode=eval_mode,
                value=None,
                quantity=q_deliv * self.contract_multiplier,
                unit=self.quantity_unit,
                currency=self.currency,
                diagnostics=(
                    f"loss_quantity={format(q_loss.normalize(), 'f')}",
                    f"delivered_quantity={format(q_deliv.normalize(), 'f')}",
                ),
            )

        px, ok_p = resolve_linear_input(context, self.reference_price_key)
        if not ok_p or px is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL,
                outcome_type=PayoffOutcomeType.COMPOSITE,
                mode=eval_mode,
                value=None,
                quantity=q_deliv * self.contract_multiplier,
                unit=self.quantity_unit,
                currency=self.currency,
                unresolved_requirements=(self.reference_price_key,),
            )

        cash_cost = apply_rounding(
            -q_loss * px * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.COMPOSITE,
            mode=eval_mode,
            value=cash_cost,
            quantity=q_deliv * self.contract_multiplier,
            unit=self.quantity_unit,
            currency=self.currency,
            diagnostics=(
                f"loss_quantity={format(q_loss.normalize(), 'f')}",
                f"loss_cost={format(cash_cost.normalize(), 'f')}",
            ),
        )
