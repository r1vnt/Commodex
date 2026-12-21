"""Scheduled, accelerated, partial, bullet, balloon, and interest-only financing repayment schedules."""

from __future__ import annotations

from collections.abc import Sequence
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
from ..schedules.accrual_periods import AccrualPeriodEntry
from ..schedules.amortisation import AmortisationMethod, generate_amortisation_schedule
from .interest import FinancingArrangementKind

__all__ = (
    "RepaymentKind",
    "SingleRepaymentSpec",
    "LoanScheduleResult",
    "build_repayment_cashflow",
    "build_loan_repayment_and_interest_schedule",
)


class RepaymentKind(StrEnum):
    """Nature of a principal repayment transfer."""

    SCHEDULED = "scheduled"
    ACCELERATED = "accelerated"
    PARTIAL = "partial"
    BULLET = "bullet"
    BALLOON = "balloon"
    VOLUNTARY_PREPAYMENT = "voluntary_prepayment"


@dataclass(frozen=True, slots=True, kw_only=True)
class SingleRepaymentSpec:
    """Single scheduled, accelerated, or partial principal repayment (``FINANCING_PRINCIPAL``)."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    borrower: PartyReference
    lender: PartyReference
    payment_date: date | None
    repayment_amount: Decimal
    kind: RepaymentKind = RepaymentKind.SCHEDULED
    arrangement_kind: FinancingArrangementKind = FinancingArrangementKind.STRUCTURED_COMMODITY_LOAN
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        amt = _exact_decimal(self.repayment_amount, "repayment_amount")
        if amt < Decimal("0"):
            raise ValueError(f"repayment_amount must be >= 0 (got {amt})")
        object.__setattr__(self, "repayment_amount", amt)
        k = self.kind if isinstance(self.kind, RepaymentKind) else RepaymentKind(str(self.kind))
        ak = (
            self.arrangement_kind
            if isinstance(self.arrangement_kind, FinancingArrangementKind)
            else FinancingArrangementKind(str(self.arrangement_kind))
        )
        object.__setattr__(self, "kind", k)
        object.__setattr__(self, "arrangement_kind", ak)


@dataclass(frozen=True, slots=True, kw_only=True)
class LoanScheduleResult:
    """Combined principal repayments and interest cashflows supporting interest-only grace periods and balloons."""

    principal_cashflows: tuple[CashFlow, ...]
    interest_cashflows: tuple[CashFlow, ...]


def build_repayment_cashflow(
    spec: SingleRepaymentSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Build a single principal repayment :class:`CashFlow` strictly classified as ``FINANCING_PRINCIPAL``."""
    if not isinstance(spec, SingleRepaymentSpec):
        raise TypeError(f"Expected SingleRepaymentSpec, got {type(spec).__name__}")
    meta = replace(
        spec.metadata,
        attributes={
            **dict(spec.metadata.attributes),
            "repayment_kind": spec.kind.value,
            "financing_arrangement": spec.arrangement_kind.value,
        },
    )
    return build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.borrower,
            receiver=spec.lender,
            payment_date=spec.payment_date,
            fixed_amount=spec.repayment_amount,
            cashflow_type=CashFlowType.REPAYMENT,
            economic_purpose=EconomicPurpose.FINANCING_PRINCIPAL,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.borrower,
    )


def build_loan_repayment_and_interest_schedule(
    *,
    cashflow_id_prefix: str,
    instrument_id: InstrumentId | str,
    currency: CurrencyCode | str,
    borrower: PartyReference,
    lender: PartyReference,
    principal: Decimal,
    periods: Sequence[AccrualPeriodEntry],
    annual_rate: Decimal,
    method: AmortisationMethod = AmortisationMethod.STRAIGHT_LINE,
    interest_only_periods: int = 0,
    balloon_amount: Decimal | None = None,
    decimal_places: int = 2,
    arrangement_kind: FinancingArrangementKind = FinancingArrangementKind.STRUCTURED_COMMODITY_LOAN,
    perspective_party: PartyReference | str | None = None,
) -> LoanScheduleResult:
    """Generate separate principal (``FINANCING_PRINCIPAL``) and interest (``FINANCING_EXPENSE_OR_INCOME``) flows,
    supporting initial interest-only periods, bullet maturities, and balloon repayments.
    """
    if interest_only_periods < 0 or interest_only_periods >= len(periods):
        raise ValueError(f"interest_only_periods must lie in [0, {len(periods) - 1}]")
    init_p = _exact_decimal(principal, "principal")
    rate = _exact_decimal(annual_rate, "annual_rate")
    quantum = Decimal(10) ** (-decimal_places)
    persp = perspective_party if perspective_party is not None else borrower

    principal_flows: list[CashFlow] = []
    interest_flows: list[CashFlow] = []

    # 1. Interest-only grace periods (zero principal repayment, full interest on opening principal)
    for idx in range(interest_only_periods):
        p = periods[idx]
        interest_amt = (init_p * rate * p.year_fraction).quantize(quantum)
        interest_flows.append(
            build_fixed_cashflow(
                FixedCashFlowSpec(
                    cashflow_id=f"{cashflow_id_prefix}-INT-{idx + 1}",
                    instrument_id=instrument_id,
                    currency=currency,
                    payer=borrower,
                    receiver=lender,
                    payment_date=p.payment_date,
                    accrual_start=p.accrual_start,
                    accrual_end=p.accrual_end,
                    fixed_amount=interest_amt,
                    cashflow_type=CashFlowType.INTEREST,
                    economic_purpose=EconomicPurpose.FINANCING_EXPENSE_OR_INCOME,
                    metadata=CashFlowMetadata(
                        attributes={"interest_only_period": True, "financing_arrangement": arrangement_kind.value}
                    ),
                ),
                perspective_party=persp,
            )
        )

    # 2. Amortising/bullet/balloon tail periods
    amort_periods = periods[interest_only_periods:]
    amort_sched = generate_amortisation_schedule(
        init_p,
        str(currency),
        amort_periods,
        method=method,
        annual_rate=rate,
        balloon_amount=balloon_amount,
        decimal_places=decimal_places,
    )
    for offset, ap in enumerate(amort_sched):
        seq_no = interest_only_periods + offset + 1
        if ap.principal_repayment > Decimal("0"):
            rep_kind = (
                RepaymentKind.BALLOON
                if ap.is_balloon
                else (RepaymentKind.BULLET if method is AmortisationMethod.BULLET else RepaymentKind.SCHEDULED)
            )
            principal_flows.append(
                build_repayment_cashflow(
                    SingleRepaymentSpec(
                        cashflow_id=f"{cashflow_id_prefix}-PRIN-{seq_no}",
                        instrument_id=instrument_id,
                        currency=currency,
                        borrower=borrower,
                        lender=lender,
                        payment_date=ap.payment_date,
                        repayment_amount=ap.principal_repayment,
                        kind=rep_kind,
                        arrangement_kind=arrangement_kind,
                    ),
                    perspective_party=persp,
                )
            )
        interest_flows.append(
            build_fixed_cashflow(
                FixedCashFlowSpec(
                    cashflow_id=f"{cashflow_id_prefix}-INT-{seq_no}",
                    instrument_id=instrument_id,
                    currency=currency,
                    payer=borrower,
                    receiver=lender,
                    payment_date=ap.payment_date,
                    accrual_start=ap.accrual_start,
                    accrual_end=ap.accrual_end,
                    fixed_amount=ap.interest_amount,
                    cashflow_type=CashFlowType.INTEREST,
                    economic_purpose=EconomicPurpose.FINANCING_EXPENSE_OR_INCOME,
                    metadata=CashFlowMetadata(attributes={"financing_arrangement": arrangement_kind.value}),
                ),
                perspective_party=persp,
            )
        )

    return LoanScheduleResult(
        principal_cashflows=tuple(principal_flows),
        interest_cashflows=tuple(interest_flows),
    )
