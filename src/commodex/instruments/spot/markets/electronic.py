"""Electronic platform evidence may accompany exchange or OTC terms."""

from dataclasses import dataclass

from ..enums import ExecutionMethod
from ..exceptions import SpotValidationError
from .common import MarketExecution


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectronicExecution(MarketExecution):
    methods = (ExecutionMethod.ELECTRONIC_PLATFORM,)

    def __post_init__(self):
        MarketExecution.__post_init__(self)
        if not self.contract.electronic:
            raise SpotValidationError("Supply platform and electronic transaction identifiers")
