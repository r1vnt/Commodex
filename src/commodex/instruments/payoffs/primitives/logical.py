"""Strict boolean logical primitives: AND, OR, NOT, XOR (Section 5.2)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .types import BooleanValue, PrimitiveDomainError, PrimitiveNode

__all__ = (
    "And",
    "Or",
    "Not",
    "Xor",
    "logical_and",
    "logical_or",
    "logical_not",
    "logical_xor",
)


def _to_bool(value: BooleanValue | bool) -> bool:
    if isinstance(value, BooleanValue):
        return value.value
    if isinstance(value, bool):
        return value
    raise TypeError(f"Logical primitive requires BooleanValue or bool (got {type(value).__name__})")


def logical_and(*values: BooleanValue | bool) -> BooleanValue:
    """Logical conjunction across one or more boolean operands."""
    if not values:
        raise PrimitiveDomainError("logical_and requires at least one operand")
    return BooleanValue(all(_to_bool(v) for v in values))


def logical_or(*values: BooleanValue | bool) -> BooleanValue:
    """Logical disjunction across one or more boolean operands."""
    if not values:
        raise PrimitiveDomainError("logical_or requires at least one operand")
    return BooleanValue(any(_to_bool(v) for v in values))


def logical_not(value: BooleanValue | bool) -> BooleanValue:
    """Logical negation."""
    return BooleanValue(not _to_bool(value))


def logical_xor(left: BooleanValue | bool, right: BooleanValue | bool) -> BooleanValue:
    """Logical exclusive-or."""
    return BooleanValue(_to_bool(left) ^ _to_bool(right))


@dataclass(frozen=True, slots=True)
class And(PrimitiveNode):
    """Composable logical AND node."""

    operands: tuple[PrimitiveNode, ...]

    def __post_init__(self) -> None:
        if not self.operands:
            raise PrimitiveDomainError("And requires at least one operand")
        for op in self.operands:
            if not isinstance(op, PrimitiveNode):
                raise TypeError("And operands must be PrimitiveNode instances")

    def children(self) -> tuple[PrimitiveNode, ...]:
        return self.operands

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> BooleanValue:
        for op in self.operands:
            if not _to_bool(op.evaluate(env)):  # type: ignore[arg-type]
                return BooleanValue(False)
        return BooleanValue(True)

    def required_variables(self) -> frozenset[str]:
        result: set[str] = set()
        for op in self.operands:
            result.update(op.required_variables())
        return frozenset(result)

    def to_symbolic(self) -> str:
        return "(" + " AND ".join(op.to_symbolic() for op in self.operands) + ")"


@dataclass(frozen=True, slots=True)
class Or(PrimitiveNode):
    """Composable logical OR node."""

    operands: tuple[PrimitiveNode, ...]

    def __post_init__(self) -> None:
        if not self.operands:
            raise PrimitiveDomainError("Or requires at least one operand")
        for op in self.operands:
            if not isinstance(op, PrimitiveNode):
                raise TypeError("Or operands must be PrimitiveNode instances")

    def children(self) -> tuple[PrimitiveNode, ...]:
        return self.operands

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> BooleanValue:
        for op in self.operands:
            if _to_bool(op.evaluate(env)):  # type: ignore[arg-type]
                return BooleanValue(True)
        return BooleanValue(False)

    def required_variables(self) -> frozenset[str]:
        result: set[str] = set()
        for op in self.operands:
            result.update(op.required_variables())
        return frozenset(result)

    def to_symbolic(self) -> str:
        return "(" + " OR ".join(op.to_symbolic() for op in self.operands) + ")"


@dataclass(frozen=True, slots=True)
class Not(PrimitiveNode):
    """Composable logical NOT node."""

    operand: PrimitiveNode

    def __post_init__(self) -> None:
        if not isinstance(self.operand, PrimitiveNode):
            raise TypeError("Not operand must be a PrimitiveNode")

    def children(self) -> tuple[PrimitiveNode, ...]:
        return (self.operand,)

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> BooleanValue:
        return logical_not(self.operand.evaluate(env))  # type: ignore[arg-type]

    def required_variables(self) -> frozenset[str]:
        return self.operand.required_variables()

    def to_symbolic(self) -> str:
        return f"(NOT {self.operand.to_symbolic()})"


@dataclass(frozen=True, slots=True)
class Xor(PrimitiveNode):
    """Composable logical XOR node."""

    left: PrimitiveNode
    right: PrimitiveNode

    def __post_init__(self) -> None:
        if not isinstance(self.left, PrimitiveNode) or not isinstance(self.right, PrimitiveNode):
            raise TypeError("Xor operands must be PrimitiveNode instances")

    def children(self) -> tuple[PrimitiveNode, ...]:
        return (self.left, self.right)

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> BooleanValue:
        return logical_xor(self.left.evaluate(env), self.right.evaluate(env))  # type: ignore[arg-type]

    def required_variables(self) -> frozenset[str]:
        return self.left.required_variables() | self.right.required_variables()

    def to_symbolic(self) -> str:
        return f"({self.left.to_symbolic()} XOR {self.right.to_symbolic()})"
