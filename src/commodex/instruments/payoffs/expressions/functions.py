"""Allowlisted RegisteredFunction expression node and thread-safe FunctionRegistry (Section 6.2 & 6.6)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from threading import RLock
from typing import Any, ClassVar

from ....core.conventions.enums import RoundingMode
from ...specifications.identifiers import _text
from ..primitives.absolute import abs_value
from ..primitives.clipping import cap, clamp, floor
from ..primitives.exponentials import exp
from ..primitives.extrema import maximum, minimum
from ..primitives.logarithms import ln
from ..primitives.negative_part import negative_part
from ..primitives.positive_part import positive_part
from ..primitives.powers import sqrt
from ..primitives.rounding import round_value
from ..primitives.types import BooleanValue, DimensionalValue
from .base import ExpressionNode, ExpressionSecurityError, ExpressionValidationError, coerce_expression
from .types import ExpressionValueType

__all__ = (
    "RegisteredFunctionSpec",
    "FunctionRegistry",
    "DEFAULT_FUNCTION_REGISTRY",
    "RegisteredFunction",
)


@dataclass(frozen=True, slots=True)
class RegisteredFunctionSpec:
    """Metadata and callable contract for an allowlisted expression function."""

    name: str
    fn: Callable[..., DimensionalValue | BooleanValue]
    min_args: int = 1
    max_args: int | None = 1
    description: str = ""
    return_type: ExpressionValueType = ExpressionValueType.NUMERIC
    preserves_first_arg_unit: bool = False
    requires_dimensionless: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _text(self.name, "name"))
        if not callable(self.fn):
            raise TypeError("RegisteredFunctionSpec.fn must be callable")
        if self.min_args < 0:
            raise ValueError("min_args must be >= 0")
        if self.max_args is not None and self.max_args < self.min_args:
            raise ValueError("max_args must be >= min_args")

    def validate_arity(self, arg_count: int) -> None:
        if arg_count < self.min_args:
            raise ExpressionValidationError(
                f"Function {self.name!r} requires at least {self.min_args} argument(s) (got {arg_count})"
            )
        if self.max_args is not None and arg_count > self.max_args:
            raise ExpressionValidationError(
                f"Function {self.name!r} accepts at most {self.max_args} argument(s) (got {arg_count})"
            )


class FunctionRegistry:
    """Thread-safe allowlist registry for functions callable from :class:`RegisteredFunction` nodes."""

    def __init__(self, *, include_defaults: bool = True) -> None:
        self._lock = RLock()
        self._specs: dict[str, RegisteredFunctionSpec] = {}
        if include_defaults:
            self._register_builtins()

    def _register_builtins(self) -> None:
        builtins = (
            RegisteredFunctionSpec("ln", ln, 1, 1, "Natural logarithm", requires_dimensionless=True),
            RegisteredFunctionSpec("exp", exp, 1, 1, "Exponential e^x", requires_dimensionless=True),
            RegisteredFunctionSpec("sqrt", sqrt, 1, 1, "Square root"),
            RegisteredFunctionSpec("abs", abs_value, 1, 1, "Absolute value", preserves_first_arg_unit=True),
            RegisteredFunctionSpec("positive_part", positive_part, 1, 1, "max(x, 0)", preserves_first_arg_unit=True),
            RegisteredFunctionSpec("negative_part", negative_part, 1, 1, "max(-x, 0)", preserves_first_arg_unit=True),
            RegisteredFunctionSpec("min", minimum, 1, None, "Minimum of arguments", preserves_first_arg_unit=True),
            RegisteredFunctionSpec("max", maximum, 1, None, "Maximum of arguments", preserves_first_arg_unit=True),
            RegisteredFunctionSpec("cap", cap, 2, 2, "Upper cap min(x, c)", preserves_first_arg_unit=True),
            RegisteredFunctionSpec("floor", floor, 2, 2, "Lower floor max(x, f)", preserves_first_arg_unit=True),
            RegisteredFunctionSpec("clamp", clamp, 3, 3, "Clamp max(f, min(x, c))", preserves_first_arg_unit=True),
            RegisteredFunctionSpec(
                "round_half_even",
                lambda x, d: round_value(x, decimals=int(d.value), rounding_mode=RoundingMode.HALF_EVEN),
                2,
                2,
                "Banker's rounding preserving unit",
                preserves_first_arg_unit=True,
            ),
            RegisteredFunctionSpec(
                "round_half_up",
                lambda x, d: round_value(x, decimals=int(d.value), rounding_mode=RoundingMode.HALF_UP),
                2,
                2,
                "Half-up rounding preserving unit",
                preserves_first_arg_unit=True,
            ),
        )
        for spec in builtins:
            self._specs[spec.name] = spec

    def register(self, spec: RegisteredFunctionSpec, *, overwrite: bool = False) -> None:
        if not isinstance(spec, RegisteredFunctionSpec):
            raise TypeError("spec must be a RegisteredFunctionSpec")
        with self._lock:
            if not overwrite and spec.name in self._specs:
                raise ValueError(f"Function {spec.name!r} is already registered")
            self._specs[spec.name] = spec

    def get(self, name: str) -> RegisteredFunctionSpec:
        key = _text(name, "name")
        with self._lock:
            if key not in self._specs:
                raise ExpressionSecurityError(f"Unregistered / disallowed function {key!r}")
            return self._specs[key]

    def has(self, name: str) -> bool:
        with self._lock:
            return name in self._specs

    def list_names(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._specs))


DEFAULT_FUNCTION_REGISTRY = FunctionRegistry(include_defaults=True)


@dataclass(frozen=True, slots=True, init=False)
class RegisteredFunction(ExpressionNode):
    """Invocation of an explicitly allowlisted function registered in a :class:`FunctionRegistry`."""

    node_type: ClassVar[str] = "registered_function"
    name: str
    arguments: tuple[ExpressionNode, ...]

    def __init__(self, name: str, *arguments: Any) -> None:
        clean_name = _text(name, "name")
        if clean_name.startswith("_"):
            raise ExpressionSecurityError(f"Function names starting with '_' are forbidden: {clean_name!r}")
        if len(arguments) == 1 and isinstance(arguments[0], (tuple, list)):
            args = tuple(coerce_expression(a) for a in arguments[0])
        else:
            args = tuple(coerce_expression(a) for a in arguments)
        object.__setattr__(self, "name", clean_name)
        object.__setattr__(self, "arguments", args)

    def children(self) -> tuple[ExpressionNode, ...]:
        return self.arguments

    def to_symbolic(self) -> str:
        inner = ", ".join(a.to_symbolic() for a in self.arguments)
        return f"{self.name}({inner})"

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.node_type,
            "name": self.name,
            "arguments": [a.to_dict() for a in self.arguments],
        }
