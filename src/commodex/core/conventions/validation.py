"""Technical checks for definitions, resolution inputs and catalogues.

Success makes no assertion about market authenticity. Sources are citations,
never evidence of independent verification. Unknown family-specific parameters
are left to extensions. Reference catalogues are supplied explicitly.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction
from itertools import combinations

from .exceptions import ConventionValidationError
from .protocols import ConventionProvider
from .types import ConventionContext, ConventionSpec, EffectivePeriod


def _text(value: object, key: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConventionValidationError("structural", f"{key} requires non-empty text")
    return value.strip()


def _structure(p: Mapping[str, object]) -> None:
    for key in p:
        _text(key, "parameter name")
    for key in (
        "calendar_id", "benchmark_id", "unit", "price_unit", "quantity_unit",
        "settlement_quantity_unit", "settlement_type", "delivery_type",
        "delivery_terms", "instrument_type", "selection_key",
    ):
        if key in p:
            _text(p[key], key)
    if "precedence" in p and type(p["precedence"]) is not int:
        raise ConventionValidationError("structural", "precedence requires an integer")
    if "requires_delivery" in p and type(p["requires_delivery"]) is not bool:
        raise ConventionValidationError("structural", "requires_delivery requires a boolean")
    if "instrument_types" in p:
        instruments = p["instrument_types"]
        if not isinstance(instruments, (tuple, frozenset)) or not instruments:
            raise ConventionValidationError("structural", "Expected nonempty instrument_types")
        for item in instruments:
            _text(item, "instrument_types")


def _math(p: Mapping[str, object]) -> None:
    for key in ("denominator", "duration", "duration_days", "settlement_lag_days"):
        if key not in p:
            continue
        value = p[key]
        if isinstance(value, timedelta) and key == "duration":
            value = value.total_seconds()
        if isinstance(value, bool) or not isinstance(value, (int, float, Decimal, Fraction)):
            raise ConventionValidationError("structural", f"{key} must be numeric")
        if value < 0 or (key == "denominator" and value == 0):
            raise ConventionValidationError("mathematical", f"Invalid {key} {value}")


def _units(p: Mapping[str, object]) -> None:
    keys = ("unit", "price_unit", "quantity_unit", "settlement_quantity_unit")
    if not any(key in p for key in keys):
        return
    from pint.errors import PintError

    from ..units.registry import is_commodity_price, is_currency, parse_unit

    units = {}
    for key in keys:
        if key in p:
            try:
                units[key] = parse_unit(_text(p[key], key))
            except (PintError, ValueError, TypeError, SyntaxError, ArithmeticError) as exc:
                raise ConventionValidationError(
                    "referential", f"Unknown or invalid {key} {p[key]!r}"
                ) from exc
    if "price_unit" in units:
        price = 1 * units["price_unit"]
        quantity = units.get("settlement_quantity_unit", units.get("quantity_unit"))
        if not is_commodity_price(price):
            raise ConventionValidationError("dimensional", "Expected a commodity price_unit")
        if quantity is not None and not is_currency(price * quantity):
            raise ConventionValidationError(
                "dimensional", "Price times settlement quantity must yield currency"
            )


def _terms(p: Mapping[str, object]) -> None:
    settlement = str(p.get("settlement_type", "")).strip().casefold()
    delivery = str(p.get("delivery_type", "")).strip().casefold()
    required = p.get("requires_delivery")
    physical = delivery == "physical" or required is True
    absent = delivery in {"none", "cash"} or required is False
    if ((physical and absent) or (settlement == "cash" and physical)
            or (settlement == "physical" and absent)):
        raise ConventionValidationError("contractual", "Contradictory settlement and delivery")


def validate_applicability(spec: ConventionSpec, context: ConventionContext) -> None:
    """Check a previously validated definition against a specific context."""
    try:
        spec.validate_context(context)
    except ValueError as exc:
        try:
            spec.validate_effectivity(context)
        except ValueError as temporal:
            raise ConventionValidationError("temporal", str(temporal)) from temporal
        raise ConventionValidationError("contextual", str(exc)) from exc
    p = spec.parameters
    if context.delivery_terms and "delivery_terms" in p:
        if context.delivery_terms != _text(p["delivery_terms"], "delivery_terms"):
            raise ConventionValidationError("contractual", "Conflicting delivery_terms")
    if "instrument_type" in p and context.instrument_type != p["instrument_type"]:
        raise ConventionValidationError("contextual", "Incompatible or missing instrument_type")
    allowed = p.get("instrument_types")
    if isinstance(allowed, (tuple, frozenset)) and context.instrument_type not in allowed:
        raise ConventionValidationError("contextual", "Instrument outside instrument_types")


def _overlap(a: EffectivePeriod, b: EffectivePeriod) -> bool:
    return not (
        (a.end is not None and b.start is not None and a.end <= b.start)
        or (b.end is not None and a.start is not None and b.end <= a.start)
    )


@dataclass(frozen=True, slots=True)
class ConventionValidator:
    """Use as a registry validator or audit a complete catalogue separately.

    Pass calendar_ids and benchmark_ids to check membership. None leaves that
    catalogue unchecked. An empty collection rejects every such reference.
    required_parameters lets a family or provider mandate additional fields.
    """

    calendar_ids: frozenset[str] | None = None
    benchmark_ids: frozenset[str] | None = None
    required_parameters: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        for name in ("calendar_ids", "benchmark_ids", "required_parameters"):
            values = getattr(self, name)
            if values is None and name != "required_parameters":
                continue
            if isinstance(values, str):
                raise TypeError(f"{name} requires a collection of names")
            object.__setattr__(self, name, frozenset(_text(v, name) for v in values))

    def validate(self, spec: ConventionSpec, *, context: ConventionContext | None = None) -> None:
        """Validate an immutable definition, optionally for a specific use."""
        if not isinstance(spec, ConventionSpec):
            raise ConventionValidationError("structural", "Expected ConventionSpec")
        if context is not None and not isinstance(context, ConventionContext):
            raise ConventionValidationError("structural", "Expected ConventionContext")
        p = spec.parameters
        for key in sorted(self.required_parameters):
            if p.get(key) is None:
                raise ConventionValidationError("structural", f"Missing parameter {key}")
        _structure(p)
        _math(p)
        _units(p)
        for key, catalogue in (("calendar_id", self.calendar_ids),
                               ("benchmark_id", self.benchmark_ids)):
            if catalogue is not None and key in p and _text(p[key], key) not in catalogue:
                raise ConventionValidationError("referential", f"Unknown {key} {p[key]!r}")
        _terms(p)
        if context is not None:
            if (self.calendar_ids is not None and context.calendar_id is not None
                    and context.calendar_id not in self.calendar_ids):
                raise ConventionValidationError("referential", f"Unknown calendar {context.calendar_id}")
            validate_applicability(spec, context)

    def validate_catalogue(self, specs: Iterable[ConventionSpec]) -> None:
        """Audit overlapping versions and explicit selection groups.

        Different IDs compete only within the same family and selection_key.
        Precedence defaults to zero. Adjacent half-open periods are allowed.
        """
        entries = tuple(specs)
        seen = set()
        for spec in entries:
            self.validate(spec)
            if spec.reference in seen:
                raise ConventionValidationError("conflict", f"Duplicate {spec.reference}")
            seen.add(spec.reference)
        for a, b in combinations(entries, 2):
            same_id = a.convention_id == b.convention_id
            if same_id and a.family != b.family:
                raise ConventionValidationError("conflict", "Identifier spans multiple families")
            if not _overlap(a.effective_period, b.effective_period):
                continue
            pair = f"{a.reference} and {b.reference}"
            if same_id:
                raise ConventionValidationError("temporal", f"Overlapping versions {pair}")
            if (a.family == b.family and "selection_key" in a.parameters
                    and a.parameters["selection_key"] == b.parameters.get("selection_key")
                    and a.parameters.get("precedence", 0) == b.parameters.get("precedence", 0)):
                raise ConventionValidationError("conflict", f"Equal precedence for {pair}")

    def validate_provider(self, provider: ConventionProvider) -> None:
        """Inspect a provider's catalogue without registering or authenticating it."""
        if not isinstance(provider, ConventionProvider) or not (
            callable(provider.get_convention) and callable(provider.list_conventions)
        ):
            raise ConventionValidationError("provider", "Expected ConventionProvider")
        name = provider.provider_id
        if not isinstance(name, str) or not name.strip():
            raise ConventionValidationError("provider", "Missing provider_id")
        specs = provider.list_conventions()
        if not isinstance(specs, tuple) or not specs:
            raise ConventionValidationError("provider", "Expected a nonempty catalogue tuple")
        try:
            self.validate_catalogue(specs)
        except ConventionValidationError as exc:
            raise ConventionValidationError("provider", f"{name}: {exc}") from exc


_DEFAULT = ConventionValidator()


def validate_convention(
    spec: ConventionSpec, *, context: ConventionContext | None = None
) -> None:
    """Run technical checks without requiring external reference catalogues."""
    _DEFAULT.validate(spec, context=context)
