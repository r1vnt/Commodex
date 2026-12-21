"""Typed identifiers for Commodex cashflows reusing Core, Specifications, Base, and Lifecycle IDs."""

from __future__ import annotations

from typing import Self

from ..base.types import CommodityId, ContractId, InstrumentId, LegId, ProductId
from ..lifecycle.types import LifecycleEventId
from ..specifications.identifiers import LocationId, SpecificationVersion, VenueId, _text

__all__ = (
    # Reused identifiers
    "InstrumentId",
    "LegId",
    "ContractId",
    "CommodityId",
    "ProductId",
    "LocationId",
    "VenueId",
    "SpecificationVersion",
    "LifecycleEventId",
    # Cashflow-specific identifiers
    "CashFlowId",
    "ObligationId",
    "TradeId",
    "TransactionId",
    "InvoiceId",
    "PaymentId",
    "SettlementId",
    "ClearingHouseId",
    "AgreementId",
    "CurrencyCode",
)


class _CashFlowIdentifier(str):
    __slots__ = ()
    _label: str = "identifier"

    def __new__(cls, value: str) -> Self:
        return super().__new__(cls, _text(value, cls._label))


class CashFlowId(_CashFlowIdentifier):
    __slots__ = ()
    _label = "CashFlowId"


class ObligationId(_CashFlowIdentifier):
    __slots__ = ()
    _label = "ObligationId"


class TradeId(_CashFlowIdentifier):
    __slots__ = ()
    _label = "TradeId"


class TransactionId(_CashFlowIdentifier):
    __slots__ = ()
    _label = "TransactionId"


class InvoiceId(_CashFlowIdentifier):
    __slots__ = ()
    _label = "InvoiceId"


class PaymentId(_CashFlowIdentifier):
    __slots__ = ()
    _label = "PaymentId"


class SettlementId(_CashFlowIdentifier):
    __slots__ = ()
    _label = "SettlementId"


class ClearingHouseId(_CashFlowIdentifier):
    __slots__ = ()
    _label = "ClearingHouseId"


class AgreementId(_CashFlowIdentifier):
    __slots__ = ()
    _label = "AgreementId"


class CurrencyCode(str):
    """Canonical 3-letter uppercase ISO-4217 currency code."""

    __slots__ = ()

    def __new__(cls, value: str) -> Self:
        code = _text(value, "CurrencyCode").upper()
        if len(code) != 3 or not code.isalpha():
            raise ValueError(f"CurrencyCode must be a 3-letter ISO currency code (got {value!r})")
        return super().__new__(cls, code)
