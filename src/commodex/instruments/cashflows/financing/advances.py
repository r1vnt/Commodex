"""Financing drawdowns and facility advances (borrowing-base, PXF, inventory, warehouse receipt)."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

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
    "AdvanceDrawdownSpec",
    "build_advance_cashflow",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class AdvanceDrawdownSpec:
    """Financing advance / drawdown specification with optional borrowing-base cap validation."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    lender: PartyReference
    borrower: PartyReference
    payment_date: date | None
    advance_amount: Decimal
    arrangement_kind: FinancingArrangementKind = FinancingArrangementKind.BORROWING_BASE_FACILITY
    available_borrowing_base: Decimal | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        amt = _exact_decimal(self.advance_amount, "advance_amount")
        if amt <= Decimal("0"):
            raise ValueError(f"advance_amount must be > 0 (got {amt})")
        object.__setattr__(self, "advance_amount", amt)
        if self.available_borrowing_base is not None:
            bb = _exact_decimal(self.available_borrowing_base, "available_borrowing_base")
            if amt > bb:
                raise ValueError(f"advance_amount ({amt}) exceeds available_borrowing_base ({bb})")
            object.__setattr__(self, "available_borrowing_base", bb)
        ak = (
            self.arrangement_kind
            if isinstance(self.arrangement_kind, FinancingArrangementKind)
            else FinancingArrangementKind(str(self.arrangement_kind))
        )
        object.__setattr__(self, "arrangement_kind", ak)


def build_advance_cashflow(
    spec: AdvanceDrawdownSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Build a financing drawdown / advance :class:`CashFlow` (``FINANCING_PRINCIPAL``)."""
    if not isinstance(spec, AdvanceDrawdownSpec):
        raise TypeError(f"Expected AdvanceDrawdownSpec, got {type(spec).__name__}")
    meta = replace(
        spec.metadata,
        attributes={**dict(spec.metadata.attributes), "financing_arrangement": spec.arrangement_kind.value},
    )
    return build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.lender,
            receiver=spec.borrower,
            payment_date=spec.payment_date,
            fixed_amount=spec.advance_amount,
            cashflow_type=CashFlowType.ADVANCE,
            economic_purpose=EconomicPurpose.FINANCING_PRINCIPAL,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.borrower,
    )
