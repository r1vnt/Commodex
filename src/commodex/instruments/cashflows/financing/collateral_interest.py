"""Interest remuneration on posted cash collateral (CSA / margin account) backed by Core day-count."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from ....core.conventions import day_count as dc
from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..enums import CashFlowType
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..references import PartyReference
from .interest import (
    CompoundingSubPeriod,
    FinancingArrangementKind,
    InterestCalculationMethod,
    InterestCalculationResult,
    InterestCalculationSpec,
    InterestSettlementMode,
    build_interest_cashflow,
)

__all__ = (
    "CollateralInterestSpec",
    "build_collateral_interest",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class CollateralInterestSpec:
    """Interest earned on cash collateral held by ``collateral_holder`` for ``collateral_poster``."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    collateral_holder: PartyReference
    collateral_poster: PartyReference
    collateral_balance: Decimal
    accrual_start: date
    accrual_end: date
    payment_date: date | None
    day_count_convention: dc.DayCountConvention | str = "ACT/360"
    method: InterestCalculationMethod = InterestCalculationMethod.SIMPLE
    settlement_mode: InterestSettlementMode = InterestSettlementMode.CASH
    fixed_rate: Decimal | None = None
    floating_rate_key: str | None = None
    spread: Decimal = Decimal("0")
    rate_floor: Decimal | None = None
    rate_cap: Decimal | None = None
    allow_negative_rates: bool = True
    compounding_subperiods: Sequence[CompoundingSubPeriod] = ()
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)


def build_collateral_interest(
    spec: CollateralInterestSpec,
    *,
    observations: Mapping[str, Any] | None = None,
    perspective_party: PartyReference | str | None = None,
) -> InterestCalculationResult:
    """Compute cash-collateral interest (negative rates reverse direction so poster pays holder)."""
    if not isinstance(spec, CollateralInterestSpec):
        raise TypeError(f"Expected CollateralInterestSpec, got {type(spec).__name__}")
    # Positive interest: collateral_holder pays collateral_poster
    int_spec = InterestCalculationSpec(
        cashflow_id=spec.cashflow_id,
        instrument_id=spec.instrument_id,
        currency=spec.currency,
        borrower=spec.collateral_holder,
        lender=spec.collateral_poster,
        principal=spec.collateral_balance,
        accrual_start=spec.accrual_start,
        accrual_end=spec.accrual_end,
        payment_date=spec.payment_date,
        day_count_convention=spec.day_count_convention,
        method=spec.method,
        settlement_mode=spec.settlement_mode,
        arrangement_kind=FinancingArrangementKind.INVENTORY_FINANCING,
        fixed_rate=spec.fixed_rate,
        floating_rate_key=spec.floating_rate_key,
        spread=spec.spread,
        rate_floor=spec.rate_floor,
        rate_cap=spec.rate_cap,
        allow_negative_rates=spec.allow_negative_rates,
        compounding_subperiods=spec.compounding_subperiods,
        cashflow_type=CashFlowType.COLLATERAL_INTEREST,
        leg_id=spec.leg_id,
        obligation_id=spec.obligation_id,
        precision_policy=spec.precision_policy,
        provenance=spec.provenance,
        metadata=spec.metadata,
    )
    return build_interest_cashflow(
        int_spec,
        observations=observations,
        perspective_party=perspective_party if perspective_party is not None else spec.collateral_poster,
    )
