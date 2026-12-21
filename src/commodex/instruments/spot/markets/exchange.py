"""Organised exchange executions, including supplied block trades."""

from dataclasses import dataclass

from ..enums import ExecutionMethod
from ..exceptions import SpotValidationError
from .common import MarketExecution


@dataclass(frozen=True, slots=True, kw_only=True)
class ExchangeExecution(MarketExecution):
    methods = (ExecutionMethod.EXCHANGE, ExecutionMethod.BLOCK_TRADE)

    def __post_init__(self):
        MarketExecution.__post_init__(self)
        if self.contract.exchange is None:
            raise SpotValidationError("Supply exchange venue and rulebook terms")
        rule = self.record.convention
        if rule.method == ExecutionMethod.BLOCK_TRADE and not rule.supports_block_trades:
            raise SpotValidationError("Execution convention does not support block trades")
