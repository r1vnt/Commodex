"""Arrangement, administration, agency, utilisation, structuring, and precious-metal lease fees."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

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
    "FinancingFeeKind",
    "FinancingFeeSpec",
    "build_financing_fee_cashflow",
)


class FinancingFeeKind(StrEnum):
    """Category of non-interest financing facility fee."""

    ARRANGEMENT = "arrangement"
    ADMINISTRATION = "administration"
    AGENCY = "agency"
    UTILISATION = "utilisation"
    STRUCTURING = "structuring"
    PRECIOUS_METAL_LEASE = "precious_metal_lease"
    WAIVER_OR_AMENDMENT = "waiver_or_amendment"


@dataclass(frozen=True, slots=True, kw_only=True)
class FinancingFeeSpec:
    """Fixed, percentage-of-facility, or time-accrued utilisation/lease financing fee."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    borrower: PartyReference
    lender_or_agent: PartyReference
    payment_date: date | None
    kind: FinancingFeeKind
    arrangement_kind: FinancingArrangementKind = FinancingArrangementKind.TRADE_FINANCE
    fixed_fee_amount: Decimal | None = None
    fee_base_amount: Decimal | None = None
    fee_rate: Decimal | None = None
    accrual_start: date | None = None
    accrual_end: date | None = None
    day_count_convention: dc.DayCountConvention | str = "ACT/360"
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        k = self.kind if isinstance(self.kind, FinancingFeeKind) else FinancingFeeKind(str(self.kind))
        ak = (
            self.arrangement_kind
            if isinstance(self.arrangement_kind, FinancingArrangementKind)
            else FinancingArrangementKind(str(self.arrangement_kind))
        )
        object.__setattr__(self, "kind", k)
        object.__setattr__(self, "arrangement_kind", ak)

        has_fixed = self.fixed_fee_amount is not None
        has_rate = self.fee_base_amount is not None and self.fee_rate is not None
        if has_fixed == has_rate:
            raise ValueError("FinancingFeeSpec requires either fixed_fee_amount OR (fee_base_amount and fee_rate)")
        if has_fixed:
            f = _exact_decimal(self.fixed_fee_amount, "fixed_fee_amount")
            if f < Decimal("0"):
                raise ValueError("fixed_fee_amount must be >= 0")
            object.__setattr__(self, "fixed_fee_amount", f)
        else:
            b = _exact_decimal(self.fee_base_amount, "fee_base_amount")
            r = _exact_decimal(self.fee_rate, "fee_rate")
            if b < Decimal("0") or r < Decimal("0"):
                raise ValueError("fee_base_amount and fee_rate must be >= 0")
            object.__setattr__(self, "fee_base_amount", b)
            object.__setattr__(self, "fee_rate", r)


def build_financing_fee_cashflow(
    spec: FinancingFeeSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Build arrangement, administration, utilisation, or precious-metal lease fee :class:`CashFlow`."""
    if not isinstance(spec, FinancingFeeSpec):
        raise TypeError(f"Expected FinancingFeeSpec, got {type(spec).__name__}")

    if spec.fixed_fee_amount is not None:
        amount = spec.fixed_fee_amount
    else:
        assert spec.fee_base_amount is not None and spec.fee_rate is not None
        if spec.accrual_start is not None and spec.accrual_end is not None:
            alpha = dc.year_fraction(spec.accrual_start, spec.accrual_end, spec.day_count_convention)
            amount = spec.fee_base_amount * spec.fee_rate * alpha
        else:
            amount = spec.fee_base_amount * spec.fee_rate

    meta = replace(
        spec.metadata,
        attributes={
            **dict(spec.metadata.attributes),
            "financing_fee_kind": spec.kind.value,
            "financing_arrangement": spec.arrangement_kind.value,
        },
    )
    return build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.borrower,
            receiver=spec.lender_or_agent,
            payment_date=spec.payment_date,
            accrual_start=spec.accrual_start,
            accrual_end=spec.accrual_end,
            fixed_amount=amount,
            cashflow_type=CashFlowType.FINANCING_FEE,
            economic_purpose=EconomicPurpose.FINANCING_EXPENSE_OR_INCOME,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.borrower,
    )
