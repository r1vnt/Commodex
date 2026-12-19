"""Physical commodity service delivery payoff (storage, transport, tolling, processing) (Section 18.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..linear.base import apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from .base import (
    BasePhysicalPayoff,
    PhysicalElementKind,
    PhysicalPayoffElement,
    PhysicalPayoffOutcome,
)

__all__ = ("ServiceDeliveryPayoff",)


@dataclass(frozen=True, kw_only=True)
class ServiceDeliveryPayoff(BasePhysicalPayoff):
    """Physical infrastructure or conversion service (storage, pipeline, tolling) paired with tariff payment."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.PHYSICAL,
            PayoffCapability.COMPOSITE,
        }
    )

    service_type: str  # e.g. "storage_injection", "pipeline_transport", "refining_tolling"
    tariff_per_unit: Decimal | None = None
    tariff_key: str | None = None
    fixed_capacity_fee: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "service_type", _text(self.service_type, "service_type"))
        if self.tariff_per_unit is not None:
            object.__setattr__(self, "tariff_per_unit", _exact_decimal(self.tariff_per_unit, "tariff_per_unit"))
        if self.tariff_key is not None:
            object.__setattr__(self, "tariff_key", _text(self.tariff_key, "tariff_key"))
        if self.tariff_per_unit is None and self.tariff_key is None:
            raise ValueError("ServiceDeliveryPayoff requires tariff_per_unit or tariff_key")
        fcf = _exact_decimal(self.fixed_capacity_fee, "fixed_capacity_fee")
        if fcf < Decimal("0"):
            raise ValueError("fixed_capacity_fee must be >= 0")
        object.__setattr__(self, "fixed_capacity_fee", fcf)

    def _resolve_unit_price(self, context: Any) -> tuple[Decimal | None, tuple[str, ...], tuple[str, ...]]:
        t, ok = resolve_linear_input(context, self.tariff_key, static_value=self.tariff_per_unit, is_parameter=True)
        if not ok or t is None:
            return None, (self.tariff_key or "tariff_per_unit",), ()
        return t, (), (f"service_type={self.service_type}",)

    def evaluate_physical(self, context: Any) -> PhysicalPayoffOutcome | None:
        qty, q_miss = self._resolve_quantity(context)
        tariff, t_miss, t_diags = self._resolve_unit_price(context)
        if q_miss or t_miss or qty is None or tariff is None:
            return None
        adj_total, adj_elems, a_miss = self._resolve_adjustments(qty, context)
        if a_miss:
            return None

        invoice_val = apply_rounding(
            self.fixed_capacity_fee + qty * tariff + adj_total, self.rounding, unit=self.currency
        )
        party_cash = invoice_val * self.side.cash_sign
        party_svc = qty * self.side.physical_sign

        svc_elem = PhysicalPayoffElement(
            element_id=f"{self.payoff_id}:service",
            kind=PhysicalElementKind.SERVICE_DELIVERY,
            description=f"Physical service delivery: {self.service_type}",
            quantity=party_svc,
            quantity_unit=self.quantity_unit,
            commodity_reference=self.commodity_reference,
        )
        cash_elem = PhysicalPayoffElement(
            element_id=f"{self.payoff_id}:service_fee",
            kind=PhysicalElementKind.CASH_PAYMENT,
            description="Contractual service fee / tariff",
            cash_amount=party_cash,
            currency=self.currency,
        )
        return PhysicalPayoffOutcome(
            side=self.side,
            commodity_reference=self.commodity_reference,
            quantity=qty,
            quantity_unit=self.quantity_unit,
            unit_price=tariff,
            price_unit=self.price_unit or f"{self.currency}/{self.quantity_unit}",
            invoice_value=invoice_val,
            party_cash_flow=party_cash,
            party_physical_quantity=party_svc,
            currency=self.currency,
            elements=(svc_elem, cash_elem, *adj_elems),
            diagnostics=t_diags,
        )
