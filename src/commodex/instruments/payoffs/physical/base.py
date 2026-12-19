"""Shared multi-element base models for physical commodity payoffs (Section 18).

A physical commodity payoff contains multiple distinct economic elements (commodity delivery,
cash payment, quality/location/quantity adjustments, freight/handling charges, provisional/final
invoices, and residual performance obligations) that CANNOT be reduced to a single net scalar.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import (
    RoundingConfig,
    _extract_mode,
    _normalize_ccy,
    apply_rounding,
    resolve_linear_input,
)
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult

__all__ = (
    "PhysicalSide",
    "PhysicalElementKind",
    "PhysicalAdjustmentSpec",
    "PhysicalPayoffElement",
    "PhysicalPayoffOutcome",
    "BasePhysicalPayoff",
)


class PhysicalSide(StrEnum):
    """Reporting party's commercial role in a physical commodity contract (Section 18.2)."""

    BUYER = "buyer"  # Receives commodity (+Q), pays cash invoice (-V)
    SELLER = "seller"  # Delivers commodity (-Q), receives cash invoice (+V)

    @property
    def physical_sign(self) -> Decimal:
        return Decimal("1") if self is PhysicalSide.BUYER else Decimal("-1")

    @property
    def cash_sign(self) -> Decimal:
        return Decimal("-1") if self is PhysicalSide.BUYER else Decimal("1")


class PhysicalElementKind(StrEnum):
    """Distinct economic element types produced by physical commodity payoffs (Section 18)."""

    COMMODITY_DELIVERY = "commodity_delivery"
    CASH_PAYMENT = "cash_payment"
    QUALITY_ADJUSTMENT = "quality_adjustment"
    QUANTITY_ADJUSTMENT = "quantity_adjustment"
    LOCATION_ADJUSTMENT = "location_adjustment"
    FREIGHT_CHARGE = "freight_charge"
    HANDLING_CHARGE = "handling_charge"
    TREATMENT_REFINING_CHARGE = "treatment_refining_charge"
    PROVISIONAL_INVOICE = "provisional_invoice"
    FINAL_INVOICE = "final_invoice"
    TRUE_UP = "true_up"
    PENALTY = "penalty"
    ENTITLEMENT_TRANSFER = "entitlement_transfer"
    SERVICE_DELIVERY = "service_delivery"
    RESIDUAL_PERFORMANCE_OBLIGATION = "residual_performance_obligation"
    MAKE_UP_RIGHT = "make_up_right"
    CARRY_FORWARD_RIGHT = "carry_forward_right"


@dataclass(frozen=True, slots=True, kw_only=True)
class PhysicalAdjustmentSpec:
    """Contractual lump-sum or per-unit charge/adjustment ``C`` (freight, handling, TC/RC, etc.)."""

    adjustment_id: str
    kind: PhysicalElementKind = PhysicalElementKind.FREIGHT_CHARGE
    lump_sum: Decimal | None = None
    lump_sum_key: str | None = None
    per_unit_rate: Decimal | None = None
    per_unit_rate_key: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "adjustment_id", _text(self.adjustment_id, "adjustment_id"))
        k = self.kind if isinstance(self.kind, PhysicalElementKind) else PhysicalElementKind(str(self.kind))
        object.__setattr__(self, "kind", k)
        if self.lump_sum is not None:
            object.__setattr__(self, "lump_sum", _exact_decimal(self.lump_sum, "lump_sum"))
        if self.lump_sum_key is not None:
            object.__setattr__(self, "lump_sum_key", _text(self.lump_sum_key, "lump_sum_key"))
        if self.per_unit_rate is not None:
            object.__setattr__(self, "per_unit_rate", _exact_decimal(self.per_unit_rate, "per_unit_rate"))
        if self.per_unit_rate_key is not None:
            object.__setattr__(self, "per_unit_rate_key", _text(self.per_unit_rate_key, "per_unit_rate_key"))
        if (
            self.lump_sum is None
            and self.lump_sum_key is None
            and self.per_unit_rate is None
            and self.per_unit_rate_key is None
        ):
            raise ValueError(f"PhysicalAdjustmentSpec {self.adjustment_id!r} requires a lump_sum or per_unit_rate")

    def resolve_amount(self, quantity: Decimal, context: Any) -> tuple[Decimal | None, tuple[str, ...]]:
        missing: list[str] = []
        total = Decimal("0")
        if self.lump_sum is not None or self.lump_sum_key is not None:
            ls, ok_ls = resolve_linear_input(context, self.lump_sum_key, static_value=self.lump_sum, is_parameter=True)
            if not ok_ls or ls is None:
                missing.append(self.lump_sum_key or f"{self.adjustment_id}:lump_sum")
            else:
                total += ls
        if self.per_unit_rate is not None or self.per_unit_rate_key is not None:
            rt, ok_rt = resolve_linear_input(
                context, self.per_unit_rate_key, static_value=self.per_unit_rate, is_parameter=True
            )
            if not ok_rt or rt is None:
                missing.append(self.per_unit_rate_key or f"{self.adjustment_id}:per_unit_rate")
            else:
                total += quantity * rt
        if missing:
            return None, tuple(missing)
        return total, ()


@dataclass(frozen=True, slots=True, kw_only=True)
class PhysicalPayoffElement:
    """Single typed economic element produced by a physical commodity payoff."""

    element_id: str
    kind: PhysicalElementKind
    description: str = ""
    cash_amount: Decimal | None = None
    currency: str | None = None
    quantity: Decimal | None = None
    quantity_unit: str | None = None
    commodity_reference: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "element_id", _text(self.element_id, "element_id"))
        k = self.kind if isinstance(self.kind, PhysicalElementKind) else PhysicalElementKind(str(self.kind))
        object.__setattr__(self, "kind", k)
        if self.cash_amount is not None:
            object.__setattr__(self, "cash_amount", _exact_decimal(self.cash_amount, "cash_amount"))
        if self.currency is not None:
            object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        if self.quantity is not None:
            object.__setattr__(self, "quantity", _exact_decimal(self.quantity, "quantity"))
        if self.metadata:
            object.__setattr__(self, "metadata", MappingProxyType(dict(self.metadata)))


@dataclass(frozen=True, slots=True, kw_only=True)
class PhysicalPayoffOutcome:
    """Complete multi-element physical settlement outcome preserving both commodity and cash movements."""

    side: PhysicalSide
    commodity_reference: str
    quantity: Decimal  # Unsigned settled/accepted quantity
    quantity_unit: str
    unit_price: Decimal | None
    price_unit: str | None
    invoice_value: Decimal  # Gross contractual invoice amount V = Q * P_adj + C (buyer owes seller)
    party_cash_flow: Decimal  # Signed from reporting party's perspective (-V for buyer, +V for seller)
    party_physical_quantity: Decimal  # Signed from reporting party's perspective (+Q for buyer, -Q for seller)
    currency: str
    elements: tuple[PhysicalPayoffElement, ...]
    residual_obligations: tuple[PhysicalPayoffElement, ...] = ()
    diagnostics: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class BasePhysicalPayoff(NonLinearPayoff):
    """Common immutable base for physical commodity payoffs (Section 18).

    Emits a ``PayoffOutcomeType.COMPOSITE`` :class:`PayoffResult` with ``value=None`` and
    separate physical-movement, cash-payment, adjustment, and residual-obligation components.
    Never collapses physical delivery and cash payment into one scalar, and never computes
    ``Q * (S - K)`` as the contractual purchase invoice.
    """

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.PHYSICAL,
            PayoffCapability.QUANTITY,
            PayoffCapability.COMPOSITE,
        }
    )

    commodity_reference: str
    quantity_unit: str
    currency: str
    side: PhysicalSide = PhysicalSide.BUYER
    price_unit: str | None = None
    quantity: Decimal | None = None
    quantity_key: str | None = None
    adjustments: tuple[PhysicalAdjustmentSpec, ...] = ()
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "commodity_reference", _text(self.commodity_reference, "commodity_reference"))
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        s = self.side if isinstance(self.side, PhysicalSide) else PhysicalSide(str(self.side))
        object.__setattr__(self, "side", s)
        if self.price_unit is not None:
            object.__setattr__(self, "price_unit", _text(self.price_unit, "price_unit"))
        if self.quantity is not None:
            q = _exact_decimal(self.quantity, "quantity")
            if q < Decimal("0"):
                raise ValueError(f"quantity must be >= 0 (got {q})")
            object.__setattr__(self, "quantity", q)
        if self.quantity_key is not None:
            object.__setattr__(self, "quantity_key", _text(self.quantity_key, "quantity_key"))
        adjs = tuple(self.adjustments)
        for a in adjs:
            if not isinstance(a, PhysicalAdjustmentSpec):
                raise TypeError("All adjustments must be PhysicalAdjustmentSpec instances")
        object.__setattr__(self, "adjustments", adjs)

    def _resolve_quantity(self, context: Any) -> tuple[Decimal | None, tuple[str, ...]]:
        if self.quantity is None and self.quantity_key is None:
            return None, ("quantity",)
        q, ok = resolve_linear_input(context, self.quantity_key, static_value=self.quantity)
        if not ok or q is None:
            return None, (self.quantity_key or "quantity",)
        if q < Decimal("0"):
            raise ValueError(f"Resolved physical quantity cannot be negative (got {q})")
        return q, ()

    def _resolve_unit_price(self, context: Any) -> tuple[Decimal | None, tuple[str, ...], tuple[str, ...]]:
        """Subclasses resolve ``(unit_price, missing_keys, diagnostics)``."""
        raise NotImplementedError

    def _resolve_adjustments(
        self, quantity: Decimal, context: Any
    ) -> tuple[Decimal, list[PhysicalPayoffElement], list[str]]:
        adj_total = Decimal("0")
        elements: list[PhysicalPayoffElement] = []
        missing: list[str] = []
        for adj in self.adjustments:
            amt, miss = adj.resolve_amount(quantity, context)
            if miss or amt is None:
                missing.extend(miss)
                continue
            adj_total += amt
            elements.append(
                PhysicalPayoffElement(
                    element_id=f"{self.payoff_id}:adj:{adj.adjustment_id}",
                    kind=adj.kind,
                    description=adj.description or adj.adjustment_id,
                    cash_amount=amt * self.side.cash_sign,
                    currency=self.currency,
                )
            )
        return adj_total, elements, missing

    def evaluate_physical(self, context: Any) -> PhysicalPayoffOutcome | None:
        """Return structured :class:`PhysicalPayoffOutcome`, or ``None`` if inputs are unresolved."""
        qty, q_miss = self._resolve_quantity(context)
        price, p_miss, p_diags = self._resolve_unit_price(context)
        if q_miss or p_miss or qty is None or price is None:
            return None
        adj_total, adj_elems, a_miss = self._resolve_adjustments(qty, context)
        if a_miss:
            return None

        invoice_val = apply_rounding(qty * price + adj_total, self.rounding, unit=self.currency)
        party_cash = invoice_val * self.side.cash_sign
        party_phys = qty * self.side.physical_sign

        phys_elem = PhysicalPayoffElement(
            element_id=f"{self.payoff_id}:commodity",
            kind=PhysicalElementKind.COMMODITY_DELIVERY,
            description=f"{'Receive' if self.side is PhysicalSide.BUYER else 'Deliver'} {self.commodity_reference}",
            quantity=party_phys,
            quantity_unit=self.quantity_unit,
            commodity_reference=self.commodity_reference,
        )
        cash_elem = PhysicalPayoffElement(
            element_id=f"{self.payoff_id}:cash_invoice",
            kind=PhysicalElementKind.CASH_PAYMENT,
            description="Contractual invoice payment",
            cash_amount=party_cash,
            currency=self.currency,
        )
        return PhysicalPayoffOutcome(
            side=self.side,
            commodity_reference=self.commodity_reference,
            quantity=qty,
            quantity_unit=self.quantity_unit,
            unit_price=price,
            price_unit=self.price_unit or f"{self.currency}/{self.quantity_unit}",
            invoice_value=invoice_val,
            party_cash_flow=party_cash,
            party_physical_quantity=party_phys,
            currency=self.currency,
            elements=(phys_elem, cash_elem, *adj_elems),
            diagnostics=p_diags,
        )

    def _outcome_to_payoff_result(self, outcome: PhysicalPayoffOutcome, eval_mode: Any) -> PayoffResult:
        comps: list[PayoffResult] = []
        for elem in outcome.elements:
            if elem.kind in (PhysicalElementKind.COMMODITY_DELIVERY, PhysicalElementKind.QUANTITY_ADJUSTMENT):
                comps.append(
                    PayoffResult(
                        payoff_id=elem.element_id,
                        status=EvaluationStatus.COMPLETE,
                        outcome_type=PayoffOutcomeType.QUANTITY,
                        mode=eval_mode,
                        value=None,
                        quantity=elem.quantity,
                        unit=elem.quantity_unit,
                        currency=self.currency,
                        diagnostics=(
                            f"element_kind={elem.kind.value}",
                            f"commodity={elem.commodity_reference or self.commodity_reference}",
                        ),
                    )
                )
            elif elem.kind is PhysicalElementKind.ENTITLEMENT_TRANSFER:
                comps.append(
                    PayoffResult(
                        payoff_id=elem.element_id,
                        status=EvaluationStatus.COMPLETE,
                        outcome_type=PayoffOutcomeType.ENTITLEMENT,
                        mode=eval_mode,
                        value=None,
                        quantity=elem.quantity,
                        unit=elem.quantity_unit,
                        currency=self.currency,
                        diagnostics=(f"element_kind={elem.kind.value}",),
                    )
                )
            elif elem.kind is PhysicalElementKind.SERVICE_DELIVERY:
                comps.append(
                    PayoffResult(
                        payoff_id=elem.element_id,
                        status=EvaluationStatus.COMPLETE,
                        outcome_type=PayoffOutcomeType.SERVICE,
                        mode=eval_mode,
                        value=None,
                        quantity=elem.quantity,
                        unit=elem.quantity_unit,
                        currency=self.currency,
                        diagnostics=(f"element_kind={elem.kind.value}",),
                    )
                )
            else:
                comps.append(
                    PayoffResult(
                        payoff_id=elem.element_id,
                        status=EvaluationStatus.COMPLETE,
                        outcome_type=PayoffOutcomeType.CASH,
                        mode=eval_mode,
                        value=elem.cash_amount,
                        currency=elem.currency or self.currency,
                        unit=elem.currency or self.currency,
                        diagnostics=(f"element_kind={elem.kind.value}",),
                    )
                )

        for res_obl in outcome.residual_obligations:
            comps.append(
                PayoffResult(
                    payoff_id=res_obl.element_id,
                    status=EvaluationStatus.PARTIAL,
                    outcome_type=PayoffOutcomeType.QUANTITY
                    if res_obl.quantity is not None
                    else PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=res_obl.cash_amount,
                    quantity=res_obl.quantity,
                    unit=res_obl.quantity_unit or res_obl.currency,
                    currency=res_obl.currency or self.currency,
                    diagnostics=(f"element_kind={res_obl.kind.value}", "residual=True"),
                )
            )

        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.COMPOSITE,
            mode=eval_mode,
            value=None,  # Deliberately None: physical + cash movements must not collapse into 1 scalar!
            quantity=outcome.party_physical_quantity,
            unit=outcome.quantity_unit,
            currency=outcome.currency,
            component_results=tuple(comps),
            diagnostics=(
                f"side={outcome.side.value}",
                f"invoice_value={format(outcome.invoice_value.normalize(), 'f')}",
                f"party_cash_flow={format(outcome.party_cash_flow.normalize(), 'f')}",
                f"party_physical_quantity={format(outcome.party_physical_quantity.normalize(), 'f')}",
                *outcome.diagnostics,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        qty, q_miss = self._resolve_quantity(context)
        price, p_miss, _ = self._resolve_unit_price(context)
        a_miss: list[str] = []
        if qty is not None:
            _, _, a_miss = self._resolve_adjustments(qty, context)
        missing = tuple(dict.fromkeys((*q_miss, *p_miss, *a_miss)))
        if missing:
            has_some = (qty is not None) or (price is not None)
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if has_some else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.COMPOSITE,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=missing,
            )

        outcome = self.evaluate_physical(context)
        assert outcome is not None
        return self._outcome_to_payoff_result(outcome, eval_mode)
