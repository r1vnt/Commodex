"""Final confirmed physical commodity settlement invoice payoff (Section 18.4)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..enums import PayoffOutcomeType
from ..linear.base import _extract_mode
from ..types import PayoffDependency, PayoffResult
from .base import (
    BasePhysicalPayoff,
    PhysicalElementKind,
    PhysicalPayoffElement,
    PhysicalPayoffOutcome,
)

__all__ = ("FinalPhysicalPayoff",)


@dataclass(frozen=True, kw_only=True)
class FinalPhysicalPayoff(BasePhysicalPayoff):
    """Produces a confirmed final physical invoice over confirmed final quantity, assays, and benchmark fixings."""

    underlying_physical: BasePhysicalPayoff

    def __post_init__(self) -> None:
        if not isinstance(self.underlying_physical, BasePhysicalPayoff):
            raise TypeError("underlying_physical must be a BasePhysicalPayoff")
        super().__post_init__()

    def get_underlying_references(self) -> tuple[str, ...]:
        return self.underlying_physical.get_underlying_references()

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return self.underlying_physical.get_dependencies()

    def _resolve_unit_price(self, context: Any) -> tuple[Decimal | None, tuple[str, ...], tuple[str, ...]]:
        return self.underlying_physical._resolve_unit_price(context)

    def evaluate_physical(self, context: Any) -> PhysicalPayoffOutcome | None:
        base_out = self.underlying_physical.evaluate_physical(context)
        if base_out is None:
            return None
        final_elems = tuple(
            PhysicalPayoffElement(
                element_id=f"{self.payoff_id}:final_invoice",
                kind=PhysicalElementKind.FINAL_INVOICE,
                description="Final confirmed commercial invoice",
                cash_amount=e.cash_amount,
                currency=e.currency,
            )
            if e.kind is PhysicalElementKind.CASH_PAYMENT
            else e
            for e in base_out.elements
        )
        return PhysicalPayoffOutcome(
            side=base_out.side,
            commodity_reference=base_out.commodity_reference,
            quantity=base_out.quantity,
            quantity_unit=base_out.quantity_unit,
            unit_price=base_out.unit_price,
            price_unit=base_out.price_unit,
            invoice_value=base_out.invoice_value,
            party_cash_flow=base_out.party_cash_flow,
            party_physical_quantity=base_out.party_physical_quantity,
            currency=base_out.currency,
            elements=final_elems,
            residual_obligations=base_out.residual_obligations,
            diagnostics=("settlement_stage=final", *base_out.diagnostics),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        outcome = self.evaluate_physical(context)
        if outcome is None:
            inner_res = self.underlying_physical.evaluate(context)
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=inner_res.status,
                outcome_type=PayoffOutcomeType.COMPOSITE,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=inner_res.unresolved_requirements,
            )
        return self._outcome_to_payoff_result(outcome, eval_mode)
