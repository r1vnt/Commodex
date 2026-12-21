"""Shared identity types keep references compatible across instruments and payments."""

from ..cashflows.identifiers import ObligationId, TradeId, TransactionId
from ..specifications.identifiers import CommodityId, ContractId, InstrumentId, ProductId, VenueId

SpotProductId = ProductId
SpotContractId = ContractId
SpotTradeId = TradeId

__all__ = [
    "CommodityId", "ContractId", "InstrumentId", "ObligationId", "ProductId", "SpotContractId",
    "SpotProductId", "SpotTradeId", "TradeId", "TransactionId", "VenueId",
]
