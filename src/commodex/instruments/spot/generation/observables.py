"""Declare requirements independently of the availability of external observations."""

from dataclasses import replace

from ...observables.requirements import ObservationRequirement
from ...observables.types import ObservableReference
from ..exceptions import SpotValidationError


def required_observables(source, context=None) -> tuple[ObservationRequirement, ...]:
    """Use contractual input keys as unbound references unless explicitly mapped."""
    from ..pricing.formula import get_fixings

    instrument = getattr(source, "instrument", source)
    if context and context.instrument_id not in (None, instrument.instrument_id):
        raise SpotValidationError("Observation context belongs to another instrument")
    terms = instrument.pricing_terms
    requirements = instrument.get_requirements()
    fixings = {item.name: item for item in get_fixings(terms)}
    output = {}
    for item in requirements.observations:
        fixing = fixings.get(item.requirement_id)
        if fixing:
            req = replace(
                fixing.requirement(terms.quotation_unit, terms.currency),
                observation_schedule_reference=item.observation_schedule_reference,
                metadata={"publication": fixing.publication, "pinned_revision": fixing.pinned_revision},
            )
        else:
            req = ObservationRequirement(
                requirement_id=item.requirement_id,
                observable_reference=(item.observable_reference
                                      if isinstance(item.observable_reference, ObservableReference)
                                      else ObservableReference(observable_id=item.reference_id)),
                required_unit=item.required_unit, required_currency=item.required_currency,
                observation_schedule_reference=item.observation_schedule_reference,
                missing_data_policy=item.missing_data_policy or "error", required=item.required,
                metadata={"observation_type": item.observation_type},
            )
        output[req.requirement_id] = req

    basis_key = f"{instrument.quantity_terms.basis}_quantity"
    inputs = list(requirements.inputs)
    currency = instrument.payment_terms and instrument.payment_terms.payment_currency
    if currency and terms.currency and currency != terms.currency:
        inputs.append(f"fx:{terms.currency}/{currency}")
    for key in inputs:
        if key in output:
            continue
        if key == basis_key:
            kind = "measurement"
        elif key.startswith("fx:"):
            kind = "fx"
        elif key == "assay" or key.startswith("assay:"):
            kind = "assay"
        elif key == "floating_price":
            kind = "benchmark"
        else:
            continue
        output[key] = ObservationRequirement(
            requirement_id=key, observable_reference=ObservableReference(observable_id=key),
            required_unit=instrument.get_quantity_definition().unit if kind == "measurement" else None,
            metadata={"observation_type": kind, "unbound": True},
        )
    return tuple(output.values())
