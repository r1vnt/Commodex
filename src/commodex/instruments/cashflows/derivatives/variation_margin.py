"""Derivative-specific variation margin wrapper delegating strictly to ``cashflows.margin.variation_margin``."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..margin.classification import ClearingArrangementKind, MarginSettlementModel
from ..margin.variation_margin import TradeFill, VariationMarginResult
from ..margin.variation_margin import calculate_settlement_correction as _margin_settlement_correction
from ..margin.variation_margin import calculate_variation_margin as _margin_variation_margin
from ..metadata import CashFlowMetadata
from ..references import PartyReference

__all__ = (
    "TradeFill",
    "VariationMarginResult",
    "calculate_variation_margin",
    "calculate_settlement_correction",
)


def calculate_variation_margin(
    *,
    cashflow_id: CashFlowId | str,
    instrument_id: InstrumentId | str,
    currency: CurrencyCode | str,
    holder: PartyReference,
    clearing_house: PartyReference,
    settlement_date: date,
    payment_date: date | None,
    opening_position: Decimal,
    previous_settlement_price: Decimal | None,
    current_settlement_price: Decimal,
    contract_multiplier: Decimal = Decimal("1"),
    trades: Sequence[TradeFill] = (),
    settlement_model: MarginSettlementModel = MarginSettlementModel.SETTLED_TO_MARKET,
    clearing_arrangement: ClearingArrangementKind = ClearingArrangementKind.CENTRALLY_CLEARED,
    cashflow_type: CashFlowType = CashFlowType.VARIATION_MARGIN,
    economic_purpose: EconomicPurpose | None = None,
    perspective_party: PartyReference | str | None = None,
    leg_id: LegId | str | None = None,
    obligation_id: ObligationId | str | None = None,
    precision_policy: AmountPrecisionPolicy | None = None,
    provenance: AmountProvenance | None = None,
    metadata: CashFlowMetadata | None = None,
) -> VariationMarginResult:
    """Delegate derivative daily/intraday variation settlement to ``margin.variation_margin``."""
    return _margin_variation_margin(
        cashflow_id=cashflow_id,
        instrument_id=instrument_id,
        currency=currency,
        holder=holder,
        counterparty_or_clearing_house=clearing_house,
        settlement_date=settlement_date,
        payment_date=payment_date,
        opening_position=opening_position,
        previous_settlement_price=previous_settlement_price,
        current_settlement_price=current_settlement_price,
        contract_multiplier=contract_multiplier,
        trades=trades,
        settlement_model=settlement_model,
        clearing_arrangement=clearing_arrangement,
        cashflow_type=cashflow_type,
        economic_purpose=economic_purpose,
        perspective_party=perspective_party,
        leg_id=leg_id,
        obligation_id=obligation_id,
        precision_policy=precision_policy,
        provenance=provenance,
        metadata=metadata,
    )


def calculate_settlement_correction(
    *,
    cashflow_id: CashFlowId | str,
    instrument_id: InstrumentId | str,
    currency: CurrencyCode | str,
    holder: PartyReference,
    clearing_house: PartyReference,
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
    """Delegate derivative settlement price corrections to ``margin.variation_margin``."""
    return _margin_settlement_correction(
        cashflow_id=cashflow_id,
        instrument_id=instrument_id,
        currency=currency,
        holder=holder,
        counterparty_or_clearing_house=clearing_house,
        settlement_date=settlement_date,
        payment_date=payment_date,
        position=position,
        prior_settlement_price=prior_settlement_price,
        corrected_settlement_price=corrected_settlement_price,
        contract_multiplier=contract_multiplier,
        settlement_model=settlement_model,
        perspective_party=perspective_party,
        precision_policy=precision_policy,
        provenance=provenance,
        metadata=metadata,
    )
