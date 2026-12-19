"""Compose selected requirements across commodities without silently overriding terms."""
from ..exceptions import ObservableDefinitionError
from ..requirements import ObservationRequirement


def compose_requirements(*groups):
    result = {}
    for group in groups:
        for item in group:
            if not isinstance(item, ObservationRequirement):
                raise TypeError("Expected a bound observation requirement")
            if result.setdefault(item.requirement_id, item) != item:
                raise ObservableDefinitionError(f"Conflicting requirement {item.requirement_id}")
    return tuple(result.values())
