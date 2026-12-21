"""Private and brokered OTC confirmations."""

from dataclasses import dataclass

from ...specifications.identifiers import _text
from ..enums import ExecutionMethod
from ..exceptions import SpotValidationError
from .common import MarketExecution


@dataclass(frozen=True, slots=True, kw_only=True)
class OTCExecution(MarketExecution):
    methods = (ExecutionMethod.OTC, ExecutionMethod.VOICE_BROKER)
    broker_reference: str | None = None

    def __post_init__(self):
        MarketExecution.__post_init__(self)
        if not self.contract.otc:
            raise SpotValidationError("Supply OTC confirmation terms")
        if self.broker_reference is not None:
            object.__setattr__(self, "broker_reference", _text(self.broker_reference, "broker"))
        elif self.record.convention.method == ExecutionMethod.VOICE_BROKER:
            raise SpotValidationError("Voice brokerage requires a broker reference")
