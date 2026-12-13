"""Consistency checks for contract delivery selections and external location IDs."""

from .location_differentials import LocationDifferential


def validate_delivery_specification(specification, registry=None):
    from .types import DeliverySpecification

    if not isinstance(specification, DeliverySpecification):
        raise TypeError("Expected DeliverySpecification")
    if specification.incoterm is not None and specification.bilateral_terms is not None:
        raise ValueError("Choose Incoterm or bilateral terms")
    if registry is not None:
        specification.eligible_locations.validate(registry)
    seen = set()
    for rule in specification.differentials:
        if not isinstance(rule, LocationDifferential):
            raise TypeError("Expected LocationDifferential records")
        if rule in seen:
            raise ValueError("Duplicate location differential")
        seen.add(rule)
        if registry is not None:
            registry.get(rule.location_id)
    if specification.substitution is not None:
        alternatives = set()
        for option in specification.substitution.permitted_options:
            key = (option.location_id, option.grade_id)
            if key in alternatives:
                raise ValueError("Ambiguous substitution terms for the same location and grade")
            alternatives.add(key)
            if registry is not None and option.location_id is not None:
                registry.get(option.location_id)
