"""Per-lot physical quantities, scheduled flows and monetary point exposures."""

from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType

from ..identifiers import _text
from .enums import LotSizeModel
from .quantity_profiles import QuantityProfile, _integrate_hours, calculate_profile_quantity
from .validation import positive, unit_name
from .variable_quantity import VariableQuantity


@dataclass(frozen=True, slots=True)
class BasketComponent:
    component_id: str
    amount: Decimal
    unit: str

    def __post_init__(self):
        object.__setattr__(self, "component_id", _text(self.component_id, "component_id"))
        object.__setattr__(self, "amount", positive(self.amount, "amount"))
        object.__setattr__(self, "unit", unit_name(self.unit))


@dataclass(frozen=True, slots=True)
class LotSizeSpecification:
    """Amounts describe one lot. Index multipliers use a currency per point.

    Rate models require an explicit output unit. A fixed daily allocation
    counts contractual days instead of integrating the rate over elapsed time.
    """

    model: LotSizeModel
    amount: Decimal | None = None
    unit: str | None = None
    output_unit: str | None = None
    profile: QuantityProfile | None = None
    variable: VariableQuantity | None = None
    basket: tuple[BasketComponent, ...] = ()
    fixed_daily_allocation: bool = False

    def __post_init__(self):
        from ....core.units import Q_

        model = LotSizeModel(self.model)
        object.__setattr__(self, "model", model)
        basket = tuple(self.basket)
        object.__setattr__(self, "basket", basket)
        if type(self.fixed_daily_allocation) is not bool:
            raise TypeError("fixed_daily_allocation must be boolean")
        if model == LotSizeModel.BASKET:
            if not basket or not all(isinstance(c, BasketComponent) for c in basket):
                raise ValueError("Expected basket components")
            if len({c.component_id for c in basket}) != len(basket):
                raise ValueError("Duplicate basket component")
            if any(v is not None for v in (self.unit, self.amount, self.variable, self.profile,
                                           self.output_unit)) or self.fixed_daily_allocation:
                raise ValueError("Each basket component specifies its own amount and unit")
            return
        if basket:
            raise ValueError("Components require a basket lot")
        object.__setattr__(self, "unit", unit_name(self.unit))
        rate = model in (LotSizeModel.DELIVERY_RATE, LotSizeModel.PROFILED_RATE)
        if self.fixed_daily_allocation and model != LotSizeModel.DELIVERY_RATE:
            raise ValueError("Fixed allocations require a constant daily rate")
        if self.profile is not None and (not rate or not isinstance(self.profile, QuantityProfile)):
            raise ValueError("Expected a delivery rate and QuantityProfile")
        if model == LotSizeModel.PROFILED_RATE and self.profile is None:
            raise ValueError("Profiled rate requires a quantity profile")
        if model == LotSizeModel.DELIVERY_RATE and self.profile and self.profile.interval_amounts:
            raise ValueError("Use a profiled lot for per-interval amounts")
        if model in (LotSizeModel.VARIABLE_QUANTITY, LotSizeModel.CUSTOM):
            if not isinstance(self.variable, VariableQuantity):
                raise ValueError("Variable and custom quantities require an external input reference")
        elif self.variable is not None:
            raise ValueError("Unexpected variable input")
        if self.variable is not None or model == LotSizeModel.PROFILED_RATE:
            if self.amount is not None:
                raise ValueError("Supply amounts at resolution for variable or profiled lots")
        else:
            object.__setattr__(self, "amount", positive(self.amount, "amount"))
        if rate and self.output_unit is None:
            raise ValueError("Rate requires an output_unit")
        target = unit_name(self.output_unit or self.unit)
        object.__setattr__(self, "output_unit", target)
        sample = Q_(Decimal(1), self.unit)
        if self.fixed_daily_allocation and ("day", -1) not in sample.to_tuple()[1]:
            raise ValueError("Fixed daily allocation requires units per day")
        if rate and not (self.profile and self.profile.interval_amounts):
            sample *= Q_(1, "hour")
        sample.to(target)
        if model == LotSizeModel.INDEX_MULTIPLIER:
            from ....core.units.currencies import parse_currency

            parse_currency(target)

    def resolve(self, *, schedule=None, values=None, inputs=None):
        from ....core.units import Q_

        if values is not None and self.model != LotSizeModel.PROFILED_RATE:
            raise ValueError("Interval values require a profiled lot")
        if self.model == LotSizeModel.BASKET:
            return MappingProxyType({c.component_id: Q_(c.amount, c.unit) for c in self.basket})
        if self.model == LotSizeModel.PROFILED_RATE:
            if schedule is None or values is None:
                raise ValueError("A schedule and interval values are required")
            return calculate_profile_quantity(
                self.profile, schedule, values, unit=self.unit, output_unit=self.output_unit
            )
        if self.model == LotSizeModel.DELIVERY_RATE:
            from ....core.conventions.day_count import count_delivery_days, count_delivery_hours
            from ....core.units.temporal import ContractFlowBasis, daily_flow_to_volume

            if schedule is None:
                raise ValueError("Delivery rate requires a Calendar schedule")
            if self.profile:
                self.profile.check_schedule(schedule)
                self.profile.check_value(self.amount)
            if self.fixed_daily_allocation:
                return daily_flow_to_volume(
                    Q_(self.amount, self.unit), flow_basis=ContractFlowBasis.FIXED_DAILY_ALLOCATION,
                    delivery_days=count_delivery_days(schedule), target_unit=self.output_unit,
                )
            return _integrate_hours(self.amount * count_delivery_hours(schedule), self.unit, self.output_unit)
        amount = self.variable.resolve(inputs) if self.variable else self.amount
        return Q_(amount, self.unit).to(self.output_unit)


def calculate_lot_size(specification: LotSizeSpecification, **context):
    return specification.resolve(**context)
