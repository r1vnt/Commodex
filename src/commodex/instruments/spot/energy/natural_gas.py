"""Contractual gas labels and elapsed rates use the supplied gas-system clock."""

from dataclasses import dataclass
from enum import StrEnum

from ....core.calendar.periods.arithmetic import clip_period
from ....core.calendar.physical.common import DeliveryConvention
from ....core.calendar.physical.gas_days import delivered_gas_quantity, gas_day, resolve_gas_period
from ....core.calendar.physical.load_profiles import apply_load_profile
from ....core.calendar.types import TimeInterval
from ....core.units import Q_
from ...specifications.identifiers import _text
from ..exceptions import SpotValidationError
from ..quantities import MeasurementPolicy, QuantityStage, reconcile_measurements
from ..references import LocationReference
from .common import BalanceObligation, EnergySpot, is_volume, unsigned


class GasProduct(StrEnum):
    WITHIN_DAY = "within_day"
    BALANCE_OF_DAY = "balance_of_day"
    DAY_AHEAD = "day_ahead"
    WEEKEND = "weekend"


@dataclass(frozen=True, slots=True, kw_only=True)
class NaturalGasSpot(EnergySpot):
    product: GasProduct
    convention: DeliveryConvention
    hub: LocationReference
    interruption_rule: str | None = None
    balance_obligation: BalanceObligation | None = None
    volume_unit: str = "m^3"

    def __post_init__(self):
        EnergySpot.__post_init__(self)
        object.__setattr__(self, "product", GasProduct(self.product))
        if not isinstance(self.convention, DeliveryConvention) or self.convention.kind != "gas":
            raise SpotValidationError("A gas system convention is required")
        if not isinstance(self.hub, LocationReference):
            raise TypeError("Expected a hub or pipeline reference")
        if self.interruption_rule is not None:
            _text(self.interruption_rule, "interruption rule")
        if self.balance_obligation is not None and not isinstance(self.balance_obligation, BalanceObligation):
            raise TypeError("Expected a separate imbalance obligation")
        if not is_volume(self.volume_unit):
            raise SpotValidationError("Expected a gas volume unit")
        self.require_price_basis("MWh", self.volume_unit)

    def period(self, delivery, *, context, window: TimeInterval | None = None):
        """Weekend products take a supplied Calendar tenor. Intraday products require explicit bounds."""
        if self.product == GasProduct.WEEKEND:
            if window is not None:
                raise SpotValidationError("Supply the weekend tenor directly")
            return resolve_gas_period(delivery, self.convention, context=context)
        period = gas_day(delivery, self.convention, context=context)
        if self.product == GasProduct.DAY_AHEAD:
            if window is not None:
                raise SpotValidationError("Day-ahead products use a complete gas day")
            return period
        if not isinstance(window, TimeInterval) or not TimeInterval(period.start, period.end).contains(window):
            raise SpotValidationError("Supply a nonempty window within the gas day")
        if self.product == GasProduct.BALANCE_OF_DAY and window.end != period.end:
            raise SpotValidationError("Balance-of-day delivery must run to the gas boundary")
        return clip_period(period, window.start, window.end)

    def resolve_metering(self, records, *, as_of, unit, policy=MeasurementPolicy()):
        """Resolve competing measurements for one supplied gas delivery interval."""
        if not (is_volume(unit) or Q_(1, unit).is_compatible_with("MJ")):
            raise SpotValidationError("Expected gas energy or volume")
        records = tuple(records)
        if any(record.quantity_stage != QuantityStage.METERED for record in records):
            raise SpotValidationError("Expected metered gas records")
        return reconcile_measurements(records, as_of=as_of, unit=unit, policy=policy)

    def scheduled_quantity(self, delivery, *, context, target_unit, window=None, rate=None,
                           quantity_per_day=None, profile=None):
        period = self.period(delivery, context=context, window=window)
        if not (is_volume(target_unit) or Q_(1, target_unit).is_compatible_with("MJ")):
            raise SpotValidationError("Gas quantities must be energy or volume")
        if profile is not None:
            if rate is not None or quantity_per_day is not None:
                raise SpotValidationError("Supply only one delivery basis")
            if profile.basis != "rate" or any(point.magnitude < 0 for point in profile.points):
                raise SpotValidationError("Supply a nonnegative gas rate profile")
            return apply_load_profile(period, profile, target_unit=target_unit).total_quantity()
        return delivered_gas_quantity(
            period, rate=unsigned(rate) if rate is not None else None,
            quantity_per_day=unsigned(quantity_per_day) if quantity_per_day is not None else None,
            target_unit=target_unit,
        )
