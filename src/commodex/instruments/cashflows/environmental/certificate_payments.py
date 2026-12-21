"""Renewable energy certificate, GO, fuel credit, biomethane certificate, and attribute premium cashflows."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...specifications.identifiers import _text
from ..amounts import AmountPrecisionPolicy, AmountProvenance, UnresolvedAmount
from ..base import CashFlow
from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ..enums import CalculationStatus, CashFlowDirection, CashFlowStatus, CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from ..status import CashFlowState
from .allowance_payments import RegistryActionKind, RegistryObligationRecord

__all__ = (
    "EnvironmentalCertificateKind",
    "CertificatePaymentSpec",
    "CertificatePaymentResult",
    "build_certificate_payment",
)


class EnvironmentalCertificateKind(StrEnum):
    """Renewable energy certificate and environmental attribute categories."""

    RENEWABLE_ENERGY_CERTIFICATE = "renewable_energy_certificate"
    GUARANTEE_OF_ORIGIN = "guarantee_of_origin"
    RENEWABLE_FUEL_CREDIT = "renewable_fuel_credit"
    BIOMETHANE_CERTIFICATE = "biomethane_certificate"
    PRODUCTION_LINKED_CERTIFICATE = "production_linked_certificate"
    ENVIRONMENTAL_ATTRIBUTE_PREMIUM = "environmental_attribute_premium"


@dataclass(frozen=True, slots=True, kw_only=True)
class CertificatePaymentSpec:
    """Monetary payment for RECs, GOs, fuel/biomethane credits, production-linked certificates, or green premiums."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    buyer: PartyReference
    seller: PartyReference
    payment_date: date | None
    certificate_kind: EnvironmentalCertificateKind
    unit_price: Decimal
    quantity: Decimal | None = None
    production_quantity_key: str | None = None
    certificates_per_production_unit: Decimal = Decimal("1")
    registry_action: RegistryActionKind | None = RegistryActionKind.TRANSFER
    registry_name: str | None = None
    certificate_unit: str = "MWh"
    vintage: str | None = None
    registry_obligation_id: ObligationId | str | None = None
    determination_date: date | None = None
    leg_id: LegId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        ck = (
            self.certificate_kind
            if isinstance(self.certificate_kind, EnvironmentalCertificateKind)
            else EnvironmentalCertificateKind(str(self.certificate_kind))
        )
        object.__setattr__(self, "certificate_kind", ck)
        object.__setattr__(self, "unit_price", _exact_decimal(self.unit_price, "unit_price"))
        if (self.quantity is None) == (self.production_quantity_key is None):
            raise ValueError("CertificatePaymentSpec requires either quantity OR production_quantity_key")
        if self.quantity is not None:
            q = _exact_decimal(self.quantity, "quantity")
            if q < Decimal("0"):
                raise ValueError("quantity must be >= 0")
            object.__setattr__(self, "quantity", q)
        if self.production_quantity_key is not None:
            object.__setattr__(
                self, "production_quantity_key", _text(self.production_quantity_key, "production_quantity_key")
            )
        ratio = _exact_decimal(self.certificates_per_production_unit, "certificates_per_production_unit")
        if ratio <= Decimal("0"):
            raise ValueError("certificates_per_production_unit must be > 0")
        object.__setattr__(self, "certificates_per_production_unit", ratio)
        if self.registry_action is not None and not isinstance(self.registry_action, RegistryActionKind):
            object.__setattr__(self, "registry_action", RegistryActionKind(str(self.registry_action)))


@dataclass(frozen=True, slots=True, kw_only=True)
class CertificatePaymentResult:
    """Monetary certificate payment paired with a distinct non-monetary registry obligation (never merged)."""

    cashflow: CashFlow
    certificate_quantity: Decimal | None
    registry_obligation: RegistryObligationRecord | None = None


def build_certificate_payment(
    spec: CertificatePaymentSpec,
    *,
    observations: Mapping[str, Any] | None = None,
    perspective_party: PartyReference | str | None = None,
) -> CertificatePaymentResult:
    """Build monetary certificate payment while keeping transfer/retirement/surrender as a separate non-monetary record."""
    if not isinstance(spec, CertificatePaymentSpec):
        raise TypeError(f"Expected CertificatePaymentSpec, got {type(spec).__name__}")
    ccy = CurrencyCode(str(spec.currency))
    persp = perspective_party if perspective_party is not None else spec.buyer
    persp_id = persp.party_id if isinstance(persp, PartyReference) else str(persp)

    if spec.quantity is not None:
        cert_qty: Decimal | None = spec.quantity
    else:
        assert spec.production_quantity_key is not None
        raw_prod = (observations or {}).get(spec.production_quantity_key)
        if raw_prod is None:
            cert_qty = None
        else:
            prod = _exact_decimal(raw_prod, spec.production_quantity_key)
            if prod < Decimal("0"):
                raise ValueError("Observed production quantity must be >= 0")
            cert_qty = prod * spec.certificates_per_production_unit

    attrs = dict(spec.metadata.attributes)
    attrs["certificate_kind"] = spec.certificate_kind.value
    if spec.vintage is not None:
        attrs["vintage"] = spec.vintage
    meta = replace(spec.metadata, attributes=attrs)

    if cert_qty is None:
        assert spec.production_quantity_key is not None
        cf = CashFlow(
            cashflow_id=CashFlowId(str(spec.cashflow_id)),
            instrument_id=InstrumentId(str(spec.instrument_id)),
            cashflow_type=CashFlowType.CERTIFICATE_PAYMENT,
            amount=UnresolvedAmount(
                currency=ccy,
                unresolved_reason="missing_metered_renewable_production",
                outstanding_inputs=(spec.production_quantity_key,),
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
            ),
            currency=ccy,
            direction=CashFlowDirection.PAY if persp_id == spec.buyer.party_id else CashFlowDirection.RECEIVE,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            payer=spec.buyer,
            receiver=spec.seller,
            leg_id=LegId(str(spec.leg_id)) if spec.leg_id is not None else None,
            economic_purpose=EconomicPurpose.PURCHASE_CONSIDERATION,
            status=CashFlowStatus.UNRESOLVED,
            state=CashFlowState(calculation_status=CalculationStatus.UNRESOLVED),
            metadata=meta,
        )
        return CertificatePaymentResult(cashflow=cf, certificate_quantity=None, registry_obligation=None)

    reg_obl: RegistryObligationRecord | None = None
    if (
        spec.registry_action is not None
        and spec.certificate_kind is not EnvironmentalCertificateKind.ENVIRONMENTAL_ATTRIBUTE_PREMIUM
        and cert_qty > Decimal("0")
    ):
        reg_obl = RegistryObligationRecord(
            obligation_id=ObligationId(str(spec.registry_obligation_id or f"CERT-REG-{spec.cashflow_id}")),
            action=spec.registry_action,
            instrument_kind=spec.certificate_kind.value,
            quantity=cert_qty,
            unit=spec.certificate_unit,
            registry_name=spec.registry_name,
            vintage=spec.vintage,
            due_date=spec.payment_date,
        )
        meta = replace(
            meta,
            attributes={
                **dict(meta.attributes),
                "registry_obligation_id": str(reg_obl.obligation_id),
                "registry_action": reg_obl.action.value,
            },
        )

    cf = build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=ccy,
            payer=spec.buyer,
            receiver=spec.seller,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            fixed_price=spec.unit_price,
            quantity=cert_qty,
            cashflow_type=CashFlowType.CERTIFICATE_PAYMENT,
            economic_purpose=EconomicPurpose.PURCHASE_CONSIDERATION,
            leg_id=spec.leg_id,
            obligation_id=reg_obl.obligation_id if reg_obl is not None else None,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=persp,
    )
    return CertificatePaymentResult(cashflow=cf, certificate_quantity=cert_qty, registry_obligation=reg_obl)
