"""Possible contractual results of one final settlement route."""

from dataclasses import dataclass

from ..identifiers import InstrumentId
from .cash import payment_outcomes
from .enums import SettlementEvent, SettlementMethod, SettlementOutcome, SettlementType
from .method import CASH_METHODS, PHYSICAL_METHODS, normalise_method
from .physical import DeliveryMechanism, physical_outcome
from .settlement_reference import SettlementReferenceSpecification


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementRoute:
    method: SettlementMethod | SettlementType
    reference: SettlementReferenceSpecification | None = None
    delivery_mechanism: DeliveryMechanism | None = None
    position_instrument_id: InstrumentId | None = None
    payment_events: tuple[SettlementEvent, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "method", normalise_method(self.method))
        if self.reference is not None and not isinstance(self.reference, SettlementReferenceSpecification):
            raise TypeError("Expected SettlementReferenceSpecification")
        events = tuple(SettlementEvent(e) for e in self.payment_events)
        object.__setattr__(self, "payment_events", events)
        payment_outcomes(events, self.reference)
        if self.delivery_mechanism is not None:
            if self.method not in PHYSICAL_METHODS and self.method != SettlementMethod.HYBRID:
                raise ValueError("Delivery mechanism requires a physical route")
            physical_outcome(self.delivery_mechanism)
        if self.position_instrument_id is not None:
            if self.method != SettlementType.POSITION_CREATION:
                raise ValueError("Position target requires position creation")
            object.__setattr__(self, "position_instrument_id", InstrumentId(self.position_instrument_id))
        if self.method == SettlementType.POSITION_CREATION and events:
            raise ValueError("Position creation cannot declare payment stages")

    @property
    def outcomes(self) -> frozenset[SettlementOutcome]:
        results = payment_outcomes(self.payment_events, self.reference)
        if self.method in CASH_METHODS:
            results.add(SettlementOutcome.CASH_OBLIGATION)
        elif self.method in PHYSICAL_METHODS:
            results.add(physical_outcome(self.delivery_mechanism))
        elif self.method == SettlementType.POSITION_CREATION:
            results.add(SettlementOutcome.FUTURES_POSITION_CREATION)
        return frozenset(results)
