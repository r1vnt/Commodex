"""Supplied spot executions bound to the original contract and market rules."""

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import ClassVar

from ....core.calendar.types import UTCTimestamp
from ....core.conventions.trade.execution import ExecutionConvention
from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ..base import SpotTrade
from ..contracts import SpotContract
from ..contracts.commodity import references
from ..enums import ExecutionMethod
from ..exceptions import SpotValidationError
from ..identifiers import TransactionId
from ..references import InstrumentReference


@dataclass(frozen=True, slots=True, kw_only=True)
class ExecutionRecord:
    """External execution evidence in the referenced contract's quantity and quotation units."""

    transaction_id: TransactionId
    instrument: InstrumentReference
    source_id: str
    executed_at: datetime
    convention: ExecutionConvention
    quantity: Decimal
    execution_price: Decimal | None = None
    rule_references: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.instrument, InstrumentReference) or not isinstance(self.convention, ExecutionConvention):
            raise TypeError("Supply an instrument reference and an execution convention")
        object.__setattr__(self, "transaction_id", TransactionId(self.transaction_id))
        object.__setattr__(self, "source_id", _text(self.source_id, "source"))
        object.__setattr__(self, "quantity", _exact_decimal(self.quantity, "execution quantity"))
        if self.quantity <= 0:
            raise SpotValidationError("Execution quantity must be positive")
        if self.execution_price is not None:
            object.__setattr__(self, "execution_price", _exact_decimal(self.execution_price, "execution price"))
        object.__setattr__(self, "executed_at", UTCTimestamp(self.executed_at).value)
        object.__setattr__(self, "rule_references", references(self.rule_references, "execution rule"))


@dataclass(frozen=True, slots=True, kw_only=True)
class MarketExecution:
    methods: ClassVar[tuple[ExecutionMethod, ...]] = ()
    contract: SpotContract
    record: ExecutionRecord

    def __post_init__(self):
        if not isinstance(self.contract, SpotContract) or not isinstance(self.record, ExecutionRecord):
            raise TypeError("Expected a spot contract and execution record")
        if self.contract.award:
            raise SpotValidationError("Use the auction or tender allocation for an awarded contract")
        instrument = self.contract.instrument
        ref = self.record.instrument
        if (ref.instrument_id != instrument.instrument_id or ref.version not in (None, instrument.version)
                or ref.specification_reference not in (None, instrument.specification)):
            raise SpotValidationError("Execution refers to another instrument or revision")
        if instrument.dates and instrument.dates.execution_timestamp is not None:
            if UTCTimestamp(instrument.dates.execution_timestamp).value != self.record.executed_at:
                raise SpotValidationError("Execution timestamp conflicts with the instrument")
        electronic = self.contract.electronic
        if electronic and electronic.transaction_id != self.record.transaction_id:
            raise SpotValidationError("Platform transaction differs from supplied execution")
        venue = self.record.convention.venue_id
        market = instrument.market_reference
        if venue and ((market and market.venue_id not in (None, venue))
                      or (self.contract.exchange and self.contract.exchange.venue_id != venue)):
            raise SpotValidationError("Execution venue conflicts with the contract")
        if self.record.quantity != self.contract.quantity:
            raise SpotValidationError("Execution quantity differs from the contract")
        price = instrument.pricing_terms.fixed_price
        if price is not None and self.record.execution_price not in (None, price):
            raise SpotValidationError("Execution price differs from the contract")
        method = self.record.convention.method
        if method not in self.methods:
            raise SpotValidationError("Incompatible execution method")

    def to_trade(self, *, trade_id, direction) -> SpotTrade:
        """Record supplied facts locally using contract price and quantity validation."""
        trade = self.contract.record_trade(trade_id=trade_id, direction=direction, execution_price=self.record.execution_price)
        return replace(trade, transaction_id=self.record.transaction_id, execution_method=self.record.convention.method)
