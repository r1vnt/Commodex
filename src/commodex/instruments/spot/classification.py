"""Read each axis independently, preserving custom contractual labels."""

from dataclasses import dataclass

from .base import SpotInstrument, SpotTrade
from .enums import DeliveryTiming, ExecutionMethod, MarketType, PaymentMethod, PriceType, SpotSector, TradeDirection


@dataclass(frozen=True, slots=True, kw_only=True)
class SpotClassification:
    sector: SpotSector | None
    market: MarketType | None
    pricing: PriceType
    provisional: bool | None
    settlement: str | None
    delivery_mechanism: str | None
    delivery_timing: DeliveryTiming
    quantity_basis: str | None
    payment: PaymentMethod | None
    execution: ExecutionMethod | None
    direction: TradeDirection | None


def classify_spot(value: SpotInstrument | SpotTrade) -> SpotClassification:
    trade = value if isinstance(value, SpotTrade) else None
    instrument = trade.instrument if trade else value
    market = instrument.market_reference
    return SpotClassification(
        sector=instrument.sector, market=market.market_type if market else None,
        pricing=instrument.pricing_terms.price_type, provisional=instrument.pricing_terms.provisional_pricing,
        settlement=instrument.settlement_terms.settlement_method,
        delivery_mechanism=instrument.delivery_terms.delivery_mechanism or instrument.settlement_terms.delivery_mechanism,
        delivery_timing=instrument.conventions.delivery_timing, quantity_basis=instrument.quantity_terms.basis,
        payment=instrument.payment_method, execution=trade.execution_method if trade else None,
        direction=trade.direction if trade else None,
    )
