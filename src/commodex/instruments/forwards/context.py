"""Forward resolution context (section 23.1).

Everything external stays outside the contractual definition: the
knowledge cutoff, observation views, the cashflow context, and providers of
specifications, calendars, delivery records, nominations, elections,
measurements, closeout amounts and clearing records.

Every provider is optional. Ordinary contractual resolution needs none of
them, and in particular never needs a forward curve: a fixed-price forward
resolves without knowing its market value. A ``forward_curve_provider`` may
be referenced (through the Observables infrastructure) for scenario
projections and valuation inputs, with ``discount_curve_provider`` and
``fx_curve_provider``; contractual resolution never reads any of them.

``specification_provider`` and ``calendar_provider`` are the section 23.1
names for the shared ``specification_resolver`` and ``calendar_resolver``;
either name may be used, and they must not disagree.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from ..base.context import (
    CalendarResolverProtocol,
    InstrumentResolutionContext,
    ObservationProviderProtocol,
    SpecificationResolverProtocol,
)
from ..base.observations import MissingDataPolicy
from ..cashflows.context import CashFlowContext
from ..observables.types import ObservationContext, ObservationSnapshot
from .exceptions import ForwardValidationError
from .references import GradeReference, LocationReference


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectionDecisions:
    """Contractual election decisions supplied by an election provider; ``None`` means not yet made."""

    quantity: Decimal | int | str | None = None
    delivery_date: date | None = None
    location: LocationReference | None = None
    grade: GradeReference | None = None
    price_elections: tuple = ()
    settlement_elections: tuple = ()

    def __post_init__(self):
        object.__setattr__(self, "price_elections", tuple(self.price_elections))
        object.__setattr__(self, "settlement_elections", tuple(self.settlement_elections))
        if self.delivery_date is not None and type(self.delivery_date) is not date:
            raise ForwardValidationError("delivery_date must be a date")


# Provider fields and the protocol each must satisfy (imported lazily: protocols import this module's types).
_PROVIDERS = {
    "delivery_provider": "DeliveryRecordProvider",
    "nomination_provider": "NominationProvider",
    "election_provider": "ElectionProvider",
    "measurement_provider": "MeasurementProvider",
    "closeout_provider": "CloseoutAmountProvider",
    "clearing_provider": "ClearingRecordProvider",
    "trade_provider": "ForwardTradeProvider",
    "confirmation_provider": "ForwardConfirmationProvider",
    "forward_convention_provider": "ForwardConventionProvider",
    "forward_curve_provider": "ForwardCurveProvider",
    "discount_curve_provider": "DiscountCurveProvider",
    "fx_curve_provider": "FXForwardProvider",
}


@dataclass(frozen=True, kw_only=True)
class ForwardContext(InstrumentResolutionContext):
    observation_context: ObservationContext | None = None
    observation_snapshot: ObservationSnapshot | None = None
    observation_provider: ObservationProviderProtocol | None = None
    cashflow_context: CashFlowContext | None = None
    specification_provider: SpecificationResolverProtocol | None = None
    calendar_provider: CalendarResolverProtocol | None = None
    delivery_provider: Any = None
    nomination_provider: Any = None
    election_provider: Any = None
    measurement_provider: Any = None
    closeout_provider: Any = None
    clearing_provider: Any = None
    trade_provider: Any = None
    confirmation_provider: Any = None
    forward_convention_provider: Any = None
    forward_curve_provider: Any = None
    discount_curve_provider: Any = None
    fx_curve_provider: Any = None
    missing_data_policy: MissingDataPolicy = MissingDataPolicy.DEFER

    def __post_init__(self):
        for alias, shared in (("specification_provider", "specification_resolver"),
                              ("calendar_provider", "calendar_resolver")):
            given, current = getattr(self, alias), getattr(self, shared)
            if given is not None and current is not None and given is not current:
                raise ForwardValidationError(f"{alias} and {shared} name different providers")
            if given is not None:
                object.__setattr__(self, shared, given)
            elif current is not None:
                object.__setattr__(self, alias, current)
        super().__post_init__()
        obs = self.observation_context
        if obs is not None:
            if not isinstance(obs, ObservationContext):
                raise ForwardValidationError("Expected an observation context")
            if obs.as_of and (not self.as_of or obs.as_of > self.as_of.value):
                raise ForwardValidationError("Observation context exceeds knowledge time")
        snapshot = self.observation_snapshot
        if snapshot is not None:
            if not isinstance(snapshot, ObservationSnapshot):
                raise ForwardValidationError("Expected an observation snapshot")
            if self.as_of is None or snapshot.as_of > self.as_of.value:
                raise ForwardValidationError("Snapshot requires a compatible knowledge cutoff")
        cash = self.cashflow_context
        if cash is not None:
            if not isinstance(cash, CashFlowContext):
                raise ForwardValidationError("Expected a cashflow context")
            if cash.knowledge_time is not None and (self.as_of is None or cash.knowledge_time > self.as_of.value):
                raise ForwardValidationError("Cashflow context exceeds knowledge time")
        object.__setattr__(self, "missing_data_policy", MissingDataPolicy(self.missing_data_policy))
        from . import protocols

        for name, protocol in _PROVIDERS.items():
            value = getattr(self, name)
            if value is not None and not isinstance(value, getattr(protocols, protocol)):
                raise ForwardValidationError(f"{name} must satisfy {protocol}")


__all__ = ["ElectionDecisions", "ForwardContext"]
