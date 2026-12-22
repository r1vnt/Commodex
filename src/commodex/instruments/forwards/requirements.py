"""Declarative forward inputs. A settlement fixing is separate from an agreed price."""

from dataclasses import dataclass

from .pricing.formula import fixing_sources
from .exceptions import ForwardValidationError
from .types import ObservationRequirement


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardRequirements:
    observations: tuple[ObservationRequirement, ...] = ()
    events: tuple[str, ...] = ()
    inputs: tuple[str, ...] = ()

    def __post_init__(self):
        observations = tuple(self.observations)
        if not all(isinstance(r, ObservationRequirement) for r in observations):
            raise ForwardValidationError("Invalid observation requirement")
        if len({r.requirement_id for r in observations}) != len(observations):
            raise ForwardValidationError("Duplicate observation requirement")
        object.__setattr__(self, "observations", observations)
        for name in ("events", "inputs"):
            values = getattr(self, name)
            if isinstance(values, str):
                raise ForwardValidationError("Supply a sequence of names")
            values = tuple(values)
            if any(not isinstance(v, str) or not v.strip() for v in values):
                raise ForwardValidationError("Invalid requirement name")
            object.__setattr__(self, name, tuple(dict.fromkeys(values)))

    def for_terms(self, instrument, quantity, settlement):
        p, s = instrument.pricing_terms, settlement
        observations = list(self.observations)
        inputs = list(self.inputs)
        events = list(self.events)
        benchmark = p.benchmark_reference
        if "forward_election" in p.parameters:
            inputs.append("price_election")
        for fixing, source in fixing_sources(p):
            observations.append(ObservationRequirement(
                requirement_id=fixing.name, observation_type="benchmark", observable_reference=fixing.reference,
                currency=source.currency, unit=source.quotation_unit,
                observation_schedule_reference=source.parameters.get("schedule_id"),
            ))
        if p.provisional_pricing:
            inputs.append("final_price")
        if benchmark and not any(o.reference_id == benchmark.benchmark_id for o in observations):
            observations.append(ObservationRequirement(
                requirement_id="pricing_benchmark", observation_type="benchmark",
                reference_id=benchmark.benchmark_id, currency=benchmark.currency or p.currency,
                unit=benchmark.unit or p.quotation_unit,
            ))
        if s.settlement_method in ("cash", "non_deliverable"):
            if not any(o.observation_type == "settlement_price" for o in observations):
                inputs.append("settlement_price")
        else:
            events.append("registry_transfer" if s.settlement_method == "registry" else "delivery")
        if s.settlement_currency and s.settlement_currency != p.currency:
            pair = f"{p.currency}/{s.settlement_currency}"
            if not any(o.reference_id == pair for o in observations):
                observations.append(ObservationRequirement(
                    requirement_id="settlement_fx", observation_type="fx", reference_id=pair))
        if quantity.basis and quantity.basis != "fixed":
            inputs.append(f"{quantity.basis}_quantity")
        if instrument.flexibility_terms and instrument.flexibility_terms.rule_reference:
            inputs.append(instrument.flexibility_terms.rule_reference)
        return ForwardRequirements(observations=observations, inputs=inputs, events=events)
