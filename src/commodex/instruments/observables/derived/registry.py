"""Thread-safe registry for derived observable definitions and custom implementations (Section 33.3)."""

from __future__ import annotations

from threading import RLock

from ...specifications.identifiers import _text
from .base import DerivedCalculationCallable
from .dependencies import detect_derived_cycles
from .expression import validate_expression
from .types import DerivedObservableDefinition

__all__ = (
    "DerivedObservableRegistry",
    "register_derived_observable",
)


class DerivedObservableRegistry:
    """Thread-safe registry managing derived observable definitions and registered evaluators."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._definitions: dict[str, DerivedObservableDefinition] = {}
        self._implementations: dict[str, DerivedCalculationCallable] = {}

    def register(
        self,
        definition: DerivedObservableDefinition,
        *,
        implementation: DerivedCalculationCallable | None = None,
        overwrite: bool = False,
    ) -> None:
        if not isinstance(definition, DerivedObservableDefinition):
            raise TypeError("definition must be a DerivedObservableDefinition")
        if definition.expression is not None:
            allowed = tuple(set(definition.input_dependencies) | set(definition.parameters.keys()))
            res = validate_expression(definition.expression, allowed_variables=allowed)
            if not res.is_valid:
                raise ValueError(f"Invalid expression on {definition.derived_id!r}: {'; '.join(res.errors)}")
        with self._lock:
            if not overwrite and definition.derived_id in self._definitions:
                raise ValueError(f"Derived observable {definition.derived_id!r} is already registered")
            candidate = dict(self._definitions)
            candidate[definition.derived_id] = definition
            cycles = detect_derived_cycles(candidate)
            if cycles:
                raise ValueError(f"Registering {definition.derived_id!r} creates a dependency cycle: {cycles[0]}")
            self._definitions[definition.derived_id] = definition
            if implementation is not None:
                impl_key = definition.implementation_name or definition.derived_id
                self._implementations[impl_key] = implementation

    def register_implementation(self, name: str, fn: DerivedCalculationCallable, *, overwrite: bool = False) -> None:
        key = _text(name, "name")
        if not callable(fn):
            raise TypeError("implementation must be callable")
        with self._lock:
            if not overwrite and key in self._implementations:
                raise ValueError(f"Implementation {key!r} is already registered")
            self._implementations[key] = fn

    def get(self, derived_id: str) -> DerivedObservableDefinition:
        key = _text(derived_id, "derived_id")
        with self._lock:
            if key not in self._definitions:
                raise KeyError(f"Unknown derived observable {key!r}")
            return self._definitions[key]

    def get_implementation(self, name: str) -> DerivedCalculationCallable | None:
        with self._lock:
            return self._implementations.get(name)

    def definitions_snapshot(self) -> dict[str, DerivedObservableDefinition]:
        with self._lock:
            return dict(self._definitions)

    def list_ids(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._definitions))


def register_derived_observable(
    registry: DerivedObservableRegistry,
    definition: DerivedObservableDefinition,
    *,
    implementation: DerivedCalculationCallable | None = None,
    overwrite: bool = False,
) -> DerivedObservableDefinition:
    """Register ``definition`` (and optional callable implementation) into ``registry``."""
    registry.register(definition, implementation=implementation, overwrite=overwrite)
    return definition
