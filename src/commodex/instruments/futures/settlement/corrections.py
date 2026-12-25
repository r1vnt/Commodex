"""Corrections when a settlement price is revised after variation was struck.

A revision of period *k* from ``old`` to ``new``:

1. pays the holding at period *k*'s close times ``new - old``; and
2. if period *k+1* had already been struck from ``old`` as its prior price,
   reverses that at period *k+1*'s opening holding.

The price carried into later periods only changes when *k* is the latest
settled period: later periods pick up whichever version was known when they
were struck. Both adjustments are struck by the shared engine and keep links
to the period and price versions they correct.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ...cashflows.base import CashFlow
from ...cashflows.margin.variation_margin import calculate_settlement_correction
from ...cashflows.metadata import CashFlowMetadata
from ...cashflows.references import PartyReference
from ..base import FuturesInstrument
from .daily import settlement_model_for
from .prices import SettlementPrice

__all__ = [
    "SettlementCorrection",
    "strike_correction",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementCorrection:
    """The adjustments caused by one price revision, linked to the period it corrects."""

    correction_id: str
    corrected_period_id: str
    replaced: SettlementPrice
    revised: SettlementPrice
    closing_holding: int
    adjustment: CashFlow | None
    following_period_id: str | None = None
    following_opening: int = 0
    following_adjustment: CashFlow | None = None
    carried_price_changed: bool = False

    @property
    def cashflows(self) -> tuple[CashFlow, ...]:
        return tuple(cf for cf in (self.adjustment, self.following_adjustment) if cf is not None)

    @property
    def amount(self) -> Decimal:
        """Net amount received by the holder across both adjustments."""
        return sum((cf.signed_amount for cf in self.cashflows), Decimal(0))


def _strike(cashflow_id, instrument, holder, clearing_house, session, payment_date, position, prior, corrected,
            attributes):
    if not position or prior == corrected:
        return None
    economics = instrument.economics
    return calculate_settlement_correction(
        cashflow_id=cashflow_id, instrument_id=instrument.instrument_id, currency=economics.currency, holder=holder,
        counterparty_or_clearing_house=clearing_house, settlement_date=session, payment_date=payment_date,
        position=Decimal(position), prior_settlement_price=economics.settlement_price(prior),
        corrected_settlement_price=economics.settlement_price(corrected), contract_multiplier=economics.contract_size,
        settlement_model=settlement_model_for(instrument), perspective_party=holder,
        metadata=CashFlowMetadata(attributes=attributes))


def strike_correction(*, correction_id: str, instrument: FuturesInstrument, holder: PartyReference,
                      clearing_house: PartyReference, corrected_period_id: str, replaced: SettlementPrice,
                      revised: SettlementPrice, closing_holding: int, payment_date: date | None,
                      following_period_id: str | None = None, following_opening: int = 0,
                      carried_price_changed: bool = False) -> SettlementCorrection:
    """Strike the adjustments for ``revised`` replacing ``replaced``.

    Pass ``following_period_id`` only when that period was already struck
    from ``replaced``.
    """
    links = {"corrects_period_id": corrected_period_id, "replaced_version": str(replaced.version),
             "revised_version": str(revised.version), "revised_published_at": revised.published_at.isoformat(),
             "revised_received_at": revised.received_at.isoformat()}
    adjustment = _strike(f"{correction_id}-CORR", instrument, holder, clearing_house, revised.session, payment_date,
                         closing_holding, replaced.price, revised.price, {**links, "adjusts_period_id": corrected_period_id})
    following = None
    if following_period_id is not None:
        following = _strike(f"{correction_id}-CORR-NEXT", instrument, holder, clearing_house, revised.session,
                            payment_date, following_opening, revised.price, replaced.price,
                            {**links, "adjusts_period_id": following_period_id})
    return SettlementCorrection(correction_id=correction_id, corrected_period_id=corrected_period_id,
                                replaced=replaced, revised=revised, closing_holding=closing_holding,
                                adjustment=adjustment, following_period_id=following_period_id,
                                following_opening=following_opening, following_adjustment=following,
                                carried_price_changed=carried_price_changed)
