"""Deterministic multi-stage evaluator resolving transitive derived observable graphs (Section 33.3)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ..enums import ObservationStatus
from .dependencies import topological_derivation_order
from .expression import evaluate_declarative_expression
from .registry import DerivedObservableRegistry
from .types import (
    DerivationProvenance,
    DerivedInputValue,
    DerivedObservableDefinition,
    DerivedObservation,
    _exact_decimal,
)

__all__ = (
    "resolve_derived_inputs",
    "evaluate_derived_observable",
    "get_derivation_provenance",
)


def resolve_derived_inputs(
    definition: DerivedObservableDefinition,
    available_inputs: Mapping[str, DerivedInputValue],
) -> dict[str, DerivedInputValue]:
    """Resolve all direct required inputs for ``definition`` from ``available_inputs``, raising if any are missing."""
    if not isinstance(definition, DerivedObservableDefinition):
        raise TypeError("definition must be a DerivedObservableDefinition")
    resolved: dict[str, DerivedInputValue] = {}
    missing: list[str] = []
    for dep in definition.input_dependencies:
        if dep not in available_inputs:
            missing.append(dep)
        else:
            val = available_inputs[dep]
            if not isinstance(val, DerivedInputValue):
                raise TypeError(f"Input {dep!r} must be a DerivedInputValue")
            resolved[dep] = val
    if missing:
        raise KeyError(f"Missing required input observation(s) for {definition.derived_id!r}: {missing}")
    return resolved


def _derive_status(inputs: Mapping[str, DerivedInputValue]) -> ObservationStatus:
    statuses = [v.status for v in inputs.values()]
    if any(s in (ObservationStatus.PRELIMINARY, ObservationStatus.PROVISIONAL) for s in statuses):
        return ObservationStatus.PRELIMINARY
    if any(s is ObservationStatus.CORRECTED for s in statuses):
        return ObservationStatus.CORRECTED
    return ObservationStatus.FINAL


def evaluate_derived_observable(
    derived_id: str,
    *,
    registry: DerivedObservableRegistry,
    supplied_inputs: Mapping[str, DerivedInputValue],
    override_parameters: Mapping[str, Any] | None = None,
    observation_id: str | None = None,
    as_of_date: date | None = None,
    timestamp: datetime | None = None,
) -> DerivedObservation:
    """Evaluate ``derived_id`` (including any transitive derived dependencies) with full provenance."""
    defs = registry.definitions_snapshot()
    order = topological_derivation_order(derived_id, defs)

    working_inputs: dict[str, DerivedInputValue] = dict(supplied_inputs)
    last_obs: DerivedObservation | None = None

    for node_id in order:
        defn = defs[node_id]
        resolved = resolve_derived_inputs(defn, working_inputs)
        params = dict(defn.parameters)
        if node_id == derived_id and override_parameters:
            params.update(override_parameters)

        impl_key = defn.implementation_name or defn.derived_id
        impl = registry.get_implementation(impl_key)

        if impl is not None:
            val = _exact_decimal(impl(resolved, params), f"result[{node_id}]")
            formula = defn.expression or f"registered:{impl_key}"
        elif defn.expression is not None:
            env: dict[str, Decimal | int | str] = {k: v.value for k, v in resolved.items()}
            for pk, pv in params.items():
                if isinstance(pv, (Decimal, int)) and not isinstance(pv, bool):
                    env[pk] = pv
            val = evaluate_declarative_expression(defn.expression, env)
            formula = defn.expression
        else:
            raise ValueError(
                f"Derived observable {node_id!r} has neither a declarative expression nor a registered implementation"
            )

        prov = DerivationProvenance(
            derived_id=defn.derived_id,
            kind=defn.kind,
            inputs_used=resolved,
            parameters_used=params,
            expression_or_formula=formula,
            dependency_order=order,
        )
        obs = DerivedObservation(
            observation_id=(observation_id if node_id == derived_id and observation_id else f"DERIVED-{node_id}"),
            derived_id=defn.derived_id,
            value=val,
            unit=defn.output_unit,
            currency=defn.output_currency,
            as_of_date=as_of_date,
            timestamp=timestamp,
            status=_derive_status(resolved),
            provenance=prov,
        )
        working_inputs[node_id] = DerivedInputValue(
            observable_id=node_id,
            value=obs.value,
            unit=obs.unit,
            currency=obs.currency,
            observation_id=obs.observation_id,
            timestamp=obs.timestamp,
            observation_date=obs.as_of_date,
            status=obs.status,
        )
        last_obs = obs

    assert last_obs is not None
    return last_obs


def get_derivation_provenance(obs: DerivedObservation) -> DerivationProvenance:
    """Return the immutable :class:`DerivationProvenance` attached to a :class:`DerivedObservation`."""
    if not isinstance(obs, DerivedObservation):
        raise TypeError("obs must be a DerivedObservation")
    return obs.provenance
