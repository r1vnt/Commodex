"""Physical market conventions apply independently of execution channel."""

from dataclasses import dataclass

from ..contracts import SpotContract
from ..contracts.commodity import references
from ..enums import SpotContractType
from ..exceptions import SpotValidationError
from ..references import MarketReference


@dataclass(frozen=True, slots=True, kw_only=True)
class PhysicalMarket:
    contract: SpotContract
    market: MarketReference
    rule_references: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.contract, SpotContract) or self.contract.instrument.contract_type != SpotContractType.PHYSICAL:
            raise SpotValidationError("A physical spot contract is required")
        if not isinstance(self.market, MarketReference) or self.contract.instrument.market_reference not in (None, self.market):
            raise SpotValidationError("Expected the applicable physical market reference")
        object.__setattr__(self, "rule_references", references(self.rule_references, "physical market rule"))

    @property
    def conventions(self):
        return self.contract.instrument.conventions
