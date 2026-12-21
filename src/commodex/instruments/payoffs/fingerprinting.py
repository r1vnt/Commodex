"""SHA-256 identities under versioned, ordered, type-aware canonicalisation rules."""
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from fractions import Fraction
import hashlib
import json

from .expressions.base import ExpressionNode
from .types import PhysicalQuantity

_VERSION = "commodex.payoffs.v1"


def _canonical(value):
    if isinstance(value, ExpressionNode):
        return ["expression", _canonical(value.to_dict())]
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("Non-finite contractual decimal")
        return ["decimal", *value.as_integer_ratio()]
    if isinstance(value, Fraction):
        return ["fraction", value.numerator, value.denominator]
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError("Expected timezone-aware timestamp")
        return ["timestamp", value.astimezone(timezone.utc).isoformat()]
    if isinstance(value, date):
        return ["date", value.isoformat()]
    if isinstance(value, PhysicalQuantity):
        return ["quantity", _canonical(value.quantity.magnitude), str(value.quantity.units),
                value.commodity_id, value.location]
    if isinstance(value, Mapping):
        pairs = [(_canonical(k), _canonical(v)) for k, v in value.items()]
        return ["map", sorted(pairs, key=lambda p: json.dumps(p[0], sort_keys=True))]
    if isinstance(value, (set, frozenset)):
        return ["set", sorted(map(_canonical, value), key=json.dumps)]
    if isinstance(value, (list, tuple)):
        return ["sequence", *map(_canonical, value)]
    if is_dataclass(value):
        return [type(value).__module__, type(value).__qualname__,
                {f.name: _canonical(getattr(value, f.name)) for f in fields(value)
                 if f.init and f.name not in {"observation_resolver", "trace", "from_cache"}}]
    if value is None or isinstance(value, (str, int, bool, float)):
        return value
    raise TypeError(f"No canonical identity for {type(value).__name__}")


def _digest(kind, value):
    raw = json.dumps([_VERSION, kind, _canonical(value)], sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def fingerprint_definition(payoff):
    return _digest("definition", payoff)


def fingerprint_expression(expression):
    from .expressions.fingerprinting import fingerprint_expression as digest_tree
    root = getattr(expression, "root", None) or expression
    return digest_tree(root) if isinstance(root, ExpressionNode) else _digest("expression", root)


def fingerprint_dependencies(dependencies):
    """Consume resolved references or a mapping of identities to pinned versions."""
    return _digest("dependencies", dependencies)


def fingerprint_context(context):
    return _digest("context", context)


def fingerprint_state(state):
    return _digest("state", state)


def fingerprint_result(result):
    result = getattr(result, "result", result)
    if hasattr(result, "context_fingerprint"):
        from dataclasses import replace
        result = replace(result, context_fingerprint=None)
    return _digest("result", result)


fingerprint_evaluation_context = fingerprint_context
fingerprint_payoff = fingerprint_definition
