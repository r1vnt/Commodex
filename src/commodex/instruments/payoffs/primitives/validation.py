"""Static and structural validation for payoff primitive expression trees (Section 5.1 & 5.3)."""

from __future__ import annotations

from dataclasses import dataclass

from .types import (
    DimensionalError,
    PrimitiveDomainError,
    PrimitiveError,
    PrimitiveNode,
)

__all__ = (
    "PrimitiveValidationIssue",
    "PrimitiveValidationReport",
    "validate_primitive",
)


@dataclass(frozen=True, slots=True)
class PrimitiveValidationIssue:
    """A single validation finding discovered while inspecting a primitive tree."""

    code: str
    message: str
    node_type: str
    symbolic: str


@dataclass(frozen=True, slots=True)
class PrimitiveValidationReport:
    """Immutable validation summary for a :class:`PrimitiveNode` tree."""

    is_valid: bool
    issues: tuple[PrimitiveValidationIssue, ...] = ()
    required_variables: frozenset[str] = frozenset()
    node_count: int = 0


def validate_primitive(node: PrimitiveNode) -> PrimitiveValidationReport:
    """Validate structural integrity and statically check constant subtrees for dimensional/domain errors."""
    if not isinstance(node, PrimitiveNode):
        raise TypeError(f"Expected PrimitiveNode (got {type(node).__name__})")

    issues: list[PrimitiveValidationIssue] = []
    node_count = 0

    def _visit(current: PrimitiveNode) -> None:
        nonlocal node_count
        node_count += 1

        # If a subtree has no free variables, dry-run evaluate to catch static dimensional or domain contradictions
        if not current.required_variables():
            try:
                current.evaluate({})
            except DimensionalError as exc:
                issues.append(
                    PrimitiveValidationIssue(
                        code="STATIC_DIMENSIONAL_ERROR",
                        message=str(exc),
                        node_type=type(current).__name__,
                        symbolic=current.to_symbolic(),
                    )
                )
                return
            except PrimitiveDomainError as exc:
                issues.append(
                    PrimitiveValidationIssue(
                        code="STATIC_DOMAIN_ERROR",
                        message=str(exc),
                        node_type=type(current).__name__,
                        symbolic=current.to_symbolic(),
                    )
                )
                return
            except PrimitiveError as exc:
                issues.append(
                    PrimitiveValidationIssue(
                        code="STATIC_PRIMITIVE_ERROR",
                        message=str(exc),
                        node_type=type(current).__name__,
                        symbolic=current.to_symbolic(),
                    )
                )
                return

        for child in current.children():
            _visit(child)

    _visit(node)
    return PrimitiveValidationReport(
        is_valid=len(issues) == 0,
        issues=tuple(issues),
        required_variables=node.required_variables(),
        node_count=node_count,
    )
