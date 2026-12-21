"""A supplied election selects an existing Payoffs conditional branch."""

from dataclasses import dataclass, replace
from datetime import datetime

from ....core.calendar.types import TimeInterval, UTCTimestamp
from ...payoffs.expressions import IfElse, Variable
from ..exceptions import SpotValidationError
from .formula import SpotPricingMethod, formula_price


@dataclass(frozen=True, slots=True, kw_only=True)
class PriceElection:
    choose_first: bool
    elected_at: datetime

    def __post_init__(self):
        if type(self.choose_first) is not bool:
            raise SpotValidationError("A price election must select one branch")
        object.__setattr__(self, "elected_at", UTCTimestamp(self.elected_at).value)


def elective_price(first, second, *, window: TimeInterval, **terms):
    if not isinstance(window, TimeInterval) or window.start.value >= window.end.value:
        raise SpotValidationError("Expected a nonempty election window")
    result = formula_price(IfElse(Variable("choose_first"), first, second),
                           method=SpotPricingMethod.ELECTION, **terms)
    return replace(result, parameters={
        **result.parameters, "election_window": (window.start.isoformat(), window.end.isoformat()),
    })
