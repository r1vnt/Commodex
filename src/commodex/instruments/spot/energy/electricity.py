"""Spot power over Calendar's eligible delivery intervals, including repeated hours."""

from dataclasses import dataclass, replace
from enum import StrEnum

from ....core.calendar.periods.arithmetic import clip_period
from ....core.calendar.physical.common import DeliverySchedule
from ....core.calendar.physical.load_profiles import LoadProfile, apply_load_profile, integrate_constant_rate
from ....core.calendar.physical.power_delivery import power_delivery
from ....core.units import Q_
from ...observables.types import ObservationWindow
from ..exceptions import SpotValidationError
from ..quantities import MeasurementPolicy, QuantityStage, reconcile_measurements
from ..references import LocationReference
from .common import BalanceObligation, EnergySpot, unsigned


class PowerMarket(StrEnum):
    DAY_AHEAD = "day_ahead"
    INTRADAY = "intraday"


class PowerLocation(StrEnum):
    NODE = "node"
    ZONE = "zone"


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricitySpot(EnergySpot):
    schedule: DeliverySchedule
    market: PowerMarket
    pricing_point: LocationReference
    location_type: PowerLocation
    balance_obligation: BalanceObligation | None = None

    def __post_init__(self):
        EnergySpot.__post_init__(self)
        object.__setattr__(self, "market", PowerMarket(self.market))
        object.__setattr__(self, "location_type", PowerLocation(self.location_type))
        if not isinstance(self.pricing_point, LocationReference):
            raise TypeError("Supply a pricing node or zone")
        if not isinstance(self.schedule, DeliverySchedule) or self.schedule.convention.kind != "power":
            raise SpotValidationError("Expected a Calendar power delivery schedule")
        if not self.schedule.intervals:
            raise SpotValidationError("Empty power delivery schedule")
        if self.balance_obligation is not None and not isinstance(self.balance_obligation, BalanceObligation):
            raise TypeError("Expected a separate balancing obligation")
        self.require_price_basis("MWh", "MWh_e")

    @classmethod
    def from_calendar(cls, *, tenor, convention, context, resolution, **terms):
        schedule = power_delivery(tenor, convention, context=context, resolution=resolution)
        return cls(schedule=schedule, **terms)

    def scheduled_energy(self, power, *, target_unit="MWh"):
        """Integrate a constant Core power quantity or a time-dependent Calendar rate profile."""
        if not any(Q_(1, target_unit).is_compatible_with(unit) for unit in ("MWh", "MWh_e")):
            raise SpotValidationError("Expected an energy unit")
        if isinstance(power, LoadProfile):
            if power.basis != "rate" or any(point.magnitude < 0 for point in power.points):
                raise SpotValidationError("Supply a nonnegative power rate profile")
            return apply_load_profile(self.schedule, power, target_unit=target_unit).total_quantity()
        return integrate_constant_rate(self.schedule, unsigned(power), target_unit=target_unit)

    def block(self, start: int, stop: int):
        """Select eligible slots by zero-based half-open indices, retaining original UTC instants."""
        if type(start) is not int or type(stop) is not int or not 0 <= start < stop <= len(self.schedule.intervals):
            raise SpotValidationError("Invalid power block")
        slots = self.schedule.intervals[start:stop]
        period = clip_period(self.schedule.period, slots[0].start, slots[-1].end)
        return replace(self, schedule=replace(self.schedule, period=period, intervals=slots))

    def resolve_metering(self, records, *, as_of, unit="MWh", policy=MeasurementPolicy()):
        """Return one resolution per scheduled slot, retaining missing and disputed intervals."""
        if not any(Q_(1, unit).is_compatible_with(u) for u in ("MWh", "MWh_e")):
            raise SpotValidationError("Expected metered energy")
        slots = {(i.start.value, i.end.value): [] for i in self.schedule.intervals}
        for record in records:
            window = record.measurement_interval
            if record.quantity_stage != QuantityStage.METERED or not isinstance(window, ObservationWindow):
                raise SpotValidationError("Expected interval meter readings")
            key = (window.start, window.end)
            if key not in slots:
                raise SpotValidationError("Meter interval outside the agreed schedule")
            slots[key].append(record)
        return tuple(reconcile_measurements(group, unit=unit, as_of=as_of, policy=policy)
                     for group in slots.values())
