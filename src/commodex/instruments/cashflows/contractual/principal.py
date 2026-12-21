"""Principal transfers, advances, and amortising/balloon repayments classified as ``FINANCING_PRINCIPAL``."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from ..schedules.accrual_periods import AccrualPeriodEntry
from ..schedules.amortisation import AmortisationMethod, generate_amortisation_schedule
from .fixed import FixedCashFlowSpec, build_fixed_cashflow

__all__ = (
    "PrincipalTransferKind",
    "PrincipalCashFlowSpec",
    "build_principal_cashflow",
    "build_principal_repayment_schedule",
)


class PrincipalTransferKind(StrEnum):
    """Nature of a financing principal transfer."""

    PRINCIPAL = "principal"
    ADVANCE = "advance"
    REPAYMENT = "repayment"
    PREPAYMENT = "prepayment"


_KIND_TO_CF_TYPE = {
    PrincipalTransferKind.PRINCIPAL: CashFlowType.PRINCIPAL,
    PrincipalTransferKind.ADVANCE: CashFlowType.ADVANCE,
    PrincipalTransferKind.REPAYMENT: CashFlowType.REPAYMENT,
    PrincipalTransferKind.PREPAYMENT: CashFlowType.PREPAYMENT,
}


@dataclass(frozen=True, slots=True, kw_only=True)
class PrincipalCashFlowSpec:
    """Single contractual principal transfer (strictly classified as ``FINANCING_PRINCIPAL``)."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    payer: PartyReference
    receiver: PartyReference
    payment_date: date | None
    principal_amount: Decimal
    kind: PrincipalTransferKind = PrincipalTransferKind.REPAYMENT
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        amt = _exact_decimal(self.principal_amount, "principal_amount")
        if amt < Decimal("0"):
            raise ValueError(f"principal_amount must be >= 0 (got {amt})")
        k = self.kind if isinstance(self.kind, PrincipalTransferKind) else PrincipalTransferKind(str(self.kind))
        object.__setattr__(self, "principal_amount", amt)
        object.__setattr__(self, "kind", k)


def build_principal_cashflow(
    spec: PrincipalCashFlowSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Build a principal transfer :class:`CashFlow` with ``economic_purpose=FINANCING_PRINCIPAL``."""
    if not isinstance(spec, PrincipalCashFlowSpec):
        raise TypeError(f"Expected PrincipalCashFlowSpec, got {type(spec).__name__}")
    fixed_spec = FixedCashFlowSpec(
        cashflow_id=spec.cashflow_id,
        instrument_id=spec.instrument_id,
        currency=spec.currency,
        payer=spec.payer,
        receiver=spec.receiver,
        payment_date=spec.payment_date,
        fixed_amount=spec.principal_amount,
        cashflow_type=_KIND_TO_CF_TYPE[spec.kind],
        economic_purpose=EconomicPurpose.FINANCING_PRINCIPAL,
        leg_id=spec.leg_id,
        obligation_id=spec.obligation_id,
        precision_policy=spec.precision_policy,
        provenance=spec.provenance,
        metadata=spec.metadata,
    )
    return build_fixed_cashflow(fixed_spec, perspective_party=perspective_party)


def build_principal_repayment_schedule(
    *,
    cashflow_id_prefix: str,
    instrument_id: InstrumentId | str,
    currency: CurrencyCode | str,
    borrower: PartyReference,
    lender: PartyReference,
    principal: Decimal,
    periods: Sequence[AccrualPeriodEntry],
    method: AmortisationMethod = AmortisationMethod.STRAIGHT_LINE,
    balloon_amount: Decimal | None = None,
    custom_repayments: Sequence[Decimal] | None = None,
    decimal_places: int = 2,
    perspective_party: PartyReference | str | None = None,
    include_zero_periods: bool = False,
) -> tuple[CashFlow, ...]:
    """Generate principal repayment :class:`CashFlow` records from ``schedules.amortisation``."""
    sched = generate_amortisation_schedule(
        principal,
        str(currency),
        periods,
        method=method,
        annual_rate=Decimal("0"),
        balloon_amount=balloon_amount,
        custom_repayments=custom_repayments,
        decimal_places=decimal_places,
    )
    flows: list[CashFlow] = []
    for p in sched:
        if not include_zero_periods and p.principal_repayment == Decimal("0"):
            continue
        spec = PrincipalCashFlowSpec(
            cashflow_id=f"{cashflow_id_prefix}-{p.period_index + 1}",
            instrument_id=instrument_id,
            currency=currency,
            payer=borrower,
            receiver=lender,
            payment_date=p.payment_date,
            principal_amount=p.principal_repayment,
            kind=PrincipalTransferKind.REPAYMENT,
        )
        flows.append(build_principal_cashflow(spec, perspective_party=perspective_party))
    return tuple(flows)
