"""Margin requirements, as supplied.

Initial and maintenance margin come from a clearing house or clearing member;
Commodex records them and never calculates them. Portfolio margin models,
stress scenarios and spread credits stay outside this package, so
``model_reference`` only names the model that produced a figure.

Requirements are versioned and carry both the time they take effect and the
time Commodex received them, so a call can be explained against exactly the
requirement known when it was made.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from ..exceptions import FuturesValidationError
from ..identifiers import AccountId
from ..types import exact_decimal

__all__ = [
    "MarginRequirement",
    "MarginRequirementBook",
    "MarginScope",
    "RequirementTotal",
]


class MarginScope(StrEnum):
    ACCOUNT = "account"  # a supplied total for the whole account
    PRODUCT = "product"
    CONTRACT = "contract"


def _aware(value, name):
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise FuturesValidationError(f"{name} must be a timezone-aware datetime")
    return value


@dataclass(frozen=True, slots=True, kw_only=True)
class MarginRequirement:
    """One supplied requirement: initial margin and the maintenance level that triggers a call."""

    requirement_id: str
    account_id: AccountId
    currency: str
    initial: Decimal
    maintenance: Decimal
    effective_at: datetime
    received_at: datetime
    source: str
    scope: MarginScope = MarginScope.ACCOUNT
    scope_id: str | None = None  # product or contract id for narrower scopes
    version: int = 1
    model_reference: str = ""

    def __post_init__(self):
        object.__setattr__(self, "account_id", AccountId(self.account_id))
        object.__setattr__(self, "scope", MarginScope(self.scope))
        initial = exact_decimal(self.initial, "initial")
        maintenance = exact_decimal(self.maintenance, "maintenance")
        if maintenance < 0 or initial < maintenance:
            raise FuturesValidationError("Margin is 0 <= maintenance <= initial")
        object.__setattr__(self, "initial", initial)
        object.__setattr__(self, "maintenance", maintenance)
        _aware(self.effective_at, "effective_at")
        _aware(self.received_at, "received_at")
        if not self.source.strip():
            raise FuturesValidationError("A margin requirement names its source")
        if (self.scope is MarginScope.ACCOUNT) != (self.scope_id is None):
            raise FuturesValidationError("scope_id is given exactly for product and contract requirements")
        if type(self.version) is not int or self.version < 1:
            raise FuturesValidationError("version is a whole number from 1")

    @property
    def key(self) -> tuple:
        return self.account_id, self.scope, self.scope_id


@dataclass(frozen=True, slots=True, kw_only=True)
class RequirementTotal:
    """The requirement in force for an account, with the records it was built from."""

    account_id: AccountId
    currency: str
    initial: Decimal
    maintenance: Decimal
    components: tuple[MarginRequirement, ...]


@dataclass(frozen=True, slots=True)
class MarginRequirementBook:
    """An append-only set of supplied requirements."""

    requirements: tuple[MarginRequirement, ...] = ()

    def __post_init__(self):
        seen = set()
        for requirement in self.requirements:
            marker = (*requirement.key, requirement.version)
            if marker in seen:
                raise FuturesValidationError(f"Requirement version {requirement.version} for {requirement.key} "
                                             "is recorded twice")
            seen.add(marker)

    def add(self, *requirements: MarginRequirement) -> MarginRequirementBook:
        return MarginRequirementBook(requirements=(*self.requirements, *requirements))

    @staticmethod
    def of(requirements: Iterable[MarginRequirement]) -> MarginRequirementBook:
        return MarginRequirementBook(requirements=tuple(requirements))

    def in_force(self, account_id, at: datetime, *, known_at: datetime | None = None) -> RequirementTotal | None:
        """The requirement in force at ``at`` as known at ``known_at`` (default ``at``).

        Per scope, the highest version effective by ``at`` wins. An account
        total and narrower requirements in force together would double count,
        so that is refused.
        """
        known_at = known_at or at
        latest = {}
        for requirement in self.requirements:
            if requirement.account_id != AccountId(account_id) or requirement.effective_at > at \
                    or requirement.received_at > known_at:
                continue
            current = latest.get(requirement.key)
            if current is None or requirement.version > current.version:
                latest[requirement.key] = requirement
        if not latest:
            return None
        components = tuple(sorted(latest.values(), key=lambda r: (r.scope.value, r.scope_id or "")))
        scopes = {r.scope for r in components}
        if MarginScope.ACCOUNT in scopes and len(scopes) > 1:
            raise FuturesValidationError(f"Account {account_id} has both an account total and narrower requirements")
        currencies = {r.currency for r in components}
        if len(currencies) > 1:
            raise FuturesValidationError(f"Requirements for {account_id} are in several currencies: {sorted(currencies)}")
        return RequirementTotal(account_id=AccountId(account_id), currency=currencies.pop(),
                                initial=sum((r.initial for r in components), Decimal(0)),
                                maintenance=sum((r.maintenance for r in components), Decimal(0)),
                                components=components)
