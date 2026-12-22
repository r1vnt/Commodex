"""Externally supplied, versioned quantity tranches over contractual price alternatives."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from ....core.calendar.types import TimeInterval, UTCTimestamp
from ...cashflows.money import _exact_decimal
from ...payoffs.expressions import ContractParameter
from ...specifications.identifiers import _text
from ...spot.pricing import SpotPricingMethod, formula_price
from ..exceptions import ForwardValidationError


@dataclass(frozen=True, slots=True, kw_only=True)
class PriceElection:
    tranche_id: str
    party: str
    elected_at: datetime
    choice: str | None = None
    quantity: Decimal | None = None
    revision: int = 1

    def __post_init__(self):
        object.__setattr__(self, "tranche_id", _text(self.tranche_id, "tranche"))
        object.__setattr__(self, "elected_at", UTCTimestamp(self.elected_at).value)
        if type(self.revision) is not int or self.revision < 1 or self.party not in ("buyer", "seller"):
            raise ForwardValidationError("Invalid election party or revision")
        if self.choice is None:
            if self.quantity is not None or self.revision == 1:
                raise ForwardValidationError("Cancellation must supersede an existing tranche")
        else:
            object.__setattr__(self, "choice", _text(self.choice, "choice"))
            object.__setattr__(self, "quantity", _exact_decimal(self.quantity, "elected quantity"))
            if self.quantity <= 0:
                raise ForwardValidationError("Election quantity must be positive")


def election_price(choices, *, window: TimeInterval, controller, default=None,
                   allow_amendment=False, allow_cancellation=False, **bounds):
    """Each choice is a fixed quotation or a benchmark/window-specific price rule."""
    from .formula import bind_sources

    if not isinstance(window, TimeInterval) or window.is_empty() or controller not in ("buyer", "seller"):
        raise ForwardValidationError("Supply a party and nonempty election window")
    if not choices or (default is not None and default not in choices):
        raise ForwardValidationError("Supply eligible price choices and default")
    if type(allow_amendment) is not bool or type(allow_cancellation) is not bool:
        raise ForwardValidationError("Specify explicit election permissions")
    first = next(iter(choices.values()))
    unit = first.quotation_unit
    if any((p.currency, p.quotation_unit) != (first.currency, unit) for p in choices.values()):
        raise ForwardValidationError("Election prices require a common quotation")
    terms = formula_price(ContractParameter("elected_price", unit), currency=first.currency,
                          quotation_unit=unit, method=SpotPricingMethod.ELECTION, **bounds)
    return bind_sources(terms, choices, forward_election={
        "start": window.start.value.isoformat(), "end": window.end.value.isoformat(),
        "controller": controller, "default": default, "amend": allow_amendment, "cancel": allow_cancellation,
    })


def elected_weights(policy, choices, elections, cutoff, quantity):
    """A null choice cancels a tranche. Only decisions known at cutoff participate."""
    if cutoff is None:
        return {}, ("knowledge_time",)
    if quantity is None:
        return {}, ("payable_quantity",)
    quantity = _exact_decimal(quantity)
    if quantity <= 0:
        raise ForwardValidationError("Tranche pricing requires positive payable quantity")
    start, end = (datetime.fromisoformat(policy[k]) for k in ("start", "end"))
    records = {}
    for event in sorted(elections, key=lambda e: (e.elected_at, e.tranche_id, e.revision)):
        if event.elected_at > cutoff:
            continue
        if event.party != policy["controller"] or not start <= event.elected_at < end:
            raise ForwardValidationError("Unauthorised party or election outside window")
        previous = records.get(event.tranche_id)
        if event == previous:
            continue
        if event.revision != (previous.revision + 1 if previous else 1):
            raise ForwardValidationError("Conflicting or missing election revision")
        if previous and (previous.choice is None or not policy["cancel" if event.choice is None else "amend"]):
            raise ForwardValidationError("Election change not permitted")
        if event.choice is not None and event.choice not in choices:
            raise ForwardValidationError("Ineligible pricing choice")
        records[event.tranche_id] = event
        if sum(e.quantity for e in records.values() if e.choice is not None) > quantity:
            raise ForwardValidationError("Elections exceed payable quantity")
    weights = {}
    for event in records.values():
        if event.choice is not None:
            weights[event.choice] = weights.get(event.choice, 0) + event.quantity
    remaining = quantity - sum(weights.values())
    if remaining:
        default = policy["default"]
        if cutoff < end or default is None:
            return weights, ("price_election",)
        weights[default] = weights.get(default, 0) + remaining
    return weights, ()
