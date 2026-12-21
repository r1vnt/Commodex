"""Environmental compliance charges: invalidation compensation, replacement credit costs, and shortfall penalties."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from .allowance_payments import RegistryActionKind, RegistryObligationRecord

__all__ = (
    "ComplianceChargeKind",
    "ComplianceChargeSpec",
    "ComplianceChargeResult",
    "build_compliance_charge",
)


class ComplianceChargeKind(StrEnum):
    """Contractual environmental compliance, invalidation, or replacement cost mechanism."""

    INVALIDATION_COMPENSATION = "invalidation_compensation"
    REPLACEMENT_CREDIT_COST = "replacement_credit_cost"
    PERMANENCE_BREACH_COMPENSATION = "permanence_breach_compensation"
    CONTRACTUAL_COMPLIANCE_SHORTFALL = "contractual_compliance_shortfall"


@dataclass(frozen=True, slots=True, kw_only=True)
class ComplianceChargeSpec:
    """Compensation or replacement-cost cashflow for invalidated credits, permanence breach, or non-delivery."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    liable_party: PartyReference
    claimant: PartyReference
    payment_date: date | None
    kind: ComplianceChargeKind
    affected_quantity: Decimal
    compensation_or_replacement_price: Decimal
    original_contract_price: Decimal | None = None
    charge_replacement_differential_only: bool = False
    requires_replacement_credit_delivery: bool = False
    replacement_registry_name: str | None = None
    determination_date: date | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        k = self.kind if isinstance(self.kind, ComplianceChargeKind) else ComplianceChargeKind(str(self.kind))
        object.__setattr__(self, "kind", k)
        q = _exact_decimal(self.affected_quantity, "affected_quantity")
        p = _exact_decimal(self.compensation_or_replacement_price, "compensation_or_replacement_price")
        if q < Decimal("0") or p < Decimal("0"):
            raise ValueError("affected_quantity and compensation_or_replacement_price must be >= 0")
        object.__setattr__(self, "affected_quantity", q)
        object.__setattr__(self, "compensation_or_replacement_price", p)
        if self.original_contract_price is not None:
            ocp = _exact_decimal(self.original_contract_price, "original_contract_price")
            if ocp < Decimal("0"):
                raise ValueError("original_contract_price must be >= 0")
            object.__setattr__(self, "original_contract_price", ocp)
        if self.charge_replacement_differential_only and self.original_contract_price is None:
            raise ValueError("charge_replacement_differential_only requires original_contract_price")


@dataclass(frozen=True, slots=True, kw_only=True)
class ComplianceChargeResult:
    """Monetary compensation cashflow paired with any separate non-monetary replacement registry obligation."""

    cashflow: CashFlow
    replacement_registry_obligation: RegistryObligationRecord | None = None


def build_compliance_charge(
    spec: ComplianceChargeSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> ComplianceChargeResult:
    """Build invalidation compensation, replacement credit cost, or contractual compliance charge cashflow."""
    if not isinstance(spec, ComplianceChargeSpec):
        raise TypeError(f"Expected ComplianceChargeSpec, got {type(spec).__name__}")

    if spec.charge_replacement_differential_only:
        assert spec.original_contract_price is not None
        unit_charge = max(spec.compensation_or_replacement_price - spec.original_contract_price, Decimal("0"))
    else:
        unit_charge = spec.compensation_or_replacement_price
    amount = spec.affected_quantity * unit_charge

    reg_obl: RegistryObligationRecord | None = None
    if spec.requires_replacement_credit_delivery and spec.affected_quantity > Decimal("0"):
        reg_obl = RegistryObligationRecord(
            obligation_id=ObligationId(f"REPL-{spec.cashflow_id}"),
            action=RegistryActionKind.TRANSFER,
            instrument_kind="replacement_carbon_credit",
            quantity=spec.affected_quantity,
            unit="tCO2e",
            registry_name=spec.replacement_registry_name,
            due_date=spec.payment_date,
        )

    cf_type = (
        CashFlowType.DAMAGES
        if spec.kind in (ComplianceChargeKind.INVALIDATION_COMPENSATION, ComplianceChargeKind.PERMANENCE_BREACH_COMPENSATION)
        else CashFlowType.COMPLIANCE_PAYMENT
    )
    meta = replace(
        spec.metadata,
        attributes={
            **dict(spec.metadata.attributes),
            "compliance_charge_kind": spec.kind.value,
            "affected_quantity": str(spec.affected_quantity),
        },
    )
    cf = build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.liable_party,
            receiver=spec.claimant,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            fixed_amount=amount,
            cashflow_type=cf_type,
            economic_purpose=EconomicPurpose.COMPENSATION,
            leg_id=spec.leg_id,
            obligation_id=reg_obl.obligation_id if reg_obl is not None else spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.liable_party,
    )
    return ComplianceChargeResult(cashflow=cf, replacement_registry_obligation=reg_obl)
