"""External contractual inputs, independent of the values supplied to evaluate them."""

from dataclasses import dataclass, replace

from ..base.types import ObservationRequirement
from .enums import PriceType, QuantityBasis
from .exceptions import SpotValidationError
from .terms import QuantityTerms, SpotPricingTerms, SpotSettlementTerms


@dataclass(frozen=True, slots=True, kw_only=True)
class SpotRequirements:
    observations: tuple[ObservationRequirement, ...] = ()
    documents: tuple[str, ...] = ()
    inputs: tuple[str, ...] = ()

    def __post_init__(self):
        observations = tuple(self.observations)
        if not all(isinstance(item, ObservationRequirement) for item in observations):
            raise SpotValidationError("Expected Base observation requirements")
        if len({item.requirement_id for item in observations}) != len(observations):
            raise SpotValidationError("Duplicate observation requirement")
        object.__setattr__(self, "observations", observations)
        for name in ("documents", "inputs"):
            values = getattr(self, name)
            if isinstance(values, str):
                raise SpotValidationError(f"Expected a collection of {name}")
            values = tuple(values)
            if any(not isinstance(item, str) or not item.strip() for item in values):
                raise SpotValidationError(f"Invalid {name}")
            object.__setattr__(self, name, tuple(dict.fromkeys(values)))

    def for_terms(self, quantity: QuantityTerms, pricing: SpotPricingTerms,
                  settlement: SpotSettlementTerms) -> "SpotRequirements":
        observations = list(self.observations)
        inputs = list(self.inputs)
        if "spot_fixings" in pricing.parameters:
            from .pricing.formula import get_fixings

            for fixing in get_fixings(pricing):
                observations.append(ObservationRequirement(
                    requirement_id=fixing.name, observation_type="benchmark",
                    observable_reference=fixing.reference, currency=pricing.currency, unit=pricing.quotation_unit,
                    observation_schedule_reference=pricing.parameters.get("schedule_id"),
                ))
        if "election_window" in pricing.parameters:
            inputs.append("price_election")
        benchmark = pricing.benchmark_reference
        if benchmark and not any(item.reference_id == benchmark.benchmark_id for item in observations):
            observations.append(ObservationRequirement(
                requirement_id=benchmark.benchmark_id, observation_type="benchmark",
                reference_id=benchmark.benchmark_id, currency=pricing.currency, unit=pricing.quotation_unit,
            ))
        elif not benchmark and pricing.price_type == PriceType.FLOATING and not observations:
            inputs.append("floating_price")
        if pricing.provisional_pricing:
            inputs.append("final_price")
        if quantity.basis in set(QuantityBasis) - {QuantityBasis.FIXED}:
            inputs.append(f"{quantity.basis}_quantity")
        if pricing.currency and settlement.settlement_currency and pricing.currency != settlement.settlement_currency:
            inputs.append(f"fx:{pricing.currency}/{settlement.settlement_currency}")
        return replace(self, observations=tuple(observations), inputs=tuple(inputs))
