"""listing event selectors."""

from dataclasses import dataclass

from .contract_cycle import ContractCycleReference
from .prompt import PromptSpecification
from .tenor import ExplicitTenor, as_calendar_tenor
from .amendments import LifecycleRule
from .enums import LifecycleEvent


def listing(rule_id: str, **terms) -> LifecycleRule:
    return LifecycleRule(LifecycleEvent.LISTING, rule_id, **terms)


def first_trade(rule_id: str, **terms) -> LifecycleRule:
    return LifecycleRule(LifecycleEvent.FIRST_TRADE, rule_id, **terms)


def last_trade(rule_id: str, **terms) -> LifecycleRule:
    return LifecycleRule(LifecycleEvent.LAST_TRADE, rule_id, **terms)


@dataclass(frozen=True, slots=True)
class ListingSpecification:
    """One Calendar cycle, a prompt, or explicitly supplied contract maturities."""

    cycle: ContractCycleReference | None = None
    prompt: PromptSpecification | None = None
    tenors: tuple[ExplicitTenor, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "tenors", tuple(self.tenors))
        if sum((self.cycle is not None, self.prompt is not None, bool(self.tenors))) != 1:
            raise ValueError("Select exactly one listing source")
        if self.cycle is not None and not isinstance(self.cycle, ContractCycleReference):
            raise TypeError("Expected ContractCycleReference")
        if self.prompt is not None and not isinstance(self.prompt, PromptSpecification):
            raise TypeError("Expected PromptSpecification")
        for tenor in self.tenors:
            as_calendar_tenor(tenor)

    def resolve(self, product_id, **context):
        if self.cycle:
            return self.cycle.generate(product_id, **context)
        if self.prompt:
            return (self.prompt.resolve(product_id=product_id, **context),)
        return tuple(as_calendar_tenor(t) for t in self.tenors)
