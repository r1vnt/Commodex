"""The context futures resolution runs in: a knowledge cutoff and external providers.

``FuturesContext`` extends the shared ``InstrumentResolutionContext``, so
code that accepts any instrument context accepts it unchanged. ``as_of`` is
the knowledge cutoff, held as a ``UTCTimestamp`` like every instrument
context; ``cutoff`` gives it as a datetime. ``effective_at`` is the time
being evaluated and defaults to the cutoff.

Providers supply observation, product, listing, trade, settlement,
clearing, margin, limit and delivery records. Every one is optional and
must satisfy its protocol in ``futures.protocols``; records supplied
directly in the resolution inputs take precedence over providers.
``calendar_provider`` and ``specification_provider`` are the futures names
for the shared ``calendar_resolver`` and ``specification_resolver``; either
name may be used, and they must not disagree.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

from ..base.context import InstrumentResolutionContext, ObservationProviderProtocol
from .exceptions import FuturesValidationError

__all__ = ["FuturesContext", "MissingDataPolicy"]


class MissingDataPolicy(StrEnum):
    DEFER = "defer"  # missing records leave results unresolved
    FAIL = "fail"  # missing records raise


# Provider fields and the protocol each must satisfy (looked up lazily: the protocols name result types).
_PROVIDERS = {
    "product_provider": "FuturesProductProvider",
    "chain_provider": "ContractChainProvider",
    "settlement_price_provider": "SettlementPriceProvider",
    "trade_provider": "FuturesTradeProvider",
    "statement_provider": "ClearingStatementProvider",
    "margin_requirement_provider": "MarginRequirementProvider",
    "position_limit_provider": "PositionLimitProvider",
    "delivery_assignment_provider": "DeliveryAssignmentProvider",
}


def _aware(value, name):
    if value is not None and (not isinstance(value, datetime) or value.utcoffset() is None):
        raise FuturesValidationError(f"{name} must be a timezone-aware datetime")


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesContext(InstrumentResolutionContext):
    """Knowledge cutoff, providers and the missing-data policy for one resolution.

    Evaluating an earlier day with today's knowledge sets ``effective_at``
    before ``as_of``.
    """

    effective_at: datetime | None = None
    observation_provider: ObservationProviderProtocol | None = None
    product_provider: Any = None
    chain_provider: Any = None
    settlement_price_provider: Any = None
    trade_provider: Any = None
    statement_provider: Any = None
    margin_requirement_provider: Any = None
    position_limit_provider: Any = None
    delivery_assignment_provider: Any = None
    calendar_provider: Any = None
    specification_provider: Any = None
    missing_data_policy: MissingDataPolicy = MissingDataPolicy.DEFER

    def __post_init__(self):
        if self.as_of is None:
            raise FuturesValidationError("A futures context needs a knowledge cutoff as_of")
        if isinstance(self.as_of, datetime):
            _aware(self.as_of, "as_of")
        _aware(self.effective_at, "effective_at")
        for alias, shared in (("calendar_provider", "calendar_resolver"),
                              ("specification_provider", "specification_resolver")):
            given, current = getattr(self, alias), getattr(self, shared)
            if given is not None and current is not None and given is not current:
                raise FuturesValidationError(f"{alias} and {shared} name different providers")
            if given is not None:
                object.__setattr__(self, shared, given)
            elif current is not None:
                object.__setattr__(self, alias, current)
        super(FuturesContext, self).__post_init__()
        cutoff = self.as_of.value
        if self.effective_at is None:
            object.__setattr__(self, "effective_at", cutoff)
        elif self.effective_at > cutoff:
            raise FuturesValidationError("effective_at cannot be after the knowledge cutoff as_of")
        if self.effective_date is None:
            object.__setattr__(self, "effective_date", self.effective_at.date())
        object.__setattr__(self, "missing_data_policy", MissingDataPolicy(self.missing_data_policy))
        if self.observation_provider is not None and not isinstance(self.observation_provider,
                                                                    ObservationProviderProtocol):
            raise FuturesValidationError("observation_provider must satisfy ObservationProviderProtocol")
        from . import protocols

        for name, protocol in _PROVIDERS.items():
            value = getattr(self, name)
            if value is not None and not isinstance(value, getattr(protocols, protocol)):
                raise FuturesValidationError(f"{name} must satisfy {protocol}")

    @property
    def cutoff(self) -> datetime:
        """The knowledge cutoff as a timezone-aware datetime."""
        return self.as_of.value

    def knows(self, published_at: datetime | None) -> bool:
        """Whether a record published (or received) at ``published_at`` is visible at this cutoff."""
        return published_at is not None and published_at <= self.cutoff

    @property
    def providers(self) -> dict[str, object]:
        names = ("observation_provider", *_PROVIDERS, "calendar_provider", "specification_provider")
        return {name: getattr(self, name) for name in names if getattr(self, name) is not None}
