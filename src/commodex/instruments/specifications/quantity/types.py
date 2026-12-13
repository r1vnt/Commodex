"""Product-level quantity terms. Execution data is supplied only at calculation time."""

from dataclasses import dataclass

from .contract_multiplier import ContractMultiplierSpecification
from .contract_size import ContractSizeSpecification, calculate_contract_size
from .enums import LotSizeModel, MultiplierType
from .lot_size import LotSizeSpecification
from .measurement_basis import MeasurementBasisConvention
from .minimum_delivery import DeliveryQuantityLimits
from .tolerances import QuantityToleranceSpecification
from .trade_size import TradeSizeSpecification


@dataclass(frozen=True, slots=True)
class QuantitySpecification:
    lot_size: LotSizeSpecification
    contract_size: ContractSizeSpecification = ContractSizeSpecification()
    trade_size: TradeSizeSpecification = TradeSizeSpecification()
    multiplier: ContractMultiplierSpecification | None = None
    measurement_basis: MeasurementBasisConvention | None = None
    delivery_limits: DeliveryQuantityLimits | None = None
    tolerances: tuple[QuantityToleranceSpecification, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "tolerances", tuple(self.tolerances))
        self.validate()

    def validate(self):
        for value, kind in ((self.lot_size, LotSizeSpecification),
                            (self.contract_size, ContractSizeSpecification),
                            (self.trade_size, TradeSizeSpecification)):
            if not isinstance(value, kind):
                raise TypeError(f"Expected {kind.__name__}")
        for value, kind in ((self.multiplier, ContractMultiplierSpecification),
                            (self.measurement_basis, MeasurementBasisConvention),
                            (self.delivery_limits, DeliveryQuantityLimits)):
            if value is not None and not isinstance(value, kind):
                raise TypeError(f"Expected {kind.__name__}")
        if not all(isinstance(item, QuantityToleranceSpecification) for item in self.tolerances):
            raise TypeError("Expected quantity tolerance specifications")
        if self.multiplier is not None:
            model, kind = self.lot_size.model, self.multiplier.kind
            if kind == MultiplierType.RATE_DURATION and model not in (
                LotSizeModel.DELIVERY_RATE, LotSizeModel.PROFILED_RATE
            ):
                raise ValueError("Rate-duration multiplier requires a rate lot")
            if kind == MultiplierType.BASKET and model != LotSizeModel.BASKET:
                raise ValueError("Basket multiplier requires a basket lot")
            if model == LotSizeModel.BASKET and self.multiplier.includes_contract_size and kind != MultiplierType.BASKET:
                raise ValueError("Cannot replace basket quantities with a scalar")

    def validate_trade(self, size, **context):
        self.trade_size.validate(size, lots_per_contract=self.contract_size.lots_per_contract, **context)

    def quantity(self, *, contracts=1, **context):
        return calculate_contract_size(self, contracts=contracts, **context)
