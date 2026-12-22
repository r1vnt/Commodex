"""Scheduled pipeline flows: original interval requirements versus reported physical outcomes.

A :class:`FlowDeliveryLedger` holds two things that are never mixed:

* **requirements**: the forward's scheduled quantity per interval and
  location, fixed when the forward was agreed (from the quantities package);
* **outcomes**: what external systems report later: nominated, confirmed,
  metered and allocated flows per interval (stages from the shared lifecycle
  :class:`QuantityStage`), curtailments and interruptions, capacity
  restrictions, imbalance references and approved location substitutions.

Outcomes are known from ``recorded_at`` and may be corrected by later
reports for the same interval and stage; views can be taken as of any time.
The grid module reuses this ledger for electricity intervals.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime

from ....core.calendar.physical.common import DeliverySchedule
from ....core.calendar.types import TimeInterval
from ....core.conventions.delivery import (
    PhysicalDeliveryMechanism,
    SubstitutionConvention,
    validate_substitution,
)
from ...lifecycle.nominations import QuantityLedger, QuantityStage
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from ..quantities.fixed import FlowRate, QuantityAmount
from ..quantities.flow_based import interval_deliveries
from ..quantities.shaped import ShapedDelivery

__all__ = [
    "CapacityRestriction",
    "Curtailment",
    "FlowDeliveryLedger",
    "FlowObservation",
    "ImbalanceReference",
    "IntervalPosition",
    "IntervalRequirement",
    "LocationSubstitution",
    "requirements_from",
]

_OUTCOME_STAGES = (QuantityStage.NOMINATED, QuantityStage.CONFIRMED, QuantityStage.SCHEDULED,
                   QuantityStage.METERED, QuantityStage.ALLOCATED)


def _aware(value, name):
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ForwardValidationError(f"{name} must be a timezone-aware datetime")
    return value


def _key(interval: TimeInterval):
    return interval.start.value, interval.end.value


def _overlaps(a: TimeInterval, b: TimeInterval) -> bool:
    return a.start.value < b.end.value and b.start.value < a.end.value


@dataclass(frozen=True, slots=True)
class IntervalRequirement:
    """The original contractual quantity for one interval at one location."""

    interval: TimeInterval
    location: str
    quantity: QuantityAmount

    def __post_init__(self):
        if not isinstance(self.interval, TimeInterval):
            raise ForwardValidationError("A requirement needs a TimeInterval")
        object.__setattr__(self, "location", _text(self.location, "location"))
        if not isinstance(self.quantity, QuantityAmount) or self.quantity.magnitude < 0:
            raise ForwardValidationError("A requirement needs a non-negative QuantityAmount")


def requirements_from(source, *, location: str, rate: FlowRate | None = None) -> tuple[IntervalRequirement, ...]:
    """Interval requirements from a shaped delivery, or a delivery schedule plus a constant rate."""
    if isinstance(source, ShapedDelivery):
        items = source.contracted
    elif isinstance(source, DeliverySchedule):
        if rate is None:
            raise ForwardValidationError("A delivery schedule needs a rate to give interval quantities")
        items = interval_deliveries(rate, source)
    else:
        raise ForwardValidationError("Expected a ShapedDelivery or a DeliverySchedule")
    return tuple(IntervalRequirement(item.interval, location, item.amount) for item in items)


@dataclass(frozen=True, slots=True)
class FlowObservation:
    """An externally reported flow for one interval and stage (nomination, confirmation, meter...)."""

    interval: TimeInterval
    stage: QuantityStage
    quantity: QuantityAmount
    recorded_at: datetime
    source: str
    location: str | None = None

    def __post_init__(self):
        stage = QuantityStage(self.stage)
        if stage not in _OUTCOME_STAGES:
            raise ForwardValidationError(f"{stage.value} is not an externally reported flow stage")
        object.__setattr__(self, "stage", stage)
        if not isinstance(self.quantity, QuantityAmount) or self.quantity.magnitude < 0:
            raise ForwardValidationError("A flow observation needs a non-negative QuantityAmount")
        _aware(self.recorded_at, "recorded_at")
        object.__setattr__(self, "source", _text(self.source, "source"))


@dataclass(frozen=True, slots=True)
class Curtailment:
    """Reduced or stopped flow over a window.

    ``allowed`` caps each interval (``None`` stops flow). ``interruption``
    marks a cut made under an interruptible-delivery right rather than an
    operator curtailment.
    """

    window: TimeInterval
    recorded_at: datetime
    reason: str
    allowed: QuantityAmount | None = None
    interruption: bool = False

    def __post_init__(self):
        _aware(self.recorded_at, "recorded_at")
        object.__setattr__(self, "reason", _text(self.reason, "reason"))


@dataclass(frozen=True, slots=True)
class CapacityRestriction:
    """A maximum quantity per interval over a window, optionally for one location."""

    window: TimeInterval
    maximum_per_interval: QuantityAmount
    recorded_at: datetime
    location: str | None = None
    reason: str = ""

    def __post_init__(self):
        _aware(self.recorded_at, "recorded_at")


@dataclass(frozen=True, slots=True)
class ImbalanceReference:
    """A reference to an operator imbalance record covering an interval."""

    interval: TimeInterval
    reference: str
    recorded_at: datetime
    quantity: QuantityAmount | None = None

    def __post_init__(self):
        object.__setattr__(self, "reference", _text(self.reference, "reference"))
        _aware(self.recorded_at, "recorded_at")


@dataclass(frozen=True, slots=True)
class LocationSubstitution:
    """Delivery moved from ``from_location`` to ``to_location`` over a window."""

    window: TimeInterval
    from_location: str
    to_location: str
    approved_at: datetime
    counterparty_consented: bool = True
    price_adjustment_supplied: bool = False

    def __post_init__(self):
        _aware(self.approved_at, "approved_at")


@dataclass(frozen=True, slots=True)
class IntervalPosition:
    requirement: IntervalRequirement
    location: str
    stages: dict[QuantityStage, QuantityAmount] = field(default_factory=dict)
    deliverable: QuantityAmount | None = None
    curtailed: QuantityAmount | None = None
    interrupted: bool = False
    imbalances: tuple[ImbalanceReference, ...] = ()

    @property
    def confirmed(self) -> bool:
        """Interval-level confirmation: a confirmed quantity has been reported."""
        return QuantityStage.CONFIRMED in self.stages

    def stage(self, stage: QuantityStage) -> QuantityAmount | None:
        return self.stages.get(QuantityStage(stage))

    @property
    def shortfall(self) -> QuantityAmount | None:
        """Requirement minus metered flow, once metered (never negative)."""
        metered = self.stages.get(QuantityStage.METERED)
        if metered is None:
            return None
        gap = self.requirement.quantity - metered
        return gap if gap.magnitude > 0 else QuantityAmount.zero(gap.unit)


@dataclass(frozen=True, slots=True)
class FlowDeliveryLedger:
    obligation_id: str
    requirements: tuple[IntervalRequirement, ...]
    mechanism: PhysicalDeliveryMechanism = PhysicalDeliveryMechanism.PIPELINE_DELIVERY
    substitution: SubstitutionConvention | None = None
    observations: tuple[FlowObservation, ...] = ()
    curtailments: tuple[Curtailment, ...] = ()
    restrictions: tuple[CapacityRestriction, ...] = ()
    imbalances: tuple[ImbalanceReference, ...] = ()
    substitutions: tuple[LocationSubstitution, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "obligation_id", _text(self.obligation_id, "obligation_id"))
        requirements = tuple(sorted(self.requirements, key=lambda r: (r.interval.start.value, r.location)))
        if not requirements:
            raise ForwardValidationError("A flow ledger needs interval requirements")
        if len({r.quantity.unit for r in requirements}) != 1:
            raise ForwardValidationError("Interval requirements must share one unit")
        keys = [(_key(r.interval), r.location) for r in requirements]
        if len(set(keys)) != len(keys):
            raise ForwardValidationError("Each interval and location may be required only once")
        object.__setattr__(self, "requirements", requirements)
        object.__setattr__(self, "mechanism", PhysicalDeliveryMechanism(self.mechanism))

    @property
    def unit(self) -> str:
        return self.requirements[0].quantity.unit

    # -- recording external outcomes ------------------------------------

    def _requirement(self, interval: TimeInterval) -> IntervalRequirement:
        for requirement in self.requirements:
            if _key(requirement.interval) == _key(interval):
                return requirement
        raise ForwardValidationError(f"No requirement for the interval starting {interval.start.value}")

    def _location_at(self, requirement: IntervalRequirement, as_of=None) -> str:
        location = requirement.location
        for sub in self.substitutions:
            if (as_of is None or sub.approved_at <= as_of) and _overlaps(sub.window, requirement.interval) \
                    and sub.from_location == location:
                location = sub.to_location
        return location

    def record(self, observation: FlowObservation) -> FlowDeliveryLedger:
        if not isinstance(observation, FlowObservation):
            raise ForwardValidationError("Expected a FlowObservation")
        requirement = self._requirement(observation.interval)
        if observation.quantity.unit != self.unit:
            raise ForwardValidationError(f"Report flows in {self.unit}")
        location = self._location_at(requirement)
        if observation.location is not None and observation.location != location:
            raise ForwardValidationError(
                f"Flow reported at {observation.location}, but the interval is delivered at {location}")
        return replace(self, observations=(*self.observations, observation))

    def curtail(self, curtailment: Curtailment) -> FlowDeliveryLedger:
        if curtailment.allowed is not None and curtailment.allowed.unit != self.unit:
            raise ForwardValidationError(f"Curtailment limits must be in {self.unit}")
        return replace(self, curtailments=(*self.curtailments, curtailment))

    def restrict(self, restriction: CapacityRestriction) -> FlowDeliveryLedger:
        if restriction.maximum_per_interval.unit != self.unit:
            raise ForwardValidationError(f"Capacity must be in {self.unit}")
        return replace(self, restrictions=(*self.restrictions, restriction))

    def reference_imbalance(self, reference: ImbalanceReference) -> FlowDeliveryLedger:
        self._requirement(reference.interval)
        return replace(self, imbalances=(*self.imbalances, reference))

    def substitute_location(self, substitution: LocationSubstitution) -> FlowDeliveryLedger:
        if self.substitution is None:
            raise ForwardValidationError("The forward allows no delivery location substitution")
        try:
            validate_substitution(self.substitution, proposed_location_id=substitution.to_location,
                                  counterparty_consented=substitution.counterparty_consented,
                                  price_adjustment_supplied=substitution.price_adjustment_supplied)
        except ValueError as exc:
            raise ForwardValidationError(str(exc)) from exc
        return replace(self, substitutions=(*self.substitutions, substitution))

    # -- views -----------------------------------------------------------

    def position(self, interval: TimeInterval, *, as_of: datetime | None = None) -> IntervalPosition:
        requirement = self._requirement(interval)

        def known(when):
            return as_of is None or when <= as_of

        stages: dict[QuantityStage, QuantityAmount] = {}
        for obs in sorted(self.observations, key=lambda o: o.recorded_at):
            if _key(obs.interval) == _key(interval) and known(obs.recorded_at):
                stages[obs.stage] = obs.quantity
        location = self._location_at(requirement, as_of)
        limit, interrupted = None, False
        for item in self.curtailments:
            if known(item.recorded_at) and _overlaps(item.window, interval):
                interrupted = interrupted or item.interruption or item.allowed is None
                if item.allowed is None:
                    limit = QuantityAmount.zero(self.unit)
                elif limit is None or item.allowed.exact < limit.exact:
                    limit = item.allowed
        for item in self.restrictions:
            applies = known(item.recorded_at) and _overlaps(item.window, interval) and item.location in (None, location)
            if applies and (limit is None or item.maximum_per_interval.exact < limit.exact):
                limit = item.maximum_per_interval
        deliverable = requirement.quantity
        curtailed = None
        if limit is not None and limit.exact < deliverable.exact:
            curtailed = deliverable - limit
            deliverable = limit
        imbalances = tuple(i for i in self.imbalances if _key(i.interval) == _key(interval) and known(i.recorded_at))
        return IntervalPosition(requirement, location, stages, deliverable, curtailed, interrupted, imbalances)

    def positions(self, *, as_of: datetime | None = None) -> tuple[IntervalPosition, ...]:
        return tuple(self.position(r.interval, as_of=as_of) for r in self.requirements)

    def required_total(self) -> QuantityAmount:
        """The original contractual total; outcomes never change it."""
        total = QuantityAmount.zero(self.unit)
        for requirement in self.requirements:
            total = total + requirement.quantity
        return total

    def stage_total(self, stage: QuantityStage, *, as_of: datetime | None = None) -> QuantityAmount | None:
        """Total reported at ``stage``; ``None`` if no interval has reported it yet."""
        total = None
        for position in self.positions(as_of=as_of):
            amount = position.stage(stage)
            if amount is not None:
                total = amount if total is None else total + amount
        return total

    def unconfirmed(self, *, as_of: datetime | None = None) -> tuple[IntervalRequirement, ...]:
        return tuple(p.requirement for p in self.positions(as_of=as_of) if not p.confirmed)

    def to_lifecycle_quantities(self, *, as_of: datetime | None = None) -> QuantityLedger:
        """Totals per stage in the shared lifecycle quantity ledger."""
        ledger = QuantityLedger(quantity_unit=self.unit, contracted_quantity=self.required_total().magnitude)
        for stage in _OUTCOME_STAGES:
            total = self.stage_total(stage, as_of=as_of)
            if total is not None:
                ledger = ledger.with_stage(stage, total.magnitude)
        return ledger

