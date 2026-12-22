"""Carrying eligible quantities into future periods, as expiring quantity credits.

A :class:`CreditBank` holds dated credits (origin period, quantity, last
period it can be used in). Credits are used oldest first and expire after
their last period; nothing is lost silently, expired quantities are
recorded. Carry-forward rights (excess or untaken quantity moved to later
periods) and make-up rights both use it.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal

from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount

__all__ = ["CarryForwardRule", "CreditBank", "QuantityCredit", "carry_forward"]


@dataclass(frozen=True, slots=True)
class QuantityCredit:
    credit_id: str
    origin: str
    quantity: QuantityAmount
    expires_after: str
    used: QuantityAmount | None = None
    expired: QuantityAmount | None = None

    @property
    def available(self) -> QuantityAmount:
        gone = QuantityAmount.zero(self.quantity.unit)
        for part in (self.used, self.expired):
            if part is not None:
                gone = gone + part
        return self.quantity - gone


@dataclass(frozen=True, slots=True)
class CreditBank:
    """Expiring quantity credits over an ordered list of period labels."""

    periods: tuple[str, ...]
    unit: str
    credits: tuple[QuantityCredit, ...] = ()
    log: tuple[tuple[str, str, str, QuantityAmount], ...] = ()

    def __post_init__(self):
        periods = tuple(_text(p, "period") for p in self.periods)
        if len(set(periods)) != len(periods) or not periods:
            raise ForwardValidationError("Bank periods must be unique and non-empty")
        object.__setattr__(self, "periods", periods)

    def index(self, period: str) -> int:
        if period not in self.periods:
            raise ForwardValidationError(f"Unknown period {period!r}")
        return self.periods.index(period)

    def available(self, period: str) -> QuantityAmount:
        """Credits usable in ``period``: created earlier and not yet expired."""
        i = self.index(period)
        total = QuantityAmount.zero(self.unit)
        for credit in self.credits:
            if self.index(credit.origin) < i <= self.index(credit.expires_after):
                total = total + credit.available
        return total

    def add(self, credit_id: str, origin: str, quantity: QuantityAmount, *, lifetime: int | None) -> CreditBank:
        """Credit created in ``origin`` and usable for ``lifetime`` later periods (``None``: to contract end)."""
        if quantity.unit != self.unit or quantity.magnitude < 0:
            raise ForwardValidationError(f"Credits must be non-negative amounts in {self.unit}")
        if quantity.is_zero():
            return self
        start = self.index(origin)
        last = len(self.periods) - 1 if lifetime is None else min(start + lifetime, len(self.periods) - 1)
        if last == start:
            return replace(self, log=(*self.log, ("forfeited", credit_id, origin, quantity)))
        credit = QuantityCredit(credit_id, origin, quantity, self.periods[last])
        return replace(self, credits=(*self.credits, credit), log=(*self.log, ("created", credit_id, origin, quantity)))

    def use(self, period: str, wanted: QuantityAmount) -> tuple[CreditBank, QuantityAmount]:
        """Use up to ``wanted`` of the credits available in ``period``, oldest first."""
        i = self.index(period)
        left, credits, log = wanted, [], list(self.log)
        for credit in self.credits:
            usable = self.index(credit.origin) < i <= self.index(credit.expires_after)
            take = min(credit.available.exact, left.exact) if usable else 0
            if take > 0:
                amount = QuantityAmount.from_fraction(take, self.unit)
                credit = replace(credit, used=amount if credit.used is None else credit.used + amount)
                left = left - amount
                log.append(("used", credit.credit_id, period, amount))
            credits.append(credit)
        bank = replace(self, credits=tuple(credits), log=tuple(log))
        return bank, wanted - left

    def expire(self, period: str) -> tuple[CreditBank, QuantityAmount]:
        """Expire credits whose last usable period is ``period``; returns the quantity lost."""
        lost, credits, log = QuantityAmount.zero(self.unit), [], list(self.log)
        for credit in self.credits:
            if credit.expires_after == period and not credit.available.is_zero():
                gone = credit.available
                credit = replace(credit, expired=gone if credit.expired is None else credit.expired + gone)
                lost = lost + gone
                log.append(("expired", credit.credit_id, period, gone))
            credits.append(credit)
        return replace(self, credits=tuple(credits), log=tuple(log)), lost


@dataclass(frozen=True, slots=True)
class CarryForwardRule:
    """How much quantity may be carried forward, and for how many periods."""

    max_periods: int | None = 1
    max_fraction: Decimal | None = None
    max_quantity: QuantityAmount | None = None

    def cap(self, base: QuantityAmount) -> QuantityAmount:
        """The most that may be carried from a period whose contracted quantity is ``base``."""
        caps = [base]
        if self.max_fraction is not None:
            caps.append(base.scaled(self.max_fraction))
        if self.max_quantity is not None:
            caps.append(base.compatible(self.max_quantity))
        return min(caps, key=lambda a: a.exact)


def carry_forward(bank: CreditBank, rule: CarryForwardRule, *, period: str, quantity: QuantityAmount,
                  base: QuantityAmount, credit_id: str | None = None) -> CreditBank:
    """Carry ``quantity`` out of ``period`` as a credit, within the rule's cap."""
    if quantity.exact > rule.cap(base).exact:
        raise ForwardValidationError(
            f"At most {rule.cap(base).magnitude} {base.unit} may be carried forward from {period}")
    return bank.add(credit_id or f"CF-{period}", period, quantity, lifetime=rule.max_periods)

