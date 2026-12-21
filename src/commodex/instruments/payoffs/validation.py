"""Validation of configured definitions and executable family objects."""
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from .exceptions import PayoffValidationError
from .expressions.validation import validate_expression
from .primitives.dimensional import validate_unit_string, are_units_compatible
from .primitives.types import _exact_decimal
from .requirements import get_requirements
from .types import PayoffDefinition


@dataclass(frozen=True, slots=True)
class PayoffValidationReport:
    errors: tuple[str, ...] = ()

    @property
    def is_valid(self):
        return not self.errors


def _check(value):
    if isinstance(value, Mapping):
        for key, item in value.items():
            if key == "unit":
                validate_unit_string(item)
            if key in {"amount", "strike", "price", "quantity", "denominator", "fx_rate", "weight"}:
                number = item.get("amount") if isinstance(item, Mapping) else item
                if number is not None:
                    n = _exact_decimal(number, key)
                    if key == "quantity" and n < 0:
                        raise ValueError("Negative unsigned quantity")
                    if (key == "denominator" and n == 0) or (key == "fx_rate" and n <= 0):
                        raise ValueError(f"Invalid {key}")
            _check(item)
    elif isinstance(value, (list, tuple, frozenset)):
        for v in value:
            _check(v)
    elif callable(value) or isinstance(value, float) or isinstance(value, Decimal) and not value.is_finite():
        raise ValueError("Expected finite, declarative contractual parameters")


def validate_payoff(payoff, *, raise_on_error=False, registry=None):
    try:
        if isinstance(payoff, PayoffDefinition):
            if payoff.unit:
                validate_unit_string(payoff.unit)
            params = payoff.parameters
            _check(params)
            if payoff.expression and payoff.expression.root is not None:
                validate_expression(payoff.expression.root, raise_on_error=True,
                                    function_registry=getattr(registry, "function_registry", None))
            if payoff.payoff_type in ("vanilla", "asian"):
                if payoff.right is None and params.get("right") not in ("call", "put"):
                    raise ValueError("Expected call or put")
                if "strike" not in params and "strike_reference" not in params:
                    raise ValueError("Missing strike or reference")
            strike, qty = params.get("strike"), params.get("quantity")
            if payoff.currency and isinstance(strike, Mapping) and isinstance(qty, Mapping):
                if not are_units_compatible(strike["unit"], f"{payoff.currency}/{qty['unit']}"):
                    raise ValueError("Incompatible strike and quantity dimensions")
            for collection, key in ((payoff.legs, "leg_id"), (payoff.components, "component_id")):
                if len({getattr(c, key) for c in collection}) != len(collection):
                    raise ValueError(f"Duplicate {key}")
                if any(c.payoff_reference.payoff_id == payoff.payoff_id for c in collection):
                    raise ValueError("Self-referential component")
        else:
            payoff.validate()
        get_requirements(payoff)
    except Exception as exc:
        if raise_on_error:
            raise PayoffValidationError("Invalid payoff", payoff_id=getattr(payoff, "payoff_id", None)) from exc
        return PayoffValidationReport((str(exc),))
    return PayoffValidationReport()


validate_payoff_definition = validate_payoff
