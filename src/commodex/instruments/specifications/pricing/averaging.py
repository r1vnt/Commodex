"""Average-price specifications referencing observation schedules and weighting."""

from __future__ import annotations

from dataclasses import dataclass

from ....core.conventions.settlement.averaging import MedianRule, TrimRule
from ....core.units.registry import parse_unit
from ..identifiers import _text
from .enums import (
    AveragingMethod,
    GeometricDomainPolicy,
    ObservationSelection,
    WeightBasis,
)
from .pricing_period import PricingPeriodSpecification

__all__ = [
    "AveragePriceSpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


@dataclass(frozen=True, slots=True)
class AveragePriceSpecification:
    """Declarative average-price specification (benchmark, observation schedule, weighting)."""

    benchmark_id: str
    observation_schedule: PricingPeriodSpecification
    averaging_method: AveragingMethod | str = AveragingMethod.ARITHMETIC_MEAN
    weight_basis: WeightBasis | str = WeightBasis.EQUAL
    observation_selection: ObservationSelection | str = ObservationSelection.SETTLEMENT
    currency: str | None = None
    quotation_unit: str | None = None
    minimum_observations: int = 1
    geometric_domain_policy: GeometricDomainPolicy | str = GeometricDomainPolicy.STRICTLY_POSITIVE
    median_rule: MedianRule | None = None
    trim_rule: TrimRule | None = None
    rounding_decimals: int | None = None
    round_observations_before_averaging: bool = False
    allow_negative_prices: bool = True
    custom_aggregator_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "benchmark_id", _text(self.benchmark_id, "benchmark_id"))
        if not isinstance(self.observation_schedule, PricingPeriodSpecification):
            raise TypeError("observation_schedule must be a PricingPeriodSpecification")
        method = AveragingMethod(self.averaging_method)
        object.__setattr__(self, "averaging_method", method)
        basis = WeightBasis(self.weight_basis)
        object.__setattr__(self, "weight_basis", basis)
        object.__setattr__(self, "observation_selection", ObservationSelection(self.observation_selection))
        ccy = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", ccy.upper() if ccy is not None else None)
        unit = _opt_text(self.quotation_unit, "quotation_unit")
        if unit is not None:
            parse_unit(unit)
        object.__setattr__(self, "quotation_unit", unit)

        if isinstance(self.minimum_observations, bool) or not isinstance(self.minimum_observations, int):
            raise TypeError("minimum_observations must be an integer")
        if self.minimum_observations < 1:
            raise ValueError("minimum_observations must be at least 1")

        geom_policy = GeometricDomainPolicy(self.geometric_domain_policy)
        object.__setattr__(self, "geometric_domain_policy", geom_policy)
        if self.median_rule is not None and not isinstance(self.median_rule, MedianRule):
            raise TypeError("median_rule must be a MedianRule")
        if self.trim_rule is not None and not isinstance(self.trim_rule, TrimRule):
            raise TypeError("trim_rule must be a TrimRule")
        if self.rounding_decimals is not None:
            if isinstance(self.rounding_decimals, bool) or not isinstance(self.rounding_decimals, int):
                raise TypeError("rounding_decimals must be an integer")
            if self.rounding_decimals < 0:
                raise ValueError("rounding_decimals cannot be negative")
        if type(self.round_observations_before_averaging) is not bool:
            raise TypeError("round_observations_before_averaging must be bool")
        if type(self.allow_negative_prices) is not bool:
            raise TypeError("allow_negative_prices must be bool")

        custom_id = _opt_text(self.custom_aggregator_id, "custom_aggregator_id")
        if method is AveragingMethod.CUSTOM_AGGREGATION and custom_id is None:
            raise ValueError("custom_aggregator_id is required when averaging_method='custom_aggregation'")
        object.__setattr__(self, "custom_aggregator_id", custom_id)

        if method is AveragingMethod.GEOMETRIC_MEAN and self.allow_negative_prices:
            raise ValueError(
                "Geometric mean averaging cannot allow negative prices; set allow_negative_prices=False"
            )
        if method is AveragingMethod.TRIMMED_MEAN and self.trim_rule is None:
            raise ValueError("trim_rule is required when averaging_method='trimmed_mean'")
