"""Carbon allowance, carbon offset, forward delivery, and permanence guarantee cashflows.

Registry actions (issuance, transfer, retirement, surrender) are modelled as distinct non-monetary
:class:`RegistryObligationRecord` instances and never automatically treated as monetary cashflows.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...payoffs.base import PayoffProtocol
from ...payoffs.context import PayoffContext
from ...specifications.identifiers import _text
from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from ..resolution import build_payoff_context_from_inputs, resolve_payoff_result_to_cashflow

__all__ = (
    "RegistryActionKind",
    "RegistryObligationRecord",
    "CarbonInstrumentKind",
    "AllowancePaymentSpec",
    "AllowancePaymentResult",
    "build_allowance_payment",
)


class RegistryActionKind(StrEnum):
    """Non-monetary environmental registry obligation action (never treated as cash)."""

    ISSUANCE = "issuance"
    TRANSFER = "transfer"
    RETIREMENT = "retirement"
    SURRENDER = "surrender"


@dataclass(frozen=True, slots=True, kw_only=True)
class RegistryObligationRecord:
    """Distinct non-monetary environmental registry obligation (issuance, transfer, retirement, surrender)."""

    obligation_id: ObligationId
    action: RegistryActionKind
    instrument_kind: str
    quantity: Decimal
    unit: str = "tCO2e"
    registry_name: str | None = None
    from_account: str | None = None
    to_account: str | None = None
    vintage: str | None = None
    due_date: date | None = None
    is_non_monetary: bool = field(default=True, init=False)

    def __post_init__(self) -> None:
        oid = (
            self.obligation_id
            if isinstance(self.obligation_id, ObligationId)
            else ObligationId(str(self.obligation_id))
        )
        act = self.action if isinstance(self.action, RegistryActionKind) else RegistryActionKind(str(self.action))
        q = _exact_decimal(self.quantity, "quantity")
        if q <= Decimal("0"):
            raise ValueError(f"RegistryObligationRecord.quantity must be > 0 (got {q})")
        object.__setattr__(self, "obligation_id", oid)
        object.__setattr__(self, "action", act)
        object.__setattr__(self, "instrument_kind", _text(self.instrument_kind, "instrument_kind"))
        object.__setattr__(self, "quantity", q)
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        for attr in ("registry_name", "from_account", "to_account", "vintage"):
            raw = getattr(self, attr)
            if raw is not None:
                object.__setattr__(self, attr, _text(str(raw), attr))
        if self.due_date is not None and type(self.due_date) is not date:
            raise TypeError("due_date must be a datetime.date or None")


class CarbonInstrumentKind(StrEnum):
    """Carbon market contract or instrument classification."""

    CARBON_ALLOWANCE = "carbon_allowance"
    CARBON_OFFSET = "carbon_offset"
    FORWARD_ALLOWANCE = "forward_allowance"
    FORWARD_OFFSET = "forward_offset"
    PERMANENCE_GUARANTEE = "permanence_guarantee"


@dataclass(frozen=True, slots=True, kw_only=True)
class AllowancePaymentSpec:
    """Monetary payment for carbon allowances, carbon offsets, forward deliveries, or permanence guarantees."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    buyer: PartyReference
    seller: PartyReference
    payment_date: date | None
    instrument_kind: CarbonInstrumentKind = CarbonInstrumentKind.CARBON_ALLOWANCE
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    fixed_amount: Decimal | None = None
    payoff: PayoffProtocol | None = None
    registry_action: RegistryActionKind | None = RegistryActionKind.TRANSFER
    registry_name: str | None = None
    vintage: str | None = None
    registry_due_date: date | None = None
    registry_obligation_id: ObligationId | str | None = None
    determination_date: date | None = None
    leg_id: LegId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        ik = (
            self.instrument_kind
            if isinstance(self.instrument_kind, CarbonInstrumentKind)
            else CarbonInstrumentKind(str(self.instrument_kind))
        )
        object.__setattr__(self, "instrument_kind", ik)
        if self.registry_action is not None and not isinstance(self.registry_action, RegistryActionKind):
            object.__setattr__(self, "registry_action", RegistryActionKind(str(self.registry_action)))
        if self.quantity is not None:
            q = _exact_decimal(self.quantity, "quantity")
            if q < Decimal("0"):
                raise ValueError("quantity must be >= 0")
            object.__setattr__(self, "quantity", q)
        if self.unit_price is not None:
            object.__setattr__(self, "unit_price", _exact_decimal(self.unit_price, "unit_price"))
        if self.fixed_amount is not None:
            object.__setattr__(self, "fixed_amount", _exact_decimal(self.fixed_amount, "fixed_amount"))
        modes = sum(
            (
                self.fixed_amount is not None,
                self.quantity is not None and self.unit_price is not None,
                self.payoff is not None,
            )
        )
        if modes != 1:
            raise ValueError("AllowancePaymentSpec requires exactly one of fixed_amount, (quantity & unit_price), or payoff")


@dataclass(frozen=True, slots=True, kw_only=True)
class AllowancePaymentResult:
    """Separates the monetary carbon payment ``CashFlow`` from any non-monetary ``RegistryObligationRecord``."""

    cashflow: CashFlow
    registry_obligation: RegistryObligationRecord | None = None


def build_allowance_payment(
    spec: AllowancePaymentSpec,
    *,
    payoff_context: PayoffContext | None = None,
    observations: Mapping[str, Any] | None = None,
    perspective_party: PartyReference | str | None = None,
) -> AllowancePaymentResult:
    """Build monetary carbon allowance/offset payment alongside a distinct non-monetary registry obligation."""
    if not isinstance(spec, AllowancePaymentSpec):
        raise TypeError(f"Expected AllowancePaymentSpec, got {type(spec).__name__}")
    persp = perspective_party if perspective_party is not None else spec.buyer

    reg_obl: RegistryObligationRecord | None = None
    if spec.registry_action is not None and spec.quantity is not None and spec.quantity > Decimal("0"):
        reg_obl = RegistryObligationRecord(
            obligation_id=ObligationId(str(spec.registry_obligation_id or f"REG-{spec.cashflow_id}")),
            action=spec.registry_action,
            instrument_kind=spec.instrument_kind.value,
            quantity=spec.quantity,
            unit="tCO2e",
            registry_name=spec.registry_name,
            vintage=spec.vintage,
            due_date=spec.registry_due_date or spec.payment_date,
        )

    attrs = dict(spec.metadata.attributes)
    attrs["carbon_instrument_kind"] = spec.instrument_kind.value
    if spec.vintage is not None:
        attrs["vintage"] = spec.vintage
    if reg_obl is not None:
        attrs["registry_obligation_id"] = str(reg_obl.obligation_id)
        attrs["registry_action"] = reg_obl.action.value
    meta = replace(spec.metadata, attributes=attrs)

    cf_type = (
        CashFlowType.FEE
        if spec.instrument_kind is CarbonInstrumentKind.PERMANENCE_GUARANTEE
        else CashFlowType.ALLOWANCE_PAYMENT
    )
    ep = (
        EconomicPurpose.SERVICE_CHARGE
        if spec.instrument_kind is CarbonInstrumentKind.PERMANENCE_GUARANTEE
        else EconomicPurpose.PURCHASE_CONSIDERATION
    )

    if spec.payoff is not None:
        ctx = payoff_context if payoff_context is not None else build_payoff_context_from_inputs(observations=observations)
        res = spec.payoff.evaluate(ctx)
        cf = resolve_payoff_result_to_cashflow(
            res,
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            cashflow_type=cf_type,
            currency=spec.currency,
            payment_date=spec.payment_date,
            nominal_payer=spec.buyer,
            nominal_receiver=spec.seller,
            perspective_party=persp,
            determination_date=spec.determination_date,
            leg_id=spec.leg_id,
            obligation_id=reg_obl.obligation_id if reg_obl is not None else None,
            economic_purpose=ep,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
            known_inputs=observations,
        )
    else:
        cf = build_fixed_cashflow(
            FixedCashFlowSpec(
                cashflow_id=spec.cashflow_id,
                instrument_id=spec.instrument_id,
                currency=spec.currency,
                payer=spec.buyer,
                receiver=spec.seller,
                payment_date=spec.payment_date,
                determination_date=spec.determination_date,
                fixed_amount=spec.fixed_amount,
                fixed_price=spec.unit_price if spec.fixed_amount is None else None,
                quantity=spec.quantity if spec.fixed_amount is None else None,
                cashflow_type=cf_type,
                economic_purpose=ep,
                leg_id=spec.leg_id,
                obligation_id=reg_obl.obligation_id if reg_obl is not None else None,
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
                metadata=meta,
            ),
            perspective_party=persp,
        )

    return AllowancePaymentResult(cashflow=cf, registry_obligation=reg_obl)
