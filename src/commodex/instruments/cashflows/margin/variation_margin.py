"""Canonical variation margin engine owned by ``cashflows/margin/``.

Handles daily and intraday variation transfers under both Settled-to-Market (STM) and
Collateralised-to-Market (CTM) arrangements, bilateral and centrally cleared, cash and non-cash CTM
collateral. ``derivatives/variation_margin.py`` invokes this module rather than duplicating logic.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal

from ...specifications.identifiers import _text
from ..amounts import AmountPrecisionPolicy, AmountProvenance, KnownAmount, ZeroAmount
from ..base import CashFlow
from ..direction import resolve_signed_obligation
from ..enums import CalculationStatus, CashFlowStatus, CashFlowType, EconomicPurpose, ObligationStatus
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from ..status import CashFlowState
from .classification import (
    ClearingArrangementKind,
    CollateralAssetKind,
    CollateralSegregationKind,
    MarginSettlementModel,
    MarginTypeKind,
    economic_purpose_for_margin,
)
from .collateral import CollateralActionKind, NonCashCollateralObligation

__all__ = (
    "TradeFill",
    "VariationMarginResult",
    "VariationMarginTransferSpec",
    "VariationMarginTransferOutcome",
    "calculate_variation_margin",
    "calculate_settlement_correction",
    "build_variation_margin_transfer",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class TradeFill:
    """Single intraday or opening/closing trade fill (``quantity_delta > 0`` buys, ``< 0`` sells)."""

    trade_id: str
    quantity_delta: Decimal
    trade_price: Decimal
    executed_at: datetime | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "trade_id", _text(self.trade_id, "trade_id"))
        object.__setattr__(self, "quantity_delta", _exact_decimal(self.quantity_delta, "quantity_delta"))
        object.__setattr__(self, "trade_price", _exact_decimal(self.trade_price, "trade_price"))


@dataclass(frozen=True, slots=True, kw_only=True)
class VariationMarginResult:
    """Decomposed variation-margin calculation outcome for a single daily or intraday period."""

    opening_position: Decimal
    closing_position: Decimal
    previous_settlement_price: Decimal | None
    current_settlement_price: Decimal
    contract_multiplier: Decimal
    open_position_mtm: Decimal
    intraday_trade_mtm: Decimal
    total_signed_variation: Decimal
    settlement_model: MarginSettlementModel
    cashflow: CashFlow


def calculate_variation_margin(
    *,
    cashflow_id: CashFlowId | str,
    instrument_id: InstrumentId | str,
    currency: CurrencyCode | str,
    holder: PartyReference,
    counterparty_or_clearing_house: PartyReference,
    settlement_date: date,
    payment_date: date | None,
    opening_position: Decimal,
    previous_settlement_price: Decimal | None,
    current_settlement_price: Decimal,
    contract_multiplier: Decimal = Decimal("1"),
    trades: Sequence[TradeFill] = (),
    settlement_model: MarginSettlementModel = MarginSettlementModel.SETTLED_TO_MARKET,
    clearing_arrangement: ClearingArrangementKind = ClearingArrangementKind.CENTRALLY_CLEARED,
    segregation: CollateralSegregationKind = CollateralSegregationKind.NON_SEGREGATED,
    cashflow_type: CashFlowType = CashFlowType.VARIATION_MARGIN,
    economic_purpose: EconomicPurpose | None = None,
    perspective_party: PartyReference | str | None = None,
    leg_id: LegId | str | None = None,
    obligation_id: ObligationId | str | None = None,
    precision_policy: AmountPrecisionPolicy | None = None,
    provenance: AmountProvenance | None = None,
    metadata: CashFlowMetadata | None = None,
) -> VariationMarginResult:
    """Compute canonical mark-to-market variation transfer for unchanged, opened, reduced, or reversed positions.

    Formula:
        ``C_t = N_open * M * (S_t - S_{t-1}) + sum_k q_k * M * (S_t - P_k)``

    Positive ``C_t`` means ``counterparty_or_clearing_house`` pays ``holder``; negative reverses.
    Under STM -> ``EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT``;
    under CTM -> ``EconomicPurpose.COLLATERAL_MOVEMENT``.
    """
    ccy = CurrencyCode(str(currency))
    n_open = _exact_decimal(opening_position, "opening_position")
    s_curr = _exact_decimal(current_settlement_price, "current_settlement_price")
    mult = _exact_decimal(contract_multiplier, "contract_multiplier")
    if mult <= Decimal("0"):
        raise ValueError(f"contract_multiplier must be > 0 (got {mult})")

    if n_open != Decimal("0") and previous_settlement_price is None:
        raise ValueError("previous_settlement_price is required when opening_position != 0")
    s_prev = (
        _exact_decimal(previous_settlement_price, "previous_settlement_price")
        if previous_settlement_price is not None
        else None
    )

    sm = (
        settlement_model
        if isinstance(settlement_model, MarginSettlementModel)
        else MarginSettlementModel(str(settlement_model))
    )
    clr = (
        clearing_arrangement
        if isinstance(clearing_arrangement, ClearingArrangementKind)
        else ClearingArrangementKind(str(clearing_arrangement))
    )
    seg = (
        segregation
        if isinstance(segregation, CollateralSegregationKind)
        else CollateralSegregationKind(str(segregation))
    )

    open_mtm = n_open * mult * (s_curr - s_prev) if (n_open != Decimal("0") and s_prev is not None) else Decimal("0")
    trade_mtm = Decimal("0")
    n_close = n_open
    for fill in trades:
        if not isinstance(fill, TradeFill):
            raise TypeError(f"Expected TradeFill, got {type(fill).__name__}")
        n_close += fill.quantity_delta
        trade_mtm += fill.quantity_delta * mult * (s_curr - fill.trade_price)

    total = open_mtm + trade_mtm
    if precision_policy is not None:
        sign = Decimal("-1") if total < Decimal("0") else Decimal("1")
        total = sign * precision_policy.apply(abs(total))

    obl = resolve_signed_obligation(
        total,
        str(ccy),
        nominal_payer=counterparty_or_clearing_house,
        nominal_receiver=holder,
    )
    persp = perspective_party if perspective_party is not None else holder
    direction = obl.direction_for(persp)

    known_inputs = {
        "opening_position": n_open,
        "closing_position": n_close,
        "previous_settlement_price": s_prev,
        "current_settlement_price": s_curr,
        "contract_multiplier": mult,
        "open_position_mtm": open_mtm,
        "intraday_trade_mtm": trade_mtm,
        "settlement_model": sm.value,
    }
    if obl.magnitude == Decimal("0"):
        cf_amt: KnownAmount | ZeroAmount = ZeroAmount(
            currency=ccy,
            reason="zero_variation_margin",
            formula="C_t = N_open * M * (S_t - S_{t-1}) + sum(q_k * M * (S_t - P_k))",
            known_inputs=known_inputs,
            precision_policy=precision_policy,
            provenance=provenance,
        )
        state = CashFlowState(
            calculation_status=CalculationStatus.DETERMINED,
            obligation_status=ObligationStatus.EXTINGUISHED,
        )
    else:
        cf_amt = KnownAmount(
            value=obl.magnitude,
            currency=ccy,
            formula="C_t = N_open * M * (S_t - S_{t-1}) + sum(q_k * M * (S_t - P_k))",
            known_inputs=known_inputs,
            precision_policy=precision_policy,
            provenance=provenance,
        )
        state = CashFlowState(calculation_status=CalculationStatus.DETERMINED)

    resolved_ep = (
        economic_purpose
        if economic_purpose is not None
        else economic_purpose_for_margin(MarginTypeKind.VARIATION_MARGIN, sm)
    )
    base_meta = metadata or CashFlowMetadata()
    attrs = dict(base_meta.attributes)
    attrs["opening_position"] = str(n_open)
    attrs["closing_position"] = str(n_close)
    attrs["margin_settlement_model"] = sm.value
    attrs["clearing_arrangement"] = clr.value
    attrs["collateral_segregation"] = seg.value

    cf = CashFlow(
        cashflow_id=CashFlowId(str(cashflow_id)),
        instrument_id=InstrumentId(str(instrument_id)),
        cashflow_type=cashflow_type,
        amount=cf_amt,
        currency=ccy,
        direction=direction,
        payment_date=payment_date,
        determination_date=settlement_date,
        payer=obl.payer,
        receiver=obl.receiver,
        leg_id=LegId(str(leg_id)) if leg_id is not None else None,
        obligation_id=ObligationId(str(obligation_id)) if obligation_id is not None else None,
        economic_purpose=resolved_ep,
        status=CashFlowStatus.CONFIRMED,
        state=state,
        metadata=replace(base_meta, attributes=attrs),
    )
    return VariationMarginResult(
        opening_position=n_open,
        closing_position=n_close,
        previous_settlement_price=s_prev,
        current_settlement_price=s_curr,
        contract_multiplier=mult,
        open_position_mtm=open_mtm,
        intraday_trade_mtm=trade_mtm,
        total_signed_variation=total,
        settlement_model=sm,
        cashflow=cf,
    )


def calculate_settlement_correction(
    *,
    cashflow_id: CashFlowId | str,
    instrument_id: InstrumentId | str,
    currency: CurrencyCode | str,
    holder: PartyReference,
    counterparty_or_clearing_house: PartyReference,
    settlement_date: date,
    payment_date: date | None,
    position: Decimal,
    prior_settlement_price: Decimal,
    corrected_settlement_price: Decimal,
    contract_multiplier: Decimal = Decimal("1"),
    settlement_model: MarginSettlementModel = MarginSettlementModel.SETTLED_TO_MARKET,
    perspective_party: PartyReference | str | None = None,
    precision_policy: AmountPrecisionPolicy | None = None,
    provenance: AmountProvenance | None = None,
    metadata: CashFlowMetadata | None = None,
) -> CashFlow:
    """Compute incremental variation correction ``N * M * (S_corrected - S_prior)``."""
    res = calculate_variation_margin(
        cashflow_id=cashflow_id,
        instrument_id=instrument_id,
        currency=currency,
        holder=holder,
        counterparty_or_clearing_house=counterparty_or_clearing_house,
        settlement_date=settlement_date,
        payment_date=payment_date,
        opening_position=position,
        previous_settlement_price=prior_settlement_price,
        current_settlement_price=corrected_settlement_price,
        contract_multiplier=contract_multiplier,
        settlement_model=settlement_model,
        cashflow_type=CashFlowType.ADJUSTMENT,
        economic_purpose=EconomicPurpose.REFUND_OR_CORRECTION,
        perspective_party=perspective_party,
        precision_policy=precision_policy,
        provenance=provenance,
        metadata=metadata,
    )
    return res.cashflow


@dataclass(frozen=True, slots=True, kw_only=True)
class VariationMarginTransferSpec:
    """Externally supplied portfolio/CSA variation margin delta (STM or CTM, cash or non-cash CTM)."""

    transfer_id: str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    party_a: PartyReference
    party_b: PartyReference
    determination_date: date
    payment_or_delivery_date: date | None
    signed_variation_for_party_a: Decimal
    settlement_model: MarginSettlementModel = MarginSettlementModel.COLLATERALISED_TO_MARKET
    clearing_arrangement: ClearingArrangementKind = ClearingArrangementKind.BILATERAL
    segregation: CollateralSegregationKind = CollateralSegregationKind.NON_SEGREGATED
    asset_kind: CollateralAssetKind = CollateralAssetKind.CASH
    asset_identifier: str | None = None
    quantity_or_par_value: Decimal | None = None
    minimum_transfer_amount: Decimal = Decimal("0")
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "transfer_id", _text(self.transfer_id, "transfer_id"))
        object.__setattr__(self, "currency", CurrencyCode(str(self.currency)))
        object.__setattr__(
            self,
            "signed_variation_for_party_a",
            _exact_decimal(self.signed_variation_for_party_a, "signed_variation_for_party_a"),
        )
        mta = _exact_decimal(self.minimum_transfer_amount, "minimum_transfer_amount")
        if mta < Decimal("0"):
            raise ValueError("minimum_transfer_amount must be >= 0")
        object.__setattr__(self, "minimum_transfer_amount", mta)
        sm = (
            self.settlement_model
            if isinstance(self.settlement_model, MarginSettlementModel)
            else MarginSettlementModel(str(self.settlement_model))
        )
        ak = self.asset_kind if isinstance(self.asset_kind, CollateralAssetKind) else CollateralAssetKind(str(self.asset_kind))
        if sm is MarginSettlementModel.SETTLED_TO_MARKET and not ak.is_cash:
            raise ValueError("SETTLED_TO_MARKET variation settlement must be denominated in CASH")
        object.__setattr__(self, "settlement_model", sm)
        object.__setattr__(self, "asset_kind", ak)


@dataclass(frozen=True, slots=True, kw_only=True)
class VariationMarginTransferOutcome:
    """Result of a supplied variation-margin delta (below MTA produces no transfer)."""

    below_mta: bool
    cashflow: CashFlow | None = None
    non_cash_obligation: NonCashCollateralObligation | None = None


def build_variation_margin_transfer(
    spec: VariationMarginTransferSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> VariationMarginTransferOutcome:
    """Translate an externally supplied VM delta into an STM/CTM cashflow or non-cash CTM collateral obligation."""
    if not isinstance(spec, VariationMarginTransferSpec):
        raise TypeError("Expected VariationMarginTransferSpec")
    if abs(spec.signed_variation_for_party_a) < spec.minimum_transfer_amount or spec.signed_variation_for_party_a == Decimal("0"):
        return VariationMarginTransferOutcome(
            below_mta=abs(spec.signed_variation_for_party_a) > Decimal("0"),
            cashflow=None,
            non_cash_obligation=None,
        )

    # Positive signed_variation_for_party_a => party_b delivers/pays to party_a
    obl = resolve_signed_obligation(
        spec.signed_variation_for_party_a,
        str(spec.currency),
        nominal_payer=spec.party_b,
        nominal_receiver=spec.party_a,
    )
    if not spec.asset_kind.is_cash:
        ncc = NonCashCollateralObligation(
            obligation_id=ObligationId(f"VM-NCC-{spec.transfer_id}"),
            instrument_id=InstrumentId(str(spec.instrument_id)),
            margin_type=MarginTypeKind.VARIATION_MARGIN,
            action=CollateralActionKind.POST,
            asset_kind=spec.asset_kind,
            asset_identifier=spec.asset_identifier or f"VM:{spec.asset_kind.value}:{spec.transfer_id}",
            quantity_or_par_value=spec.quantity_or_par_value or obl.magnitude,
            supplied_collateral_value=obl.magnitude,
            valuation_currency=spec.currency,
            deliverer=obl.payer,
            receiver=obl.receiver,
            due_date=spec.payment_or_delivery_date,
            segregation=spec.segregation,
            clearing_arrangement=spec.clearing_arrangement,
        )
        return VariationMarginTransferOutcome(below_mta=False, cashflow=None, non_cash_obligation=ncc)

    res = calculate_variation_margin(
        cashflow_id=spec.transfer_id,
        instrument_id=spec.instrument_id,
        currency=spec.currency,
        holder=spec.party_a,
        counterparty_or_clearing_house=spec.party_b,
        settlement_date=spec.determination_date,
        payment_date=spec.payment_or_delivery_date,
        opening_position=Decimal("1"),
        previous_settlement_price=Decimal("0"),
        current_settlement_price=spec.signed_variation_for_party_a,
        contract_multiplier=Decimal("1"),
        settlement_model=spec.settlement_model,
        clearing_arrangement=spec.clearing_arrangement,
        segregation=spec.segregation,
        perspective_party=perspective_party if perspective_party is not None else spec.party_a,
        precision_policy=spec.precision_policy,
        provenance=spec.provenance,
        metadata=spec.metadata,
    )
    return VariationMarginTransferOutcome(below_mta=False, cashflow=res.cashflow, non_cash_obligation=None)
