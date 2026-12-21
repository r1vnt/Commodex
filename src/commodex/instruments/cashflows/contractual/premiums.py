"""Option and structured-product premium cashflows (upfront, deferred, and periodic)."""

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
from ..schedules.instalments import InstalmentSpec, equal_instalment_specs, split_into_instalments
from .fixed import FixedCashFlowSpec, build_fixed_cashflow

__all__ = (
    "PremiumScheduleKind",
    "PremiumCashFlowSpec",
    "build_premium_cashflows",
)


class PremiumScheduleKind(StrEnum):
    """Timing pattern of contractual option or protection premiums."""

    UPFRONT = "upfront"
    DEFERRED = "deferred"
    PERIODIC = "periodic"


@dataclass(frozen=True, slots=True, kw_only=True)
class PremiumCashFlowSpec:
    """Contractual premium paid upfront, deferred, or across multiple scheduled dates."""

    cashflow_id_prefix: str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    payer: PartyReference
    receiver: PartyReference
    total_premium: Decimal
    kind: PremiumScheduleKind = PremiumScheduleKind.UPFRONT
    payment_date: date | None = None
    payment_dates: tuple[date, ...] = ()
    instalment_specs: tuple[InstalmentSpec, ...] = ()
    economic_purpose: EconomicPurpose = EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        prem = _exact_decimal(self.total_premium, "total_premium")
        if prem < Decimal("0"):
            raise ValueError(f"total_premium must be >= 0 (got {prem})")
        k = self.kind if isinstance(self.kind, PremiumScheduleKind) else PremiumScheduleKind(str(self.kind))
        object.__setattr__(self, "total_premium", prem)
        object.__setattr__(self, "kind", k)
        object.__setattr__(self, "payment_dates", tuple(self.payment_dates))
        object.__setattr__(self, "instalment_specs", tuple(self.instalment_specs))
        if k is PremiumScheduleKind.PERIODIC and not self.payment_dates and not self.instalment_specs:
            raise ValueError("Periodic premiums require payment_dates or instalment_specs")


def build_premium_cashflows(
    spec: PremiumCashFlowSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> tuple[CashFlow, ...]:
    """Generate one (upfront/deferred) or multiple (periodic) immutable premium :class:`CashFlow` records."""
    if not isinstance(spec, PremiumCashFlowSpec):
        raise TypeError(f"Expected PremiumCashFlowSpec, got {type(spec).__name__}")

    if spec.kind in (PremiumScheduleKind.UPFRONT, PremiumScheduleKind.DEFERRED):
        cft = CashFlowType.UPFRONT_PREMIUM if spec.kind is PremiumScheduleKind.UPFRONT else CashFlowType.DEFERRED_PREMIUM
        fixed_spec = FixedCashFlowSpec(
            cashflow_id=CashFlowId(spec.cashflow_id_prefix),
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.payer,
            receiver=spec.receiver,
            payment_date=spec.payment_date,
            fixed_amount=spec.total_premium,
            cashflow_type=cft,
            economic_purpose=spec.economic_purpose,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=spec.metadata,
        )
        return (build_fixed_cashflow(fixed_spec, perspective_party=perspective_party),)

    specs: Sequence[InstalmentSpec] = (
        spec.instalment_specs
        if spec.instalment_specs
        else equal_instalment_specs(spec.payment_dates, prefix=spec.cashflow_id_prefix)
    )
    dp = spec.precision_policy.decimal_places if spec.precision_policy is not None else 2
    instalments = split_into_instalments(spec.total_premium, str(spec.currency), specs, decimal_places=dp)
    flows: list[CashFlow] = []
    for inst in instalments:
        fixed_spec = FixedCashFlowSpec(
            cashflow_id=CashFlowId(f"{spec.cashflow_id_prefix}-{inst.instalment_index + 1}"),
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.payer,
            receiver=spec.receiver,
            payment_date=inst.payment_date,
            fixed_amount=inst.amount,
            cashflow_type=CashFlowType.PERIODIC_PREMIUM,
            economic_purpose=spec.economic_purpose,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=spec.metadata,
        )
        flows.append(build_fixed_cashflow(fixed_spec, perspective_party=perspective_party))
    return tuple(flows)
