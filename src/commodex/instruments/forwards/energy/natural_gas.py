"""Natural gas forwards: gas-day tenors, hub and pipeline delivery, and gas pricing.

**Delivery structures.** A :class:`GasTenor` names the delivery period as
a day, weekend, week, balance-of-month, month, quarter, season, calendar
year, gas year or custom strip. Every period is resolved on the gas
system's own clock (:class:`DeliveryConvention` from Calendar), so gas days
start at the system boundary and daylight-saving days last 23 or 25 hours.
Flow is a constant rate (energy per elapsed hour), a fixed quantity per gas
day, or variable within a :class:`VolumeFlexibility` right. Supply is firm
or interruptible; interruptible supply must name its interruption rule.

**Pricing structures.** The contract's price rule comes from the pricing
layer and the indexation module:

=============================  ==============================================
fixed hub price                ``pricing.fixed_price``
hub-indexed                    ``pricing.indexed_price`` / ``floating_price``
hub-to-hub basis               ``pricing.basis_price``
oil-indexed                    :func:`.indexation.oil_indexed_price`
multi-index                    ``pricing.multi_index_price``
energy-equivalent conversion   :func:`.common.energy_conversion`
average-price settlement       ``pricing.average_price`` over gas-day fixings
transport adjustments          :class:`TransportAdjustment` (this module)
=============================  ==============================================

**Physical features.** Hub, pipeline, entry and exit points
(:class:`GasDeliveryPoint`); nomination requirements and whether
renominations are allowed; calorific value as a measured
:class:`HeatingValue` converting between energy and volume; a separate
imbalance obligation; and the pipeline :class:`FlowDeliveryLedger`, which
keeps the forward's original gas-day requirements apart from nominated,
confirmed and metered flows, curtailments and interruptions reported later.

Long-term supply agreements with material take-or-pay or swing optionality
belong to the future gas and physical instrument families; they can build on
these terms and on :mod:`..flexibility` rather than on this class.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from zoneinfo import ZoneInfo

from ....core.calendar.physical.common import DeliveryConvention
from ....core.calendar.physical.gas_days import gas_day, resolve_gas_period
from ....core.calendar.tenors import (
    CustomTenor,
    DailyTenor,
    GasYear,
    Season,
    YearMonth,
    YearQuarter,
)
from ....core.calendar.types import TimeInterval
from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ...spot.pricing import location_adjustment
from ..delivery.nominations import NominationRequirement
from ..delivery.pipeline import FlowDeliveryLedger, IntervalRequirement
from ..exceptions import ForwardValidationError
from ..flexibility.volume import VolumeFlexibility
from ..quantities.fixed import FlowRate, QuantityAmount
from .common import (
    BalanceObligation,
    EnergyForward,
    HeatingValue,
    adjusted_price,
    energy_of,
    is_energy,
    is_volume,
)

__all__ = [
    "GasDeliveryPoint",
    "GasTenor",
    "GasTenorKind",
    "NaturalGasForward",
    "SupplyFirmness",
    "TransportAdjustment",
    "TransportAdjustmentKind",
]


class GasTenorKind(StrEnum):
    DAY = "day"
    WEEKEND = "weekend"
    WEEK = "week"
    BALANCE_OF_MONTH = "balance_of_month"
    MONTH = "month"
    QUARTER = "quarter"
    SEASON = "season"
    CALENDAR_YEAR = "calendar_year"
    GAS_YEAR = "gas_year"
    CUSTOM_STRIP = "custom_strip"


def _next_month(day: date) -> date:
    return date(day.year + 1, 1, 1) if day.month == 12 else date(day.year, day.month + 1, 1)


@dataclass(frozen=True, slots=True, kw_only=True)
class GasTenor:
    """A gas delivery period. Which fields are needed depends on ``kind``:

    * DAY, WEEKEND, WEEK, BALANCE_OF_MONTH: ``day`` (the first gas day; a
      weekend starts on Saturday)
    * MONTH: ``year`` and ``month``; QUARTER: ``year`` and ``quarter``
    * SEASON: ``year`` and ``season`` (a season defined by the gas convention)
    * CALENDAR_YEAR, GAS_YEAR: ``year``
    * CUSTOM_STRIP: ``day`` and ``end`` (the first gas day after the strip)
    """

    kind: GasTenorKind
    day: date | None = None
    end: date | None = None
    year: int | None = None
    month: int | None = None
    quarter: int | None = None
    season: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "kind", GasTenorKind(self.kind))
        k = GasTenorKind
        needs = {
            k.DAY: ("day",), k.WEEKEND: ("day",), k.WEEK: ("day",), k.BALANCE_OF_MONTH: ("day",),
            k.MONTH: ("year", "month"), k.QUARTER: ("year", "quarter"), k.SEASON: ("year", "season"),
            k.CALENDAR_YEAR: ("year",), k.GAS_YEAR: ("year",), k.CUSTOM_STRIP: ("day", "end"),
        }[self.kind]
        supplied = {name for name in ("day", "end", "year", "month", "quarter", "season")
                    if getattr(self, name) is not None}
        if supplied != set(needs):
            raise ForwardValidationError(f"A {self.kind.value} tenor needs exactly: {', '.join(needs)}")
        if self.kind is k.WEEKEND and self.day.weekday() != 5:
            raise ForwardValidationError("A weekend tenor starts on a Saturday")
        if self.kind is k.CUSTOM_STRIP and self.end <= self.day:
            raise ForwardValidationError("A custom strip must end after it starts")
        if self.month is not None and not 1 <= self.month <= 12:
            raise ForwardValidationError("Invalid month")
        if self.quarter is not None and not 1 <= self.quarter <= 4:
            raise ForwardValidationError("Invalid quarter")

    def calendar_value(self, convention: DeliveryConvention):
        """The Calendar tenor resolved on the gas system's clock."""
        k = GasTenorKind
        if self.kind is k.DAY:
            return DailyTenor(self.day)
        if self.kind is k.WEEKEND:
            return CustomTenor(self.day, self.day + timedelta(days=2))
        if self.kind is k.WEEK:
            from ....core.calendar.calendar_days import start_of_week

            start = start_of_week(self.day, week_start=convention.profile.week_start)
            if start != self.day:
                raise ForwardValidationError("A week tenor starts on the gas system's first day of the week")
            return CustomTenor(start, start + timedelta(days=7))
        if self.kind is k.BALANCE_OF_MONTH:
            return CustomTenor(self.day, _next_month(self.day))
        if self.kind is k.MONTH:
            return YearMonth(self.year, self.month)
        if self.kind is k.QUARTER:
            return YearQuarter(self.year, self.quarter)
        if self.kind is k.SEASON:
            matches = [d for d in convention.profile.seasons
                       if self.season.upper() in (d.name.upper(), d.season_id.upper())]
            if len(matches) != 1:
                raise ForwardValidationError(f"The gas convention defines no single season {self.season!r}")
            return Season(self.year, self.season, matches[0])
        if self.kind is k.CALENDAR_YEAR:
            return CustomTenor(date(self.year, 1, 1), date(self.year + 1, 1, 1))
        if self.kind is k.GAS_YEAR:
            return GasYear(self.year)
        return CustomTenor(self.day, self.end)


class SupplyFirmness(StrEnum):
    FIRM = "firm"
    INTERRUPTIBLE = "interruptible"


@dataclass(frozen=True, slots=True, kw_only=True)
class GasDeliveryPoint:
    """Where gas changes hands: a virtual hub, a pipeline point, or both.

    ``location`` is the hub, or the exit point of a pipeline delivery.
    """

    hub: str | None = None
    pipeline: str | None = None
    entry_point: str | None = None
    exit_point: str | None = None

    def __post_init__(self):
        for name in ("hub", "pipeline", "entry_point", "exit_point"):
            if getattr(self, name) is not None:
                _text(getattr(self, name), name)
        if not (self.hub or self.pipeline):
            raise ForwardValidationError("A gas delivery point needs a hub or a pipeline")
        if self.pipeline and not self.hub and not self.exit_point:
            raise ForwardValidationError("A pipeline delivery needs its exit (delivery) point")
        if (self.entry_point or self.exit_point) and not self.pipeline:
            raise ForwardValidationError("Entry and exit points belong to a pipeline")

    @property
    def location(self) -> str:
        return self.exit_point or self.hub


class TransportAdjustmentKind(StrEnum):
    TARIFF = "tariff"
    FUEL_RETENTION = "fuel_retention"


@dataclass(frozen=True, slots=True, kw_only=True)
class TransportAdjustment:
    """A contractual transport adjustment.

    A TARIFF is a signed per-unit amount added to the price. A FUEL_RETENTION
    is a fraction of the nominated quantity kept by the transporter, so less
    is delivered; it never changes the price.
    """

    kind: TransportAdjustmentKind
    reference: str
    amount: Decimal

    def __post_init__(self):
        object.__setattr__(self, "kind", TransportAdjustmentKind(self.kind))
        object.__setattr__(self, "reference", _text(self.reference, "transport reference"))
        object.__setattr__(self, "amount", _exact_decimal(self.amount, "transport adjustment"))
        if self.kind is TransportAdjustmentKind.FUEL_RETENTION and not 0 <= self.amount < 1:
            raise ForwardValidationError("Fuel retention is a fraction from 0 up to 1")


@dataclass(frozen=True, slots=True, kw_only=True)
class NaturalGasForward(EnergyForward):
    tenor: GasTenor
    convention: DeliveryConvention
    delivery_point: GasDeliveryPoint | None = None
    firmness: SupplyFirmness = SupplyFirmness.FIRM
    interruption_rule: str | None = None
    flow_rate: FlowRate | None = None
    daily_quantity: QuantityAmount | None = None
    volume_flexibility: VolumeFlexibility | None = None
    nomination: NominationRequirement | None = None
    renominations_permitted: bool = False
    heating_value: HeatingValue | None = None
    balance_obligation: BalanceObligation | None = None
    transport: tuple[TransportAdjustment, ...] = ()
    volume_unit: str = "m^3"

    def __post_init__(self):
        EnergyForward.__post_init__(self)
        object.__setattr__(self, "firmness", SupplyFirmness(self.firmness))
        object.__setattr__(self, "transport", tuple(self.transport))
        if not isinstance(self.tenor, GasTenor):
            raise ForwardValidationError("Expected a gas tenor")
        if not isinstance(self.convention, DeliveryConvention) or self.convention.kind != "gas":
            raise ForwardValidationError("A gas-system delivery convention is required")
        if not is_volume(self.volume_unit):
            raise ForwardValidationError("Expected a gas volume unit")
        self.require_price_basis("MWh", self.volume_unit)
        self.require_quantity_unit(lambda u: is_energy(u) or is_volume(u), "an energy or gas volume")
        if self.physical:
            if not isinstance(self.delivery_point, GasDeliveryPoint):
                raise ForwardValidationError("Physical gas needs a delivery point")
        else:
            if self.nomination or self.renominations_permitted or self.balance_obligation or self.transport:
                raise ForwardValidationError("Nominations, imbalance and transport apply to physical gas only")
            if self.delivery_point is not None and not isinstance(self.delivery_point, GasDeliveryPoint):
                raise ForwardValidationError("Expected a gas delivery point")
        if self.firmness is SupplyFirmness.INTERRUPTIBLE and not self.interruption_rule:
            raise ForwardValidationError("Interruptible supply must name its interruption rule")
        if self.interruption_rule is not None:
            _text(self.interruption_rule, "interruption rule")
        if self.flow_rate is not None and self.daily_quantity is not None:
            raise ForwardValidationError("Give a flow rate or a daily quantity, not both")
        if self.flow_rate is not None and not isinstance(self.flow_rate, FlowRate):
            raise ForwardValidationError("Expected a flow rate")
        if self.daily_quantity is not None and not isinstance(self.daily_quantity, QuantityAmount):
            raise ForwardValidationError("Expected a daily quantity")
        if self.volume_flexibility is not None and not isinstance(self.volume_flexibility, VolumeFlexibility):
            raise ForwardValidationError("Expected a volume flexibility right")
        if self.variable_flow and self.volume_flexibility is None:
            raise ForwardValidationError("Variable flow needs a volume flexibility right setting its limits")
        if self.nomination is not None and not isinstance(self.nomination, NominationRequirement):
            raise ForwardValidationError("Expected a nomination requirement")
        if self.renominations_permitted and self.nomination is None:
            raise ForwardValidationError("Renominations need a nomination requirement")
        if self.heating_value is not None and not isinstance(self.heating_value, HeatingValue):
            raise ForwardValidationError("Expected a measured heating value")
        if self.balance_obligation is not None and not isinstance(self.balance_obligation, BalanceObligation):
            raise ForwardValidationError("Expected a separate imbalance obligation")
        if any(not isinstance(t, TransportAdjustment) for t in self.transport):
            raise ForwardValidationError("Expected transport adjustments")

    @property
    def variable_flow(self) -> bool:
        return self.flow_rate is None and self.daily_quantity is None

    # -- gas days -------------------------------------------------------------

    def delivery_period(self, context):
        return resolve_gas_period(self.tenor.calendar_value(self.convention), self.convention, context=context)

    def gas_days(self, context) -> tuple[tuple[date, TimeInterval], ...]:
        """Each gas day of the tenor, labelled by its start date, with its elapsed interval."""
        period = self.delivery_period(context)
        zone = ZoneInfo(self.convention.profile.timezone)
        label = period.start.value.astimezone(zone).date()
        days = []
        while True:
            day = gas_day(label, self.convention, context=context)
            if day.start.value >= period.end.value:
                break
            if day.start.value >= period.start.value:
                days.append((label, TimeInterval(day.start.value, day.end.value)))
            label += timedelta(days=1)
        return tuple(days)

    def daily_requirements(self, context) -> tuple[IntervalRequirement, ...]:
        """The contracted quantity for each gas day at the delivery location."""
        if self.variable_flow:
            raise ForwardValidationError("Variable-flow gas has no fixed daily quantity: it follows nominations")
        if self.delivery_point is None:
            raise ForwardValidationError("No delivery point")
        location = self.delivery_point.location
        requirements = []
        for _, interval in self.gas_days(context):
            if self.flow_rate is not None:
                amount = self.flow_rate.over(interval.end.value - interval.start.value)
            else:
                amount = self.daily_quantity
            requirements.append(IntervalRequirement(interval, location, amount))
        return tuple(requirements)

    def scheduled_quantity(self, context, *, target_unit: str | None = None) -> QuantityAmount:
        requirements = self.daily_requirements(context)
        unit = target_unit or requirements[0].quantity.unit
        total = QuantityAmount.zero(unit)
        for requirement in requirements:
            total = total + requirement.quantity.to(unit)
        return total

    def delivery_ledger(self, obligation_id: str, context, **reports) -> FlowDeliveryLedger:
        """The pipeline ledger for this forward: original gas-day requirements, outcomes added later."""
        self.require_physical("A delivery ledger")
        return FlowDeliveryLedger(obligation_id=obligation_id, requirements=self.daily_requirements(context),
                                  **reports)

    # -- calorific value ------------------------------------------------------

    def to_energy(self, volume: QuantityAmount, *, target_unit: str = "MWh") -> QuantityAmount:
        if self.heating_value is None:
            raise ForwardValidationError("Converting volume to energy needs a measured heating value")
        return energy_of(volume, self.heating_value, target_unit=target_unit)

    def to_volume(self, energy: QuantityAmount, *, target_unit: str | None = None) -> QuantityAmount:
        if self.heating_value is None:
            raise ForwardValidationError("Converting energy to volume needs a measured heating value")
        hv = self.heating_value
        per_unit = energy.to(hv.energy_unit).magnitude / hv.value
        volume = QuantityAmount(per_unit, hv.per_unit)
        return volume.to(target_unit or self.volume_unit)

    # -- transport ------------------------------------------------------------

    def priced_terms(self):
        """The contract price rule plus transport tariffs as signed per-unit adjustments."""
        tariffs = [location_adjustment(t.amount, t.reference) for t in self.transport
                   if t.kind is TransportAdjustmentKind.TARIFF]
        return adjusted_price(self.instrument.pricing_terms, tariffs)

    def delivered_after_retention(self, nominated: QuantityAmount) -> QuantityAmount:
        """The quantity delivered after every fuel-retention deduction."""
        delivered = nominated
        for t in self.transport:
            if t.kind is TransportAdjustmentKind.FUEL_RETENTION:
                delivered = delivered.scaled(1 - t.amount)
        return delivered
