"""Exchange-traded futures daily/intraday variation settlement, expiry, physical delivery, and corrections.

Crucial invariant: cumulative futures P&L is settled incrementally across daily/intraday periods
so that at expiry ONLY the final incremental mark-to-market is paid — never the full cumulative
payoff again (``additional_cumulative_expiry_payoff == 0``).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ...specifications.identifiers import _text
from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from .variation_margin import TradeFill, calculate_settlement_correction, calculate_variation_margin

__all__ = (
    "FuturesSettlementKind",
    "FuturesPeriodSnapshot",
    "FuturesCashFlowSpec",
    "FuturesSettlementSeriesResult",
    "generate_futures_settlement_cashflows",
)


class FuturesSettlementKind(StrEnum):
    """Classification of a futures settlement cycle or event."""

    OPENING = "opening"
    DAILY_MTM = "daily_mtm"
    INTRADAY = "intraday"
    FINAL_EXPIRY = "final_expiry"
    CORRECTION = "correction"


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesPeriodSnapshot:
    """Supplied position, trade fills, and settlement prices for one futures settlement cycle."""

    period_id: str
    settlement_date: date
    payment_date: date | None
    settlement_price: Decimal
    trades: tuple[TradeFill, ...] = ()
    kind: FuturesSettlementKind = FuturesSettlementKind.DAILY_MTM
    opening_position: Decimal | None = None
    previous_settlement_price: Decimal | None = None
    prior_settled_price_for_correction: Decimal | None = None
    physical_delivery_contracts: Decimal | None = None
    physical_delivery_payment_date: date | None = None
    physical_obligation_id: ObligationId | str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "period_id", _text(self.period_id, "period_id"))
        if type(self.settlement_date) is not date:
            raise TypeError("settlement_date must be a datetime.date")
        object.__setattr__(self, "settlement_price", _exact_decimal(self.settlement_price, "settlement_price"))
        object.__setattr__(self, "trades", tuple(self.trades))
        k = self.kind if isinstance(self.kind, FuturesSettlementKind) else FuturesSettlementKind(str(self.kind))
        object.__setattr__(self, "kind", k)
        if self.opening_position is not None:
            object.__setattr__(self, "opening_position", _exact_decimal(self.opening_position, "opening_position"))
        if self.previous_settlement_price is not None:
            object.__setattr__(
                self,
                "previous_settlement_price",
                _exact_decimal(self.previous_settlement_price, "previous_settlement_price"),
            )
        if self.prior_settled_price_for_correction is not None:
            object.__setattr__(
                self,
                "prior_settled_price_for_correction",
                _exact_decimal(self.prior_settled_price_for_correction, "prior_settled_price_for_correction"),
            )
        if self.physical_delivery_contracts is not None:
            object.__setattr__(
                self,
                "physical_delivery_contracts",
                _exact_decimal(self.physical_delivery_contracts, "physical_delivery_contracts"),
            )


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesCashFlowSpec:
    """Futures contract settlement configuration (multiplier, parties, currency, and periods)."""

    cashflow_id_prefix: str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    holder: PartyReference
    clearing_house: PartyReference
    contract_multiplier: Decimal
    periods: Sequence[FuturesPeriodSnapshot]
    initial_position: Decimal = Decimal("0")
    initial_settlement_price: Decimal | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        object.__setattr__(self, "currency", CurrencyCode(str(self.currency)))
        mult = _exact_decimal(self.contract_multiplier, "contract_multiplier")
        if mult <= Decimal("0"):
            raise ValueError(f"contract_multiplier must be > 0 (got {mult})")
        object.__setattr__(self, "contract_multiplier", mult)
        object.__setattr__(self, "initial_position", _exact_decimal(self.initial_position, "initial_position"))
        if self.initial_settlement_price is not None:
            object.__setattr__(
                self,
                "initial_settlement_price",
                _exact_decimal(self.initial_settlement_price, "initial_settlement_price"),
            )
        ps = tuple(self.periods)
        if not ps:
            raise ValueError("FuturesCashFlowSpec requires at least one FuturesPeriodSnapshot")
        object.__setattr__(self, "periods", ps)


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesSettlementSeriesResult:
    """Auditable multi-period futures settlement output enforcing zero double-counting at expiry."""

    cashflows: tuple[CashFlow, ...]
    delivery_cashflows: tuple[CashFlow, ...]
    cumulative_variation_settled: Decimal
    additional_cumulative_expiry_payoff: Decimal
    closing_position: Decimal


def generate_futures_settlement_cashflows(
    spec: FuturesCashFlowSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> FuturesSettlementSeriesResult:
    """Generate incremental daily/intraday/final/correction/delivery futures settlement cashflows.

    Never pays the full cumulative futures payoff again at expiry once daily MTM periods have settled.
    """
    if not isinstance(spec, FuturesCashFlowSpec):
        raise TypeError(f"Expected FuturesCashFlowSpec, got {type(spec).__name__}")

    persp = perspective_party if perspective_party is not None else spec.holder
    position = spec.initial_position
    prev_price = spec.initial_settlement_price
    cumulative_settled = Decimal("0")
    variation_flows: list[CashFlow] = []
    delivery_flows: list[CashFlow] = []

    for snap in spec.periods:
        open_pos = snap.opening_position if snap.opening_position is not None else position
        prev_s = snap.previous_settlement_price if snap.previous_settlement_price is not None else prev_price

        if snap.kind is FuturesSettlementKind.CORRECTION:
            if snap.prior_settled_price_for_correction is None:
                raise ValueError(
                    f"FuturesPeriodSnapshot {snap.period_id!r} with kind=CORRECTION requires prior_settled_price_for_correction"
                )
            corr_cf = calculate_settlement_correction(
                cashflow_id=f"{spec.cashflow_id_prefix}-{snap.period_id}-CORR",
                instrument_id=spec.instrument_id,
                currency=spec.currency,
                holder=spec.holder,
                clearing_house=spec.clearing_house,
                settlement_date=snap.settlement_date,
                payment_date=snap.payment_date,
                position=open_pos,
                prior_settlement_price=snap.prior_settled_price_for_correction,
                corrected_settlement_price=snap.settlement_price,
                contract_multiplier=spec.contract_multiplier,
                perspective_party=persp,
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
                metadata=spec.metadata,
            )
            variation_flows.append(corr_cf)
            delta_signed = open_pos * spec.contract_multiplier * (
                snap.settlement_price - snap.prior_settled_price_for_correction
            )
            cumulative_settled += delta_signed
            prev_price = snap.settlement_price
            continue

        cf_type = (
            CashFlowType.FUTURES_SETTLEMENT
            if snap.kind is FuturesSettlementKind.FINAL_EXPIRY
            else CashFlowType.VARIATION_MARGIN
        )
        attrs = dict(spec.metadata.attributes)
        attrs["futures_settlement_kind"] = snap.kind.value
        vm_res = calculate_variation_margin(
            cashflow_id=f"{spec.cashflow_id_prefix}-{snap.period_id}",
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            holder=spec.holder,
            clearing_house=spec.clearing_house,
            settlement_date=snap.settlement_date,
            payment_date=snap.payment_date,
            opening_position=open_pos,
            previous_settlement_price=prev_s,
            current_settlement_price=snap.settlement_price,
            contract_multiplier=spec.contract_multiplier,
            trades=snap.trades,
            cashflow_type=cf_type,
            economic_purpose=EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
            perspective_party=persp,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=replace(spec.metadata, attributes=attrs),
        )
        variation_flows.append(vm_res.cashflow)
        cumulative_settled += vm_res.total_signed_variation
        position = vm_res.closing_position
        prev_price = snap.settlement_price

        # Optional physical delivery monetary payment at expiry (separate from physical transfer & MTM)
        if snap.kind is FuturesSettlementKind.FINAL_EXPIRY and snap.physical_delivery_contracts is not None:
            deliv_contracts = snap.physical_delivery_contracts
            if deliv_contracts != Decimal("0"):
                # Long (>0) pays EDSP * |N| * M to receive commodity; Short (<0) receives EDSP * |N| * M
                payer, receiver = (
                    (spec.holder, spec.clearing_house)
                    if deliv_contracts > Decimal("0")
                    else (spec.clearing_house, spec.holder)
                )
                deliv_qty = abs(deliv_contracts) * spec.contract_multiplier
                deliv_attrs = dict(spec.metadata.attributes)
                deliv_attrs["delivery_contracts"] = str(deliv_contracts)
                deliv_attrs["edsp"] = str(snap.settlement_price)
                if snap.physical_obligation_id is not None:
                    deliv_attrs["physical_obligation_id"] = str(snap.physical_obligation_id)
                deliv_cf = build_fixed_cashflow(
                    FixedCashFlowSpec(
                        cashflow_id=f"{spec.cashflow_id_prefix}-{snap.period_id}-DELIV",
                        instrument_id=spec.instrument_id,
                        currency=spec.currency,
                        payer=payer,
                        receiver=receiver,
                        payment_date=snap.physical_delivery_payment_date or snap.payment_date,
                        determination_date=snap.settlement_date,
                        fixed_price=snap.settlement_price,
                        quantity=deliv_qty,
                        cashflow_type=CashFlowType.DELIVERY_PAYMENT,
                        economic_purpose=EconomicPurpose.PURCHASE_CONSIDERATION,
                        leg_id=spec.leg_id,
                        obligation_id=snap.physical_obligation_id or spec.obligation_id,
                        precision_policy=spec.precision_policy,
                        provenance=spec.provenance,
                        metadata=replace(spec.metadata, attributes=deliv_attrs),
                    ),
                    perspective_party=persp,
                )
                delivery_flows.append(deliv_cf)

    return FuturesSettlementSeriesResult(
        cashflows=tuple(variation_flows),
        delivery_cashflows=tuple(delivery_flows),
        cumulative_variation_settled=cumulative_settled,
        additional_cumulative_expiry_payoff=Decimal("0"),
        closing_position=position,
    )
