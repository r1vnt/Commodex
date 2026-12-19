"""Validation for derived observable definitions, graphs, expressions, and provenance (Section 33)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from .dependencies import detect_derived_cycles
from .expression import validate_expression
from .types import DerivedObservableDefinition, DerivedObservation, fingerprint_derivation

__all__ = (
    "DerivedValidationIssue",
    "DerivedValidationResult",
    "validate_derived_definition",
    "validate_derived_graph",
    "validate_derived_observation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class DerivedValidationIssue:
    """Structured diagnostic emitted during derived observable validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class DerivedValidationResult:
    """Immutable validation report for derived observables."""

    is_valid: bool
    issues: tuple[DerivedValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def validate_derived_definition(definition: DerivedObservableDefinition) -> DerivedValidationResult:
    """Validate expression safety and variable bindings on a :class:`DerivedObservableDefinition`."""
    if not isinstance(definition, DerivedObservableDefinition):
        raise TypeError("definition must be a DerivedObservableDefinition")
    issues: list[DerivedValidationIssue] = []

    if definition.expression is not None:
        allowed = tuple(set(definition.input_dependencies) | set(definition.parameters.keys()))
        res = validate_expression(definition.expression, allowed_variables=allowed)
        if not res.is_valid:
            for err in res.errors:
                issues.append(
                    DerivedValidationIssue(
                        code="INVALID_EXPRESSION",
                        message=err,
                        field_path="expression",
                    )
                )
    elif definition.implementation_name is None:
        issues.append(
            DerivedValidationIssue(
                code="MISSING_EVALUATION_MECHANISM",
                message="Definition must declare either an expression or an implementation_name",
                field_path="expression",
            )
        )

    return DerivedValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_derived_graph(
    definitions: Mapping[str, DerivedObservableDefinition],
) -> DerivedValidationResult:
    """Validate an entire derived-observable dependency graph for cycles and expression errors."""
    issues: list[DerivedValidationIssue] = []
    cycles = detect_derived_cycles(definitions)
    for cyc in cycles:
        issues.append(
            DerivedValidationIssue(
                code="CIRCULAR_DERIVED_DEPENDENCY",
                message=f"Circular dependency cycle: {' -> '.join(cyc)}",
                field_path="input_dependencies",
            )
        )
    for defn in definitions.values():
        sub = validate_derived_definition(defn)
        issues.extend(sub.issues)

    return DerivedValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_derived_observation(obs: DerivedObservation) -> DerivedValidationResult:
    """Verify a :class:`DerivedObservation` retains complete provenance and a matching deterministic fingerprint."""
    if not isinstance(obs, DerivedObservation):
        raise TypeError("obs must be a DerivedObservation")
    issues: list[DerivedValidationIssue] = []

    if not obs.provenance.inputs_used:
        issues.append(
            DerivedValidationIssue(
                code="MISSING_PROVENANCE_INPUTS",
                message=f"Derived observation {obs.observation_id!r} has empty provenance.inputs_used",
                field_path="provenance.inputs_used",
            )
        )
    expected_fp = fingerprint_derivation(
        derived_id=obs.provenance.derived_id,
        kind=obs.provenance.kind,
        inputs_used=obs.provenance.inputs_used,
        parameters_used=obs.provenance.parameters_used,
        expression_or_formula=obs.provenance.expression_or_formula,
    )
    if obs.provenance.fingerprint != expected_fp:
        issues.append(
            DerivedValidationIssue(
                code="DERIVATION_FINGERPRINT_MISMATCH",
                message="Recorded provenance fingerprint does not match recomputed deterministic digest",
                field_path="provenance.fingerprint",
            )
        )

    return DerivedValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
