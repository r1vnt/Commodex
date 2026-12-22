"""Advance consideration due before contractual performance."""

from dataclasses import dataclass, replace
from datetime import date

from ...cashflows.money import Money
from ..exceptions import ForwardValidationError


@dataclass(frozen=True, slots=True)
class Prepayment:
    due_date: date
    amount: Money

    def __post_init__(self):
        if type(self.due_date) is not date or not isinstance(self.amount, Money) or self.amount.amount <= 0:
            raise ForwardValidationError("Supply an advance payment date and positive monetary amount")


def prepayment(contract, *, due_date, amount):
    """Declare a due amount. Actual payments require separately supplied evidence."""
    return replace(contract, advance=Prepayment(due_date, amount))
