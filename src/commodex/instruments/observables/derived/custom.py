"""Registration helpers for bespoke custom derived observables (callable or declarative expression) (Section 33.3)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from .base import DerivedCalculationCallable
from .registry import DerivedObservableRegistry, register_derived_observable
from .types import DerivedObservableDefinition, DerivedObservableKind

__all__ = (
    "register_expression_observable",
    "register_custom_observable",
)


def register_expression_observable(
    registry: DerivedObservableRegistry,
    *,
    derived_id: str,
    input_dependencies: Sequence[str],
    expression: str,
    output_unit: str,
    output_currency: str | None = None,
    parameters: Mapping[str, Any] | None = None,
    description: str | None = None,
    overwrite: bool = False,
) -> DerivedObservableDefinition:
    """Register a safe declarative-expression derived observable into ``registry``."""
    defn = DerivedObservableDefinition(
        derived_id=derived_id,
        kind=DerivedObservableKind.EXPRESSION,
        input_dependencies=tuple(input_dependencies),
        output_unit=output_unit,
        output_currency=output_currency,
        expression=expression,
        parameters=parameters or {},
        description=description,
    )
    return register_derived_observable(registry, defn, overwrite=overwrite)


def register_custom_observable(
    registry: DerivedObservableRegistry,
    *,
    derived_id: str,
    input_dependencies: Sequence[str],
    implementation: DerivedCalculationCallable,
    output_unit: str,
    output_currency: str | None = None,
    parameters: Mapping[str, Any] | None = None,
    implementation_name: str | None = None,
    description: str | None = None,
    overwrite: bool = False,
) -> DerivedObservableDefinition:
    """Register a custom Python callable derived observable into ``registry``."""
    defn = DerivedObservableDefinition(
        derived_id=derived_id,
        kind=DerivedObservableKind.CUSTOM,
        input_dependencies=tuple(input_dependencies),
        output_unit=output_unit,
        output_currency=output_currency,
        parameters=parameters or {},
        implementation_name=implementation_name or derived_id,
        description=description,
    )
    return register_derived_observable(registry, defn, implementation=implementation, overwrite=overwrite)
