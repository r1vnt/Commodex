"""Provisional physical settlement payoff preserving residual finalisation obligations (Section 18.4)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import (
    BasePhysicalPayoff,
    PhysicalElementKind,
    PhysicalPayoffElement,
    PhysicalPayoffOutcome,
)

__all__ = (
    "ProvisionalSettlementEntry",
    "ProvisionalPhysicalPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ProvisionalSettlementEntry:
    """Immutable record distinguishing an amount previously recognised/determined from an amount actually paid."""

    settlement_id: str
    recognised_amount: Decimal  # Previously determined contractual obligation amount
    amount_paid: Decimal  # Cash actually settled / paid to date (may differ from recognised_amount!)
    stage_label: str = "provisional"

    def __post_init__(self) -> None:
        object.__setattr__(self, "settlement_id", _text(self.settlement_id, "settlement_id"))
        object.__setattr__(self, "recognised_amount", _exact_decimal(self.recognised_amount, "recognised_amount"))
        object.__setattr__(self, "amount_paid", _exact_decimal(self.amount_paid, "amount_paid"))
        object.__setattr__(self, "stage_label", _text(self.stage_label, "stage_label"))


@dataclass(frozen=True, kw_only=True)
class ProvisionalPhysicalPayoff(BasePhysicalPayoff):
    """Wraps a physical payoff to produce a provisional invoice (e.g. 90%–95%) plus residual finalisation obligation."""

    underlying_physical: BasePhysicalPayoff
    provisional_fraction: Decimal = Decimal("0.90")

    def __post_init__(self) -> None:
        if not isinstance(self.underlying_physical, BasePhysicalPayoff):
            raise TypeError("underlying_physical must be a BasePhysicalPayoff")
        pf = _exact_decimal(self.provisional_fraction, "provisional_fraction")
        if pf <= Decimal("0") or pf > Decimal("1"):
            raise ValueError(f"provisional_fraction must lie in (0, 1] (got {pf})")
        object.__setattr__(self, "provisional_fraction", pf)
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
        prov_invoice = apply_rounding(
            base_out.invoice_value * self.provisional_fraction, self.rounding, unit=self.currency
        )
        residual_est = base_out.invoice_value - prov_invoice
        party_cash = prov_invoice * base_out.side.cash_sign

        phys_elem = PhysicalPayoffElement(
            element_id=f"{self.payoff_id}:commodity",
            kind=PhysicalElementKind.COMMODITY_DELIVERY,
            description="Provisionally delivered physical commodity",
            quantity=base_out.party_physical_quantity,
            quantity_unit=base_out.quantity_unit,
            commodity_reference=base_out.commodity_reference,
        )
        prov_elem = PhysicalPayoffElement(
            element_id=f"{self.payoff_id}:provisional_invoice",
            kind=PhysicalElementKind.PROVISIONAL_INVOICE,
            description=f"Provisional invoice ({format((self.provisional_fraction * Decimal('100')).normalize(), 'f')}%)",
            cash_amount=party_cash,
            currency=self.currency,
        )
        res_elem = PhysicalPayoffElement(
            element_id=f"{self.payoff_id}:residual_finalisation",
            kind=PhysicalElementKind.RESIDUAL_PERFORMANCE_OBLIGATION,
            description="Pending final assay/quantity/price true-up obligation",
            cash_amount=residual_est * base_out.side.cash_sign,
            currency=self.currency,
        )
        return PhysicalPayoffOutcome(
            side=base_out.side,
            commodity_reference=base_out.commodity_reference,
            quantity=base_out.quantity,
            quantity_unit=base_out.quantity_unit,
            unit_price=base_out.unit_price,
            price_unit=base_out.price_unit,
            invoice_value=prov_invoice,
            party_cash_flow=party_cash,
            party_physical_quantity=base_out.party_physical_quantity,
            currency=self.currency,
            elements=(phys_elem, prov_elem),
            residual_obligations=(res_elem,),
            diagnostics=(
                f"provisional_fraction={format(self.provisional_fraction.normalize(), 'f')}",
                f"full_estimated_invoice={format(base_out.invoice_value.normalize(), 'f')}",
                f"provisional_invoice={format(prov_invoice.normalize(), 'f')}",
                *base_out.diagnostics,
            ),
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
