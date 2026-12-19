"""Lazy public contractual observation types and offline resolution interfaces."""
from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .types import (
        ObservableDefinition, ObservableReference, Observation, ObservationContext,
        ObservationKey, ObservationSeries, ObservationSnapshot, ObservationValue, ObservationWindow,
    )
    from .requirements import ObservationRequirement
    from .registry import ObservableRegistry
    from .resolution import ObservationResolution, ObservationResolver, ResolutionPolicy
    from .protocols import ObservationProvider
    from .adapters.memory import MemoryObservationAdapter as InMemoryObservationProvider
    from .fixings import FixingProgress

    ObservationRegistry = ObservableRegistry

__all__ = (
    "ObservableDefinition", "ObservableReference", "Observation", "ObservationRequirement",
    "ObservationContext", "ObservationSeries", "ObservationRegistry", "ObservableRegistry",
    "ObservationResolver", "ObservationSnapshot", "ObservationProvider", "FixingProgress",
    "InMemoryObservationProvider", "ObservationResolution", "ResolutionPolicy",
    "ObservationKey", "ObservationValue", "ObservationWindow",
)

_MODULES = {
    "ObservationRequirement": "requirements",
    "ObservableRegistry": "registry",
    "ObservationResolution": "resolution",
    "ObservationResolver": "resolution",
    "ResolutionPolicy": "resolution",
    "ObservationProvider": "protocols",
    "MemoryObservationAdapter": "adapters.memory",
    "FixingProgress": "fixings",
}
_ALIASES = {"ObservationRegistry": "ObservableRegistry",
            "InMemoryObservationProvider": "MemoryObservationAdapter"}


def __getattr__(name):
    if name not in __all__:
        raise AttributeError(name)
    symbol = _ALIASES.get(name, name)
    module = import_module(f".{_MODULES.get(symbol, 'types')}", __name__)
    value = getattr(module, symbol)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()).union(__all__))
