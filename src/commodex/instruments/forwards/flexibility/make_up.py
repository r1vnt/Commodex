"""Make-up rights: recovering quantity already paid for under take-or-pay.

A shortfall paid under take-or-pay creates a make-up credit. In later
periods the buyer may take that quantity without paying again, usually only
once the period minimum has been taken, within a per-period cap, before the
credit expires. Credits live in a :class:`CreditBank`; expired credit is
recorded, not discarded silently. Built from the core
:class:`MakeUpRightsRule` where one exists.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ....core.conventions.contract import MakeUpRightsRule
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .carry_forward import CreditBank

__all__ = ["MakeUpTerms", "recover_make_up"]


@dataclass(frozen=True, slots=True)
class MakeUpTerms:
    """``lifetime`` later periods a credit can be used in (``None``: until contract end)."""

    lifetime: int | None = 1
    max_fraction_per_period: Decimal | None = None
    max_quantity_per_period: QuantityAmount | None = None
    requires_minimum_first: bool = True

    def __post_init__(self):
        if self.lifetime is not None and (type(self.lifetime) is not int or self.lifetime < 1):
            raise ForwardValidationError("A make-up lifetime must be at least one period")

    @classmethod
    def from_rule(cls, rule: MakeUpRightsRule) -> MakeUpTerms:
        if not rule.enabled:
            raise ForwardValidationError("Make-up rights are disabled in this rule")
        cap = None
        if rule.maximum_makeup_quantity_per_period is not None:
            cap = QuantityAmount(rule.maximum_makeup_quantity_per_period, rule.quantity_unit)
        lifetime = None if rule.expires_at_contract_end and not rule.carry_forward_periods else rule.carry_forward_periods
        return cls(lifetime, rule.maximum_makeup_fraction_per_period, cap, rule.requires_minimum_take_satisfied_first)

    def cap(self, minimum: QuantityAmount) -> QuantityAmount | None:
        caps = []
        if self.max_fraction_per_period is not None:
            caps.append(minimum.scaled(self.max_fraction_per_period))
        if self.max_quantity_per_period is not None:
            caps.append(minimum.compatible(self.max_quantity_per_period))
        return min(caps, key=lambda a: a.exact) if caps else None


def recover_make_up(bank: CreditBank, terms: MakeUpTerms, *, period: str, taken: QuantityAmount,
                    minimum: QuantityAmount) -> tuple[CreditBank, QuantityAmount]:
    """Make-up quantity recovered in ``period`` from what was taken."""
    eligible = taken - minimum if terms.requires_minimum_first else taken
    if eligible.magnitude <= 0:
        return bank, QuantityAmount.zero(taken.unit)
    cap = terms.cap(minimum)
    if cap is not None and cap.exact < eligible.exact:
        eligible = cap
    return bank.use(period, eligible)
