"""Commitment fees on committed or undrawn commodity financing facilities backed by Core day-count."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from ....core.conventions import day_count as dc
from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from .interest import FinancingArrangementKind

__all__ = (
    "CommitmentFeeSpec",
    "CommitmentFeeResult",
    "build_commitment_fee_cashflow",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class CommitmentFeeSpec:
    """Fee on undrawn (or total committed) revolving / borrowing-base facility balance."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    borrower: PartyReference
    lender: PartyReference
    accrual_start: date
    accrual_end: date
    payment_date: date | None
    committed_amount: Decimal
    drawn_amount: Decimal = Decimal("0")
    annual_commitment_fee_rate: Decimal
    charge_on_total_commitment: bool = False
    day_count_convention: dc.DayCountConvention | str = "ACT/360"
    arrangement_kind: FinancingArrangementKind = FinancingArrangementKind.BORROWING_BASE_FACILITY
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        if type(self.accrual_start) is not date or type(self.accrual_end) is not date:
            raise TypeError("accrual_start and accrual_end must be datetime.date instances")
        if self.accrual_end < self.accrual_start:
            raise ValueError("accrual_end cannot precede accrual_start")
        c = _exact_decimal(self.committed_amount, "committed_amount")
        d = _exact_decimal(self.drawn_amount, "drawn_amount")
        r = _exact_decimal(self.annual_commitment_fee_rate, "annual_commitment_fee_rate")
        if c < Decimal("0") or d < Decimal("0") or r < Decimal("0"):
            raise ValueError("committed_amount, drawn_amount, and annual_commitment_fee_rate must be >= 0")
        object.__setattr__(self, "committed_amount", c)
        object.__setattr__(self, "drawn_amount", d)
        object.__setattr__(self, "annual_commitment_fee_rate", r)


@dataclass(frozen=True, slots=True, kw_only=True)
class CommitmentFeeResult:
    """Fee base (undrawn or committed), Core day-count fraction, and commitment fee cashflow."""

    fee_base_amount: Decimal
    year_fraction: Decimal
    cashflow: CashFlow


def build_commitment_fee_cashflow(
    spec: CommitmentFeeSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> CommitmentFeeResult:
    """Compute commitment fee ``base * r_commit * alpha`` via Core ``year_fraction``."""
    if not isinstance(spec, CommitmentFeeSpec):
        raise TypeError(f"Expected CommitmentFeeSpec, got {type(spec).__name__}")
    alpha = dc.year_fraction(spec.accrual_start, spec.accrual_end, spec.day_count_convention)
    base = spec.committed_amount if spec.charge_on_total_commitment else max(spec.committed_amount - spec.drawn_amount, Decimal("0"))
    fee_amount = base * spec.annual_commitment_fee_rate * alpha

    meta = replace(
        spec.metadata,
        attributes={
            **dict(spec.metadata.attributes),
            "financing_arrangement": spec.arrangement_kind.value,
            "fee_base_amount": str(base),
            "day_count_convention": str(spec.day_count_convention),
        },
    )
    cf = build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.borrower,
            receiver=spec.lender,
            payment_date=spec.payment_date,
            accrual_start=spec.accrual_start,
            accrual_end=spec.accrual_end,
            fixed_amount=fee_amount,
            cashflow_type=CashFlowType.COMMITMENT_FEE,
            economic_purpose=EconomicPurpose.FINANCING_EXPENSE_OR_INCOME,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.borrower,
    )
    return CommitmentFeeResult(fee_base_amount=base, year_fraction=alpha, cashflow=cf)
