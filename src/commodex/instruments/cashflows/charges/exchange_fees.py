"""Venue-specific exchange fee configurations without hardcoded exchange tariff schedules."""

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
    ProductId,
    TradeId,
    VenueId,
)
from ..metadata import CashFlowMetadata
from ..references import PartyReference
from .fees import ChargeCalculationRule, FeeOutcome, FeeSpec, build_fee_cashflow

__all__ = (
    "ExchangeFeeKind",
    "VenueFeeSchedule",
    "ExchangeFeeSpec",
    "build_exchange_fee_cashflow",
)


class ExchangeFeeKind(StrEnum):
    """Venue-level trading, execution, and regulatory pass-through fee types."""

    EXECUTION = "execution"
    MAKER = "maker"
    TAKER = "taker"
    BLOCK_TRADE = "block_trade"
    EFP_EFS = "efp_efs"
    SETTLEMENT = "settlement"
    DELIVERY_EXCHANGE = "delivery_exchange"
    REGULATORY_PASS_THROUGH = "regulatory_pass_through"


@dataclass(frozen=True, slots=True, kw_only=True)
class VenueFeeSchedule:
    """User-supplied fee schedule mapping :class:`ExchangeFeeKind` to a :class:`ChargeCalculationRule`."""

    venue_id: VenueId | str
    schedule_id: str
    currency: CurrencyCode | str
    rules_by_kind: dict[ExchangeFeeKind, ChargeCalculationRule]
    product_id: ProductId | str | None = None
    effective_from: date | None = None
    effective_to: date | None = None

    def __post_init__(self) -> None:
        vid = self.venue_id if isinstance(self.venue_id, VenueId) else VenueId(self.venue_id)
        curr = self.currency if isinstance(self.currency, CurrencyCode) else CurrencyCode(self.currency)
        if not self.schedule_id or not self.schedule_id.strip():
            raise ValueError("VenueFeeSchedule.schedule_id must be non-empty")
        if self.effective_from is not None and self.effective_to is not None and self.effective_to < self.effective_from:
            raise ValueError("VenueFeeSchedule.effective_to cannot precede effective_from")
        normalised: dict[ExchangeFeeKind, ChargeCalculationRule] = {}
        for k, v in self.rules_by_kind.items():
            ek = k if isinstance(k, ExchangeFeeKind) else ExchangeFeeKind(str(k))
            if not isinstance(v, ChargeCalculationRule):
                raise TypeError(f"Expected ChargeCalculationRule for {ek.value}, got {type(v).__name__}")
            normalised[ek] = v
        if not normalised:
            raise ValueError("VenueFeeSchedule.rules_by_kind must contain at least one rule")
        object.__setattr__(self, "venue_id", vid)
        object.__setattr__(self, "currency", curr)
        object.__setattr__(self, "rules_by_kind", normalised)
        if self.product_id is not None and not isinstance(self.product_id, ProductId):
            object.__setattr__(self, "product_id", ProductId(self.product_id))

    def rule_for(self, kind: ExchangeFeeKind | str, *, as_of_date: date | None = None) -> ChargeCalculationRule:
        """Resolve the configured :class:`ChargeCalculationRule` for `kind`, checking effective window if given."""
        ek = kind if isinstance(kind, ExchangeFeeKind) else ExchangeFeeKind(str(kind))
        if as_of_date is not None:
            if self.effective_from is not None and as_of_date < self.effective_from:
                raise ValueError(
                    f"VenueFeeSchedule {self.schedule_id!r} not yet effective on {as_of_date.isoformat()}"
                )
            if self.effective_to is not None and as_of_date > self.effective_to:
                raise ValueError(
                    f"VenueFeeSchedule {self.schedule_id!r} expired before {as_of_date.isoformat()}"
                )
        if ek not in self.rules_by_kind:
            raise KeyError(f"No rule configured for ExchangeFeeKind {ek.value!r} in schedule {self.schedule_id!r}")
        return self.rules_by_kind[ek]


@dataclass(frozen=True, slots=True, kw_only=True)
class ExchangeFeeSpec:
    """Specification for an exchange/venue fee using either a :class:`VenueFeeSchedule` or explicit rule."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    participant: PartyReference
    venue: PartyReference
    venue_id: VenueId | str
    payment_date: date | None
    kind: ExchangeFeeKind
    rule: ChargeCalculationRule | None = None
    schedule: VenueFeeSchedule | None = None
    basis_value: Decimal | None = None
    trade_date: date | None = None
    determination_date: date | None = None
    trade_id: TradeId | str | None = None
    contract_id: ContractId | str | None = None
    agreement_id: AgreementId | str | None = None
    commodity_id: CommodityId | str | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    settlement_method: SettlementMethod | None = None
    netting_eligibility: NettingEligibility = NettingEligibility.ELIGIBLE
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        k = self.kind if isinstance(self.kind, ExchangeFeeKind) else ExchangeFeeKind(str(self.kind))
        vid = self.venue_id if isinstance(self.venue_id, VenueId) else VenueId(self.venue_id)
        if self.rule is None and self.schedule is None:
            raise ValueError("ExchangeFeeSpec requires either rule or schedule")
        if self.schedule is not None and self.schedule.venue_id != vid:
            raise ValueError(
                f"ExchangeFeeSpec.venue_id ({vid}) does not match schedule.venue_id ({self.schedule.venue_id})"
            )
        object.__setattr__(self, "kind", k)
        object.__setattr__(self, "venue_id", vid)


def build_exchange_fee_cashflow(
    spec: ExchangeFeeSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> FeeOutcome:
    """Evaluate a venue-configured exchange fee and build a `CashFlowType.EXCHANGE_FEE` cashflow."""
    if not isinstance(spec, ExchangeFeeSpec):
        raise TypeError(f"Expected ExchangeFeeSpec, got {type(spec).__name__}")

    rule = (
        spec.rule
        if spec.rule is not None
        else spec.schedule.rule_for(spec.kind, as_of_date=spec.trade_date)  # type: ignore[union-attr]
    )
    attrs = {
        **dict(spec.metadata.attributes),
        "exchange_fee_kind": spec.kind.value,
    }
    if spec.schedule is not None:
        attrs["venue_fee_schedule_id"] = spec.schedule.schedule_id

    meta = replace(spec.metadata, attributes=attrs)
    return build_fee_cashflow(
        FeeSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.participant,
            receiver=spec.venue,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            rule=rule,
            basis_value=spec.basis_value,
            cashflow_type=CashFlowType.EXCHANGE_FEE,
            economic_purpose=EconomicPurpose.SERVICE_CHARGE,
            component_kind=CashFlowComponentKind.FEE,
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
        perspective_party=perspective_party if perspective_party is not None else spec.participant,
    )
