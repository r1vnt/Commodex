"""Volume-linked contractual cashflows dependent on measured, metered, or nominated quantities."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...payoffs.context import PayoffContext
from ...payoffs.linear.fixed import FixedPayoff
from ...payoffs.linear.floating import FloatingPayoff
from ...payoffs.linear.indexed import IndexComponentSpec, IndexedLinearPayoff
from ...specifications.identifiers import _text
from ..amounts import AmountPrecisionPolicy, AmountProvenance, UnresolvedAmount
from ..base import CashFlow
from ..enums import (
    CalculationStatus,
    CashFlowDirection,
    CashFlowStatus,
    CashFlowType,
    CustomCashFlowType,
    EconomicPurpose,
)
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference, PayoffReference
from ..resolution import build_payoff_context_from_inputs, resolve_payoff_result_to_cashflow
from ..status import CashFlowState

__all__ = (
    "VolumeBasis",
    "VolumeLinkedCashFlowSpec",
    "build_volume_linked_cashflow",
)


class VolumeBasis(StrEnum):
    """Contractual quantity basis driving a volume-linked payment."""

    CONTRACTED = "contracted"
    NOMINATED = "nominated"
    SCHEDULED = "scheduled"
    METERED = "metered"
    DELIVERED = "delivered"
    ACCEPTED = "accepted"


@dataclass(frozen=True, slots=True, kw_only=True)
class VolumeLinkedCashFlowSpec:
    """Payment dependent on an observed/nominated quantity multiplied by a fixed or indexed/floating price."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    payer: PartyReference
    receiver: PartyReference
    payment_date: date | None
    quantity_key: str
    volume_basis: VolumeBasis = VolumeBasis.METERED
    fixed_unit_price: Decimal | None = None
    price_reference_key: str | None = None
    price_multiplier: Decimal = Decimal("1")
    price_differential: Decimal = Decimal("0")
    min_billable_quantity: Decimal | None = None
    max_billable_quantity: Decimal | None = None
    cashflow_type: CashFlowType | CustomCashFlowType = CashFlowType.DELIVERY_PAYMENT
    economic_purpose: EconomicPurpose | None = EconomicPurpose.PURCHASE_CONSIDERATION
    determination_date: date | None = None
    accrual_start: date | None = None
    accrual_end: date | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        object.__setattr__(self, "quantity_key", _text(self.quantity_key, "quantity_key"))
        vb = self.volume_basis if isinstance(self.volume_basis, VolumeBasis) else VolumeBasis(str(self.volume_basis))
        object.__setattr__(self, "volume_basis", vb)
        if (self.fixed_unit_price is None) == (self.price_reference_key is None):
            raise ValueError("VolumeLinkedCashFlowSpec requires exactly one of fixed_unit_price or price_reference_key")
        if self.fixed_unit_price is not None:
            object.__setattr__(self, "fixed_unit_price", _exact_decimal(self.fixed_unit_price, "fixed_unit_price"))
        if self.price_reference_key is not None:
            object.__setattr__(self, "price_reference_key", _text(self.price_reference_key, "price_reference_key"))
        object.__setattr__(self, "price_multiplier", _exact_decimal(self.price_multiplier, "price_multiplier"))
        object.__setattr__(self, "price_differential", _exact_decimal(self.price_differential, "price_differential"))
        if self.min_billable_quantity is not None:
            mn = _exact_decimal(self.min_billable_quantity, "min_billable_quantity")
            if mn < Decimal("0"):
                raise ValueError("min_billable_quantity must be >= 0")
            object.__setattr__(self, "min_billable_quantity", mn)
        if self.max_billable_quantity is not None:
            mx = _exact_decimal(self.max_billable_quantity, "max_billable_quantity")
            if mx < Decimal("0"):
                raise ValueError("max_billable_quantity must be >= 0")
            object.__setattr__(self, "max_billable_quantity", mx)
        if (
            self.min_billable_quantity is not None
            and self.max_billable_quantity is not None
            and self.max_billable_quantity < self.min_billable_quantity
        ):
            raise ValueError("max_billable_quantity cannot be less than min_billable_quantity")


def build_volume_linked_cashflow(
    spec: VolumeLinkedCashFlowSpec,
    *,
    observations: Mapping[str, Any] | None = None,
    payoff_context: PayoffContext | None = None,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Evaluate a volume-linked cashflow via ``payoffs/`` (missing volume stays unresolved, never zero)."""
    if not isinstance(spec, VolumeLinkedCashFlowSpec):
        raise TypeError(f"Expected VolumeLinkedCashFlowSpec, got {type(spec).__name__}")
    ccy = CurrencyCode(str(spec.currency))
    obs = dict(observations or {})
    meta_attrs = dict(spec.metadata.attributes)
    meta_attrs["volume_basis"] = spec.volume_basis.value
    meta = replace(spec.metadata, attributes=meta_attrs)

    raw_qty = obs.get(spec.quantity_key)
    if raw_qty is None and payoff_context is not None and payoff_context.contractual_parameters is not None:
        raw_qty = payoff_context.contractual_parameters.values.get(spec.quantity_key)

    if raw_qty is None:
        persp = perspective_party if perspective_party is not None else spec.payer
        persp_id = persp.party_id if isinstance(persp, PartyReference) else str(persp)
        nom_dir = CashFlowDirection.PAY if persp_id == spec.payer.party_id else CashFlowDirection.RECEIVE
        return CashFlow(
            cashflow_id=CashFlowId(str(spec.cashflow_id)),
            instrument_id=InstrumentId(str(spec.instrument_id)),
            cashflow_type=spec.cashflow_type,
            amount=UnresolvedAmount(
                currency=ccy,
                unresolved_reason=f"missing_{spec.volume_basis.value}_quantity",
                outstanding_inputs=(spec.quantity_key,),
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
            ),
            currency=ccy,
            direction=nom_dir,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            accrual_start=spec.accrual_start,
            accrual_end=spec.accrual_end,
            payer=spec.payer,
            receiver=spec.receiver,
            leg_id=LegId(str(spec.leg_id)) if spec.leg_id is not None else None,
            obligation_id=ObligationId(str(spec.obligation_id)) if spec.obligation_id is not None else None,
            economic_purpose=spec.economic_purpose,
            status=CashFlowStatus.UNRESOLVED,
            state=CashFlowState(calculation_status=CalculationStatus.UNRESOLVED),
            metadata=meta,
        )

    billable_qty = _exact_decimal(raw_qty, spec.quantity_key)
    if billable_qty < Decimal("0"):
        raise ValueError(f"Observed quantity {spec.quantity_key!r} must be >= 0 (got {billable_qty})")
    if spec.min_billable_quantity is not None and billable_qty < spec.min_billable_quantity:
        billable_qty = spec.min_billable_quantity
    if spec.max_billable_quantity is not None and billable_qty > spec.max_billable_quantity:
        billable_qty = spec.max_billable_quantity

    if spec.fixed_unit_price is not None:
        payoff = FixedPayoff(
            payoff_id=f"payoff:volume_fixed:{spec.cashflow_id}",
            amount=spec.fixed_unit_price,
            contract_multiplier=billable_qty,
            currency=str(ccy),
        )
        result = payoff.evaluate()
        formula = "C = P_fixed * Q_observed"
        ref = PayoffReference(payoff_id=str(payoff.payoff_id), payoff_type="volume_fixed", currency=str(ccy))
    else:
        assert spec.price_reference_key is not None
        if spec.price_multiplier != Decimal("1") or spec.price_differential != Decimal("0"):
            payoff = IndexedLinearPayoff(
                payoff_id=f"payoff:volume_indexed:{spec.cashflow_id}",
                components=(IndexComponentSpec(index_key=spec.price_reference_key, weight=spec.price_multiplier),),
                quantity=billable_qty,
                spread=spec.price_differential,
                strike_price=Decimal("0"),
                currency=str(ccy),
            )
            formula = "C = Q_observed * (a * I + b)"
        else:
            payoff = FloatingPayoff(
                payoff_id=f"payoff:volume_floating:{spec.cashflow_id}",
                reference_price_key=spec.price_reference_key,
                quantity=billable_qty,
                currency=str(ccy),
            )
            formula = "C = Q_observed * S"
        ctx = payoff_context if payoff_context is not None else build_payoff_context_from_inputs(observations=obs)
        result = payoff.evaluate(ctx)
        ref = PayoffReference(payoff_id=str(payoff.payoff_id), payoff_type="volume_linked", currency=str(ccy))

    known = {**obs, "billable_quantity": billable_qty, "volume_basis": spec.volume_basis.value}
    return resolve_payoff_result_to_cashflow(
        result,
        cashflow_id=spec.cashflow_id,
        instrument_id=spec.instrument_id,
        cashflow_type=spec.cashflow_type,
        currency=ccy,
        payment_date=spec.payment_date,
        nominal_payer=spec.payer,
        nominal_receiver=spec.receiver,
        perspective_party=perspective_party,
        payoff_reference=ref,
        formula=formula,
        determination_date=spec.determination_date,
        accrual_start=spec.accrual_start,
        accrual_end=spec.accrual_end,
        leg_id=spec.leg_id,
        obligation_id=spec.obligation_id,
        economic_purpose=spec.economic_purpose,
        precision_policy=spec.precision_policy,
        provenance=spec.provenance,
        metadata=meta,
        known_inputs=known,
    )
