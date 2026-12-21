"""Distinct non-monetary make-up entitlements, utilisation credits/reimbursements, and entitlement expiry (Section 8.4)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ...specifications.identifiers import _text
from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference

__all__ = (
    "MakeUpEntitlementStatus",
    "MakeUpEntitlement",
    "MakeUpUtilisationResult",
    "utilise_make_up_entitlement",
    "expire_make_up_entitlement",
)


class MakeUpEntitlementStatus(StrEnum):
    """Lifecycle status of a non-monetary take-or-pay / ship-or-pay make-up entitlement."""

    ACTIVE = "active"
    PARTIALLY_UTILISED = "partially_utilised"
    EXHAUSTED = "exhausted"
    EXPIRED = "expired"


@dataclass(frozen=True, slots=True, kw_only=True)
class MakeUpEntitlement:
    """Distinct non-monetary make-up right arising from a shortfall payment.

    Remains a non-monetary volume/capacity entitlement until utilised to generate a future credit or
    reimbursement cashflow, or until it expires unused.
    """

    entitlement_id: str
    instrument_id: InstrumentId
    source_shortfall_cashflow_id: CashFlowId
    holder: PartyReference
    obligor: PartyReference
    currency: CurrencyCode
    granted_quantity: Decimal
    utilised_quantity: Decimal = Decimal("0")
    credit_price_per_unit: Decimal
    granted_on: date
    expires_on: date | None = None
    status: MakeUpEntitlementStatus = MakeUpEntitlementStatus.ACTIVE
    unit: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "entitlement_id", _text(self.entitlement_id, "entitlement_id"))
        object.__setattr__(
            self,
            "instrument_id",
            self.instrument_id if isinstance(self.instrument_id, InstrumentId) else InstrumentId(str(self.instrument_id)),
        )
        object.__setattr__(
            self,
            "source_shortfall_cashflow_id",
            self.source_shortfall_cashflow_id
            if isinstance(self.source_shortfall_cashflow_id, CashFlowId)
            else CashFlowId(str(self.source_shortfall_cashflow_id)),
        )
        object.__setattr__(self, "currency", CurrencyCode(str(self.currency)))
        gq = _exact_decimal(self.granted_quantity, "granted_quantity")
        uq = _exact_decimal(self.utilised_quantity, "utilised_quantity")
        cp = _exact_decimal(self.credit_price_per_unit, "credit_price_per_unit")
        if gq <= Decimal("0"):
            raise ValueError(f"granted_quantity must be > 0 (got {gq})")
        if uq < Decimal("0") or uq > gq:
            raise ValueError(f"utilised_quantity ({uq}) must lie in [0, {gq}]")
        if cp < Decimal("0"):
            raise ValueError(f"credit_price_per_unit must be >= 0 (got {cp})")
        if type(self.granted_on) is not date:
            raise TypeError("granted_on must be a datetime.date")
        if self.expires_on is not None:
            if type(self.expires_on) is not date:
                raise TypeError("expires_on must be a datetime.date or None")
            if self.expires_on < self.granted_on:
                raise ValueError("expires_on cannot precede granted_on")
        st = (
            self.status
            if isinstance(self.status, MakeUpEntitlementStatus)
            else MakeUpEntitlementStatus(str(self.status))
        )
        object.__setattr__(self, "granted_quantity", gq)
        object.__setattr__(self, "utilised_quantity", uq)
        object.__setattr__(self, "credit_price_per_unit", cp)
        object.__setattr__(self, "status", st)

    @property
    def remaining_quantity(self) -> Decimal:
        if self.status is MakeUpEntitlementStatus.EXPIRED:
            return Decimal("0")
        return self.granted_quantity - self.utilised_quantity

    def is_expired_as_of(self, evaluation_date: date) -> bool:
        if self.status is MakeUpEntitlementStatus.EXPIRED:
            return True
        return self.expires_on is not None and evaluation_date > self.expires_on


@dataclass(frozen=True, slots=True, kw_only=True)
class MakeUpUtilisationResult:
    """Updated entitlement state alongside the generated credit/reimbursement :class:`CashFlow`."""

    updated_entitlement: MakeUpEntitlement
    utilised_quantity: Decimal
    credit_cashflow: CashFlow


def utilise_make_up_entitlement(
    entitlement: MakeUpEntitlement,
    *,
    cashflow_id: CashFlowId | str,
    utilisation_date: date,
    utilisation_quantity: Decimal,
    payment_date: date | None,
    override_credit_price: Decimal | None = None,
    perspective_party: PartyReference | str | None = None,
    leg_id: LegId | str | None = None,
    obligation_id: ObligationId | str | None = None,
    precision_policy: AmountPrecisionPolicy | None = None,
    provenance: AmountProvenance | None = None,
    metadata: CashFlowMetadata | None = None,
) -> MakeUpUtilisationResult:
    """Exercise all or part of an active :class:`MakeUpEntitlement` to generate a credit/reimbursement cashflow."""
    if not isinstance(entitlement, MakeUpEntitlement):
        raise TypeError("entitlement must be a MakeUpEntitlement")
    if entitlement.is_expired_as_of(utilisation_date):
        raise ValueError(
            f"MakeUpEntitlement {entitlement.entitlement_id!r} expired on {entitlement.expires_on} "
            f"and cannot be utilised on {utilisation_date}"
        )
    qty = _exact_decimal(utilisation_quantity, "utilisation_quantity")
    if qty <= Decimal("0"):
        raise ValueError(f"utilisation_quantity must be > 0 (got {qty})")
    if qty > entitlement.remaining_quantity:
        raise ValueError(
            f"utilisation_quantity ({qty}) exceeds remaining make-up entitlement ({entitlement.remaining_quantity})"
        )

    price = (
        _exact_decimal(override_credit_price, "override_credit_price")
        if override_credit_price is not None
        else entitlement.credit_price_per_unit
    )
    credit_amount = qty * price
    new_utilised = entitlement.utilised_quantity + qty
    new_status = (
        MakeUpEntitlementStatus.EXHAUSTED
        if new_utilised == entitlement.granted_quantity
        else MakeUpEntitlementStatus.PARTIALLY_UTILISED
    )
    updated = replace(entitlement, utilised_quantity=new_utilised, status=new_status)

    base_meta = metadata or CashFlowMetadata()
    meta = replace(
        base_meta,
        attributes={
            **dict(base_meta.attributes),
            "make_up_entitlement_id": entitlement.entitlement_id,
            "source_shortfall_cashflow_id": str(entitlement.source_shortfall_cashflow_id),
            "utilised_make_up_quantity": str(qty),
        },
    )
    # Obligor (seller/carrier) credits or reimburses holder (buyer/shipper)
    cf = build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=cashflow_id,
            instrument_id=entitlement.instrument_id,
            currency=entitlement.currency,
            payer=entitlement.obligor,
            receiver=entitlement.holder,
            payment_date=payment_date,
            determination_date=utilisation_date,
            fixed_amount=credit_amount,
            cashflow_type=CashFlowType.MAKE_UP,
            economic_purpose=EconomicPurpose.REFUND_OR_CORRECTION,
            leg_id=leg_id,
            obligation_id=obligation_id,
            precision_policy=precision_policy,
            provenance=provenance,
            metadata=meta,
        ),
        perspective_party=perspective_party if perspective_party is not None else entitlement.holder,
    )
    return MakeUpUtilisationResult(
        updated_entitlement=updated,
        utilised_quantity=qty,
        credit_cashflow=cf,
    )


def expire_make_up_entitlement(
    entitlement: MakeUpEntitlement,
    *,
    as_of_date: date,
) -> tuple[MakeUpEntitlement, Decimal]:
    """Expire an unused make-up entitlement past its expiry date, returning ``(expired_entitlement, forfeited_qty)``."""
    if not isinstance(entitlement, MakeUpEntitlement):
        raise TypeError("entitlement must be a MakeUpEntitlement")
    if entitlement.status is MakeUpEntitlementStatus.EXPIRED:
        return (entitlement, Decimal("0"))
    if entitlement.expires_on is not None and as_of_date <= entitlement.expires_on:
        raise ValueError(
            f"MakeUpEntitlement {entitlement.entitlement_id!r} does not expire until after {entitlement.expires_on}"
        )
    forfeited = entitlement.remaining_quantity
    return (replace(entitlement, status=MakeUpEntitlementStatus.EXPIRED), forfeited)
