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
    corrects_period_id: str | None = None  # CORRECTION: the settled period whose price is revised

    def __post_init__(self) -> None:
        object.__setattr__(self, "period_id", _text(self.period_id, "period_id"))
        if self.corrects_period_id is not None:
            if self.kind != FuturesSettlementKind.CORRECTION and str(self.kind) != "correction":
                raise ValueError("corrects_period_id is only given on a CORRECTION period")
            object.__setattr__(self, "corrects_period_id", _text(self.corrects_period_id, "corrects_period_id"))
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


@dataclass(frozen=True, slots=True, kw_only=True)
class _SettledPeriod:
    period_id: str
    opening_position: Decimal
    closing_position: Decimal
    settlement_price: Decimal
    prior_price: Decimal | None


def generate_futures_settlement_cashflows(
    spec: FuturesCashFlowSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> FuturesSettlementSeriesResult:
    """Generate incremental daily/intraday/final/correction/delivery futures settlement cashflows.

    Never pays the full cumulative futures payoff again at expiry once daily MTM periods have settled.

    A CORRECTION revises the price of the period named by ``corrects_period_id``
    (the latest settled period when omitted). It pays the position held at
    that period's close times the price change, and, when a later period has
    already settled from the old price, reverses that at the later period's
    opening position. The carried price changes only when the corrected period
    is the latest one.
    """
    if not isinstance(spec, FuturesCashFlowSpec):
        raise TypeError(f"Expected FuturesCashFlowSpec, got {type(spec).__name__}")

    persp = perspective_party if perspective_party is not None else spec.holder
    position = spec.initial_position
    prev_price = spec.initial_settlement_price
    cumulative_settled = Decimal("0")
    variation_flows: list[CashFlow] = []
    delivery_flows: list[CashFlow] = []
    settled: list[_SettledPeriod] = []

    for snap in spec.periods:
        open_pos = snap.opening_position if snap.opening_position is not None else position
        prev_s = snap.previous_settlement_price if snap.previous_settlement_price is not None else prev_price

        if snap.kind is FuturesSettlementKind.CORRECTION:
            target_id = snap.corrects_period_id or (settled[-1].period_id if settled else None)
            index = next((i for i, rec in enumerate(settled) if rec.period_id == target_id), None)
            if index is None:
                raise ValueError(
                    f"Correction {snap.period_id!r} names unknown or unsettled period {target_id!r}")
            target = settled[index]
            old_price = target.settlement_price
            if snap.prior_settled_price_for_correction is not None and snap.prior_settled_price_for_correction != old_price:
                raise ValueError(
                    f"Correction {snap.period_id!r}: prior price {snap.prior_settled_price_for_correction} does not "
                    f"match the price {old_price} currently settled for {target_id!r}")
            new_price = snap.settlement_price
            # 1. The corrected period, at the position held at its close.
            adjustments = [(f"{spec.cashflow_id_prefix}-{snap.period_id}-CORR", target.closing_position,
                            old_price, new_price, target_id)]
            # 2. The following settled period used the old price as its prior; reverse that at its opening position.
            following = settled[index + 1] if index + 1 < len(settled) else None
            if following is not None and following.prior_price == old_price:
                settled[index + 1] = replace(following, prior_price=new_price)
                adjustments.append((f"{spec.cashflow_id_prefix}-{snap.period_id}-CORR-NEXT",
                                    following.opening_position, new_price, old_price, following.period_id))
            for cashflow_id, position_used, prior_price, corrected_price, adjusted in adjustments:
                delta_signed = position_used * spec.contract_multiplier * (corrected_price - prior_price)
                if not delta_signed:
                    continue
                corr_attrs = dict(spec.metadata.attributes)
                corr_attrs.update({"futures_settlement_kind": FuturesSettlementKind.CORRECTION.value,
                                   "corrects_period_id": str(target_id), "adjusts_period_id": str(adjusted)})
                variation_flows.append(calculate_settlement_correction(
                    cashflow_id=cashflow_id,
                    instrument_id=spec.instrument_id,
                    currency=spec.currency,
                    holder=spec.holder,
                    clearing_house=spec.clearing_house,
                    settlement_date=snap.settlement_date,
                    payment_date=snap.payment_date,
                    position=position_used,
                    prior_settlement_price=prior_price,
                    corrected_settlement_price=corrected_price,
                    contract_multiplier=spec.contract_multiplier,
                    perspective_party=persp,
                    precision_policy=spec.precision_policy,
                    provenance=spec.provenance,
                    metadata=replace(spec.metadata, attributes=corr_attrs),
                ))
                cumulative_settled += delta_signed
            settled[index] = replace(target, settlement_price=new_price)
            # 3. The carried price moves only when the latest settled period was corrected.
            if index == len(settled) - 1:
                prev_price = new_price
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
        settled.append(_SettledPeriod(period_id=snap.period_id, opening_position=open_pos,
                                      closing_position=vm_res.closing_position,
                                      settlement_price=snap.settlement_price, prior_price=prev_s))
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
