"""Per-contract, per-unit, tiered, and percentage commercial commissions."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..enums import CashFlowComponentKind, CashFlowType, EconomicPurpose, NettingEligibility, SettlementMethod
from ..identifiers import (
    AgreementId,
    CashFlowId,
    CommodityId,
    ContractId,
    CurrencyCode,
    InstrumentId,
    LegId,
    ObligationId,
    TradeId,
    VenueId,
)
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from .fees import (
    ChargeCalculationBasis,
    ChargeCalculationRule,
    ChargeRateKind,
    FeeOutcome,
    FeeSpec,
    FeeTier,
    build_fee_cashflow,
)

__all__ = (
    "CommissionPricingKind",
    "CommissionSpec",
    "build_commission_cashflow",
)

_ZERO = Decimal("0")


class CommissionPricingKind(StrEnum):
    """Contractual structure for computing a commission charge."""

    PER_CONTRACT = "per_contract"
    PER_UNIT = "per_unit"
    PERCENTAGE = "percentage"
    BPS = "bps"
    TIERED_MARGINAL = "tiered_marginal"
    TIERED_CLIFF = "tiered_cliff"
    FIXED_PLUS_VARIABLE = "fixed_plus_variable"


@dataclass(frozen=True, slots=True, kw_only=True)
class CommissionSpec:
    """Per-contract, per-unit, percentage, or tiered commission specification."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    payer: PartyReference
    receiver: PartyReference
    payment_date: date | None
    pricing_kind: CommissionPricingKind
    basis: ChargeCalculationBasis
    basis_value: Decimal | None = None
    rate: Decimal = _ZERO
    fixed_amount: Decimal = _ZERO
    tiers: tuple[FeeTier, ...] = ()
    minimum_commission: Decimal | None = None
    maximum_commission: Decimal | None = None
    basis_unit: str | None = None
    determination_date: date | None = None
    trade_id: TradeId | str | None = None
    contract_id: ContractId | str | None = None
    agreement_id: AgreementId | str | None = None
    commodity_id: CommodityId | str | None = None
    venue_id: VenueId | str | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    settlement_method: SettlementMethod | None = None
    netting_eligibility: NettingEligibility = NettingEligibility.ELIGIBLE
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        pk = (
            self.pricing_kind
            if isinstance(self.pricing_kind, CommissionPricingKind)
            else CommissionPricingKind(str(self.pricing_kind))
        )
        b = self.basis if isinstance(self.basis, ChargeCalculationBasis) else ChargeCalculationBasis(str(self.basis))
        object.__setattr__(self, "pricing_kind", pk)
        object.__setattr__(self, "basis", b)
        object.__setattr__(self, "rate", _exact_decimal(self.rate, "CommissionSpec.rate"))
        object.__setattr__(self, "fixed_amount", _exact_decimal(self.fixed_amount, "CommissionSpec.fixed_amount"))
        if self.basis_value is not None:
            object.__setattr__(self, "basis_value", _exact_decimal(self.basis_value, "CommissionSpec.basis_value"))

    def to_rule(self) -> ChargeCalculationRule:
        if self.pricing_kind in {CommissionPricingKind.PER_CONTRACT, CommissionPricingKind.PER_UNIT}:
            rk = ChargeRateKind.PER_UNIT
        elif self.pricing_kind is CommissionPricingKind.PERCENTAGE:
            rk = ChargeRateKind.PERCENTAGE
        elif self.pricing_kind is CommissionPricingKind.BPS:
            rk = ChargeRateKind.BPS
        elif self.pricing_kind is CommissionPricingKind.TIERED_MARGINAL:
            rk = ChargeRateKind.TIERED_MARGINAL
        elif self.pricing_kind is CommissionPricingKind.TIERED_CLIFF:
            rk = ChargeRateKind.TIERED_CLIFF
        elif self.pricing_kind is CommissionPricingKind.FIXED_PLUS_VARIABLE:
            rk = (
                ChargeRateKind.FIXED_PLUS_PERCENTAGE
                if self.basis
                in {
                    ChargeCalculationBasis.MONETARY_NOTIONAL,
                    ChargeCalculationBasis.GROSS_CONSIDERATION,
                    ChargeCalculationBasis.NET_CONSIDERATION,
                    ChargeCalculationBasis.OUTSTANDING_PRINCIPAL,
                    ChargeCalculationBasis.PERCENTAGE_RATE,
                }
                else ChargeRateKind.FIXED_PLUS_PER_UNIT
            )
        else:  # pragma: no cover
            raise ValueError(f"Unsupported CommissionPricingKind: {self.pricing_kind!r}")

        return ChargeCalculationRule(
            basis=self.basis,
            rate_kind=rk,
            fixed_amount=self.fixed_amount,
            rate=self.rate,
            tiers=self.tiers,
            minimum_charge=self.minimum_commission,
            maximum_charge=self.maximum_commission,
            basis_unit=self.basis_unit,
        )


def build_commission_cashflow(
    spec: CommissionSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> FeeOutcome:
    """Build a :class:`CashFlow` (`CashFlowType.COMMISSION`) from a :class:`CommissionSpec`."""
    if not isinstance(spec, CommissionSpec):
        raise TypeError(f"Expected CommissionSpec, got {type(spec).__name__}")

    meta = replace(
        spec.metadata,
        attributes={
            **dict(spec.metadata.attributes),
            "commission_pricing_kind": spec.pricing_kind.value,
        },
    )
    return build_fee_cashflow(
        FeeSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.payer,
            receiver=spec.receiver,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            rule=spec.to_rule(),
            basis_value=spec.basis_value,
            cashflow_type=CashFlowType.COMMISSION,
            economic_purpose=EconomicPurpose.SERVICE_CHARGE,
            component_kind=CashFlowComponentKind.COMMISSION,
            settlement_method=spec.settlement_method,
            netting_eligibility=spec.netting_eligibility,
            trade_id=spec.trade_id,
            contract_id=spec.contract_id,
            agreement_id=spec.agreement_id,
            commodity_id=spec.commodity_id,
            venue_id=spec.venue_id,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=perspective_party,
    )
