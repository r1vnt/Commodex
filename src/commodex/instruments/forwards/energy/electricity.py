"""Electricity forwards: power delivery products over market-defined settlement intervals.

An :class:`ElectricityForward` combines a :class:`PowerProduct` with a
Calendar power :class:`DeliveryConvention`, which fixes the timezone and
settlement resolution (hourly, half-hourly, quarter-hourly). Intervals are
UTC instants, so a daylight-saving day simply has 23 or 25 hours (46 or 50
half hours) and repeated local hours stay distinct.

======================  =====================================================
BASELOAD                every eligible interval, at a constant rate
PEAKLOAD / OFF_PEAK     the market's own peak load product (never a default)
WEEKEND                 weekend intervals (weekend days are configurable)
SHAPED                  rate segments or an hour-of-day shape
BLOCK                   an explicitly specified load product (days and hours)
SEASONAL                a seasonal delivery period, optionally with segments
RENEWABLE_PROFILE       a supplied per-interval generation-linked profile
FIXED_VOLUME            a total energy spread exactly over eligible time
PAY_AS_PRODUCED         a share of metered generation, known only afterwards
======================  =====================================================

Settlement is at a node or zone within a bidding zone; cross-border
delivery names both zones and the interconnector. Loss factors scale energy
between generation and the settlement point. Negative prices are allowed
unless the contract says otherwise. Metering revisions follow the quantity
layer's meter ledger, where a later reading supersedes an earlier one and
history stays visible. Curtailment conditions and balancing settlement are
recorded as references; the interruption windows themselves reduce the
shaped delivery while keeping the contracted shape.

Full power purchase agreements belong in the future ``instruments/power``
family and can compose these terms.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from ....core.calendar.physical.common import DeliveryConvention, DeliverySchedule
from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ...spot.energy.electricity import PowerLocation
from ..exceptions import ForwardValidationError, MissingForwardInputError
from ..quantities.allocation import allocate_over_schedule
from ..quantities.fixed import FlowRate, QuantityAmount
from ..quantities.flow_based import IntervalQuantity
from ..quantities.metered import MeterReading, metered_quantity
from ..quantities.shaped import (
    DeliveryShape,
    Interruption,
    RateSegment,
    ShapedDelivery,
    shaped_delivery,
    shaped_schedule,
)
from .common import EnergyForward, is_energy

__all__ = [
    "CrossBorderDelivery",
    "ElectricityForward",
    "PowerLocation",
    "PowerProduct",
    "PowerSettlementPoint",
    "ProducedQuantity",
]


class PowerProduct(StrEnum):
    BASELOAD = "baseload"
    PEAKLOAD = "peakload"
    OFF_PEAK = "off_peak"
    WEEKEND = "weekend"
    SHAPED = "shaped"
    BLOCK = "block"
    SEASONAL = "seasonal"
    RENEWABLE_PROFILE = "renewable_profile"
    FIXED_VOLUME = "fixed_volume"
    PAY_AS_PRODUCED = "pay_as_produced"


_SHAPE = {
    PowerProduct.PEAKLOAD: DeliveryShape.PEAK,
    PowerProduct.OFF_PEAK: DeliveryShape.OFF_PEAK,
    PowerProduct.WEEKEND: DeliveryShape.WEEKEND,
    PowerProduct.BLOCK: DeliveryShape.CUSTOM,
}
_RATE_PRODUCTS = frozenset({PowerProduct.BASELOAD, PowerProduct.PEAKLOAD, PowerProduct.OFF_PEAK,
                            PowerProduct.WEEKEND, PowerProduct.SHAPED, PowerProduct.BLOCK, PowerProduct.SEASONAL})


@dataclass(frozen=True, slots=True, kw_only=True)
class PowerSettlementPoint:
    location_id: str
    location_type: PowerLocation
    bidding_zone: str

    def __post_init__(self):
        object.__setattr__(self, "location_id", _text(self.location_id, "settlement location"))
        object.__setattr__(self, "location_type", PowerLocation(self.location_type))
        object.__setattr__(self, "bidding_zone", _text(self.bidding_zone, "bidding zone"))


@dataclass(frozen=True, slots=True, kw_only=True)
class CrossBorderDelivery:
    from_zone: str
    to_zone: str
    interconnector: str
    capacity_reference: str | None = None

    def __post_init__(self):
        for name in ("from_zone", "to_zone", "interconnector"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        if self.from_zone == self.to_zone:
            raise ForwardValidationError("Cross-border delivery connects two different bidding zones")
        if self.capacity_reference is not None:
            _text(self.capacity_reference, "capacity reference")


@dataclass(frozen=True, slots=True, kw_only=True)
class ProducedQuantity:
    """Pay-as-produced energy: metered generation, the contracted share, and losses."""

    generated: QuantityAmount
    share: Decimal
    loss_factor: Decimal
    contracted: QuantityAmount
    readings: tuple[MeterReading, ...]
    as_of: datetime | None


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityForward(EnergyForward):
    product: PowerProduct
    convention: DeliveryConvention
    tenor: object
    settlement_point: PowerSettlementPoint
    bidding_zones: tuple[str, ...] = ()
    cross_border: CrossBorderDelivery | None = None
    power: FlowRate | Sequence[RateSegment] | Callable | None = None
    peak_product: object | None = None
    block_product: object | None = None
    weekend_days: tuple[int, ...] = (5, 6)
    volume: QuantityAmount | None = None
    profile: Mapping[datetime, QuantityAmount] | None = None
    generation_share: Decimal | None = None
    asset_reference: str | None = None
    loss_factor: Decimal = Decimal(1)
    negative_prices_permitted: bool = True
    curtailment_conditions: tuple[str, ...] = ()
    balancing_reference: str | None = None

    def __post_init__(self):
        EnergyForward.__post_init__(self)
        object.__setattr__(self, "product", PowerProduct(self.product))
        if not isinstance(self.convention, DeliveryConvention) or self.convention.kind != "power":
            raise ForwardValidationError("A power delivery convention is required")
        if not isinstance(self.settlement_point, PowerSettlementPoint):
            raise ForwardValidationError("Expected a power settlement point")
        zones = tuple(_text(z, "bidding zone") for z in self.bidding_zones) or (self.settlement_point.bidding_zone,)
        object.__setattr__(self, "bidding_zones", zones)
        if self.settlement_point.bidding_zone not in zones:
            raise ForwardValidationError("The settlement point lies outside the contract's bidding zones")
        if self.cross_border is not None:
            if not isinstance(self.cross_border, CrossBorderDelivery):
                raise ForwardValidationError("Expected cross-border delivery terms")
            if {self.cross_border.from_zone, self.cross_border.to_zone} - set(zones):
                raise ForwardValidationError("Both cross-border zones must be contract bidding zones")
        loss = _exact_decimal(self.loss_factor, "loss factor")
        if not 0 < loss <= 2:
            raise ForwardValidationError("A loss factor is a positive multiplier, normally close to one")
        object.__setattr__(self, "loss_factor", loss)
        object.__setattr__(self, "curtailment_conditions",
                           tuple(_text(c, "curtailment condition") for c in self.curtailment_conditions))
        for name in ("balancing_reference", "asset_reference"):
            if getattr(self, name) is not None:
                _text(getattr(self, name), name)
        self.require_price_basis("MWh")
        self.require_quantity_unit(lambda u: is_energy(u) or _is_power(u), "an energy or power quantity")
        self._check_product()
        self._check_negative_prices()

    def _check_product(self):
        p = self.product
        if p in _RATE_PRODUCTS and self.power is None:
            raise ForwardValidationError(f"A {p.value} forward needs its delivery rate or shape")
        if p not in _RATE_PRODUCTS and self.power is not None:
            raise ForwardValidationError(f"A {p.value} forward is not defined by a delivery rate")
        if p in (PowerProduct.PEAKLOAD, PowerProduct.OFF_PEAK) and self.peak_product is None:
            raise ForwardValidationError("Peak and off-peak use the market's own peak product")
        if p is PowerProduct.BLOCK and self.block_product is None:
            raise ForwardValidationError("A block forward needs its explicit delivery block")
        if (p is PowerProduct.FIXED_VOLUME) != (self.volume is not None):
            raise ForwardValidationError("A total volume belongs to (and only to) a fixed-volume forward")
        if self.volume is not None and (not isinstance(self.volume, QuantityAmount) or not is_energy(self.volume.unit)):
            raise ForwardValidationError("A fixed volume is an energy quantity")
        if (p is PowerProduct.RENEWABLE_PROFILE) != (self.profile is not None):
            raise ForwardValidationError("A supplied profile belongs to (and only to) a renewable-profile forward")
        if p is PowerProduct.PAY_AS_PRODUCED:
            if self.generation_share is None or not self.asset_reference:
                raise ForwardValidationError("Pay-as-produced needs the generating asset and the contracted share")
            share = _exact_decimal(self.generation_share, "generation share")
            if not 0 < share <= 1:
                raise ForwardValidationError("The generation share is a fraction up to one")
            object.__setattr__(self, "generation_share", share)
        elif self.generation_share is not None:
            raise ForwardValidationError("A generation share applies to pay-as-produced only")

    def _check_negative_prices(self):
        if self.negative_prices_permitted:
            return
        terms = self.instrument.pricing_terms
        if terms.fixed_price is not None:
            if terms.fixed_price < 0:
                raise ForwardValidationError("The contract excludes negative prices but fixes one")
        elif terms.floor_price is None or terms.floor_price < 0:
            raise ForwardValidationError("Excluding negative prices needs a price floor at or above zero")

    # -- delivery intervals ---------------------------------------------------

    def schedule(self, context, *, resolution=None) -> DeliverySchedule:
        """The eligible settlement intervals of the delivery period for this product."""
        shape = _SHAPE.get(self.product, DeliveryShape.BASELOAD)
        options = {}
        if shape in (DeliveryShape.PEAK, DeliveryShape.OFF_PEAK):
            options["peak_product"] = self.peak_product
        elif shape is DeliveryShape.WEEKEND:
            options["weekend_days"] = tuple(self.weekend_days)
        elif shape is DeliveryShape.CUSTOM:
            options["product"] = self.block_product
        return shaped_schedule(self.tenor, self.convention, shape, context=context, resolution=resolution,
                               **options)

    def delivery(self, context, *, resolution=None, interruptions: Iterable[Interruption] = ()) -> ShapedDelivery:
        """Contracted (and, after interruptions, deliverable) energy per interval."""
        if self.product is PowerProduct.PAY_AS_PRODUCED:
            raise ForwardValidationError("Pay-as-produced energy is known only from metered generation")
        schedule = self.schedule(context, resolution=resolution)
        if self.product in _RATE_PRODUCTS:
            return shaped_delivery(schedule, self.power, interruptions=interruptions)
        if tuple(interruptions):
            raise ForwardValidationError("Record interruptions of a supplied quantity profile as curtailments")
        if self.product is PowerProduct.FIXED_VOLUME:
            shares = {s.key: s.amount for s in allocate_over_schedule(self.volume, schedule).shares}
            items = tuple(IntervalQuantity(i.interval, shares[i.interval.start.value.isoformat()], i.delivery_date)
                          for i in schedule.intervals)
        else:
            items = self._profile_items(schedule)
        return ShapedDelivery(items, items, items[0].amount.unit)

    def _profile_items(self, schedule: DeliverySchedule) -> tuple[IntervalQuantity, ...]:
        profile = {start.astimezone(schedule.intervals[0].interval.start.value.tzinfo): amount
                   for start, amount in self.profile.items()}
        items, missing = [], []
        for interval in schedule.intervals:
            amount = profile.pop(interval.interval.start.value, None)
            if amount is None:
                missing.append(interval.interval.start.value)
                continue
            if not isinstance(amount, QuantityAmount) or not is_energy(amount.unit):
                raise ForwardValidationError("A supplied profile gives energy per interval")
            items.append(IntervalQuantity(interval.interval, amount, interval.delivery_date))
        if missing:
            raise MissingForwardInputError(f"The supplied profile has no energy for {len(missing)} intervals")
        if profile:
            raise ForwardValidationError("The supplied profile has intervals outside the delivery period")
        return tuple(items)

    def contracted_energy(self, context, *, resolution=None, target_unit: str = "MWh") -> QuantityAmount:
        return self.delivery(context, resolution=resolution).contracted_total.to(target_unit)

    # -- metering -------------------------------------------------------------

    def loss_adjusted(self, energy: QuantityAmount) -> QuantityAmount:
        """Energy at the settlement point: generated or metered energy times the loss factor."""
        return energy.scaled(self.loss_factor)

    def metered(self, readings: Iterable[MeterReading], *, as_of: datetime | None = None):
        """Metered energy as known at ``as_of``; superseded readings stay in the history."""
        return metered_quantity(readings, as_of=as_of)

    def produced(self, readings: Iterable[MeterReading], *, as_of: datetime | None = None) -> ProducedQuantity:
        """Pay-as-produced quantity: share x loss-adjusted metered generation."""
        if self.product is not PowerProduct.PAY_AS_PRODUCED:
            raise ForwardValidationError("Only a pay-as-produced forward follows metered generation")
        meter = metered_quantity(readings, as_of=as_of)
        generated = meter.total
        contracted = self.loss_adjusted(generated).scaled(self.generation_share)
        return ProducedQuantity(generated=generated, share=self.generation_share, loss_factor=self.loss_factor,
                                contracted=contracted, readings=meter.readings, as_of=as_of)


def _is_power(unit: str) -> bool:
    from ....core.units import Q_

    return Q_(1, unit).is_compatible_with("MW")
