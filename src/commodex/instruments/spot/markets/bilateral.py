"""Direct agreement between the two contractual parties."""

from dataclasses import dataclass

from ..enums import ExecutionMethod
from ..exceptions import SpotValidationError
from .common import MarketExecution


@dataclass(frozen=True, slots=True, kw_only=True)
class BilateralExecution(MarketExecution):
    methods = (ExecutionMethod.BILATERAL,)

    def __post_init__(self):
        MarketExecution.__post_init__(self)
        if self.contract.exchange or self.contract.electronic:
            raise SpotValidationError("Direct execution conflicts with exchange or platform evidence")
