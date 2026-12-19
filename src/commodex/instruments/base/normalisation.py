"""Lossless import of external definitions into the immutable instrument models.

Mappings follow BaseInstrument.to_dict(), with plain ISO dates, exact numeric
strings and untagged term sections also accepted. No market data, tick grid,
calendar roll or benchmark substitution participates in this transformation.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, fields, is_dataclass, replace
from decimal import Decimal, Inexact, localcontext
from fractions import Fraction
from typing import Any

from ...core.calendar.lifecycle.types import content_hash
from ...core.calendar.provenance import freeze_audit_value
from ...core.calendar.timezones import get_timezone
from ...core.units.currencies import resolve_currency
from ...core.units.registry import parse_unit
from ..specifications.identifiers import _text
from ..specifications.quotation.price_scale import (
    GB_PENCE, US_CENTS, PriceScale, normalise_price as scale_price,
)
from .base import BaseInstrument, CompositeInstrument, _INSTRUMENT_CLASS_REGISTRY
from .direction import normalise_trade_direction
from .identifiers import normalise_instrument_id, validate_instrument_id
from .legs import _normalise_direction_str
from .references import BenchmarkReference
from .terms import PricingTerms, QuantityTerms, _TERM_CLASSES
from .types import (
    InstrumentDependency, InstrumentFingerprint, InstrumentLeg, InstrumentMetadata,
    InstrumentNormalisationResult, InstrumentNotional, InstrumentQuantity, InstrumentReference,
    InstrumentTerms, SettlementDefinition, UnderlyingReference, _coerce_decimal, _decode_value,
    _encode_value,
)

__all__ = (
    "NormalisationResult", "normalise_instrument", "normalise_terms", "normalise_legs",
    "normalise_quantity", "normalise_price", "normalise_references", "normalise_metadata",
    "get_normalisation_diagnostics",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class NormalisationResult(InstrumentNormalisationResult):
    """The original, frozen input is kept outside the normalised instrument."""

    source: BaseInstrument | Mapping[str, Any]


def _identifier(value):
    text = _text(value, "instrument_id")
    validate_instrument_id(text)
    return normalise_instrument_id(text)


def _commodity(value, aliases):
    if value is None:
        return None
    key = _text(value, "commodity_id")
    seen = set()
    while aliases and key in aliases:
        target = _text(aliases[key], "commodity alias target")
        if target == key:
            break
        if key in seen:
            raise ValueError("Circular commodity aliases")
        seen.add(key)
        key = target
    return key


def _currency(value):
    return resolve_currency(_text(value, "currency")).code


def _unit(value):
    unit = parse_unit(_text(value, "unit"))
    canonical = str(unit)
    if parse_unit(canonical) != unit:
        raise ValueError(f"Unit cannot be represented losslessly: {value!r}")
    return canonical


def _number(value, scale):
    amount = _coerce_decimal(value, "price")
    if amount is None:
        raise ValueError("A price is required")
    if scale is None:
        return amount
    if not isinstance(scale, PriceScale):
        raise TypeError("Expected a Core PriceScale")
    with localcontext() as ctx:
        ctx.prec = max(ctx.prec, len(amount.as_tuple().digits) + len(scale.minor_unit_factor.as_tuple().digits))
        ctx.traps[Inexact] = True
        result = scale_price(amount, scale)
    if Fraction(result) != Fraction(amount) * Fraction(scale.minor_unit_factor):
        raise ValueError("Price conversion disagrees with the declared scale")
    return result


def _validate_number_tag(value):
    """Prevent the wire decoder's int() coercion from truncating a ratio."""
    if value.get("__type__") == "fraction":
        for key in ("numerator", "denominator"):
            part = value[key]
            if type(part) is not int and not (isinstance(part, str) and part.lstrip("+-").isdigit()):
                raise TypeError("An encoded fraction requires two exact integers")
    if value.get("__type__") == "decimal" and isinstance(value["value"], (float, bool)):
        raise TypeError("Encoded decimal must be exact")


_MINOR = {"USc": US_CENTS, "USC": US_CENTS, "USD_cent": US_CENTS,
          "US cents": US_CENTS, "cents": US_CENTS, "GBp": GB_PENCE,
          "GBX": GB_PENCE, "GBP_penny": GB_PENCE, "pence": GB_PENCE}
_PRICE_FIELDS = ("fixed_price", "differential", "floor_price", "cap_price")


def _pricing(data, scale=None):
    """Read the quotation numerator before any currency uppercasing."""
    result = dict(data)
    currency = _text(data["currency"], "currency") if data.get("currency") is not None else None
    unit = _text(data["quotation_unit"], "quotation_unit") if data.get("quotation_unit") else None
    numerator, _, denominator = (unit or "").partition("/")
    numerator = numerator.strip()
    if unit and numerator not in _MINOR:
        unit = _unit(unit)
        numerator, _, denominator = unit.partition("/")
        numerator = numerator.strip()
    quoted = _MINOR.get(numerator)
    minor = _MINOR.get(currency)
    scales = [s for s in (quoted, minor, scale) if s is not None]
    if scales:
        scale = scales[0]
        if any(s != scale for s in scales):
            raise ValueError("Conflicting quotation scales")
        if not isinstance(scale, PriceScale):
            raise TypeError("Expected a Core PriceScale")
        if not scale.major_currency:
            raise ValueError("Use dimensionless scales on explicit scalar prices")
        major = _currency(scale.major_currency)
        if currency and not minor and _currency(currency) != major:
            raise ValueError("Quotation and pricing currencies disagree")
        if quoted:
            unit = major + ("/" + denominator if denominator else "")
        result["currency"] = major
        for field in _PRICE_FIELDS:
            if data.get(field) is not None:
                if isinstance(data[field], Mapping):
                    _validate_number_tag(data[field])
                result[field] = _number(_decode_value(data[field]), scale)
    elif currency:
        result["currency"] = _currency(currency)
    if unit:
        canonical = _unit(unit)
        head = canonical.partition("/")[0].strip()
        if head in _MINOR:
            raise ValueError("Specify an explicit minor-currency quotation numerator")
        if head.isalpha() and head.isupper() and len(head) == 3:
            try:
                code = _currency(head)
            except ValueError:
                pass  # A physical unit can also be a three-letter code.
            else:
                if result.get("currency") and result["currency"] != code:
                    raise ValueError("Conflicting price currencies")
                if scales and not quoted and scale.is_minor_unit:
                    raise ValueError("A major currency unit conflicts with a minor quotation")
        result["quotation_unit"] = canonical
    return result


def normalise_price(price, scale: PriceScale | None = None):
    """Scale an exact scalar or a PricingTerms definition. No tick rounding."""
    if isinstance(price, PricingTerms):
        return replace(price, **_pricing({f.name: getattr(price, f.name) for f in fields(price)}, scale))
    if isinstance(price, Mapping):
        _check_fields(price, PricingTerms)
        return PricingTerms.from_dict(_prepare(_pricing(price, scale)))
    return _number(price, scale)


def normalise_quantity(quantity, unit=None, *, commodity_aliases=None):
    """Canonicalise unit aliases without rescaling the quantity, lot or multiplier."""
    if isinstance(quantity, Mapping):
        model = QuantityTerms if any(k in quantity for k in (
            "quantity_type", "quantity_definition", "tolerance_lower", "tolerance_upper",
        )) else InstrumentQuantity
        _check_fields(quantity, model)
        quantity = model.from_dict(_prepare(quantity))
    if isinstance(quantity, QuantityTerms):
        if unit is not None:
            raise ValueError("QuantityTerms already defines its unit")
        nested = quantity.quantity_definition
        if quantity.quantity is None and nested is None and quantity.quantity_type in (None, "fixed"):
            raise ValueError("A fixed quantity is missing")
        return replace(quantity, unit=_unit(quantity.unit) if quantity.unit else None,
                       quantity_definition=normalise_quantity(nested, commodity_aliases=commodity_aliases)
                       if nested else None)
    if not isinstance(quantity, InstrumentQuantity):
        quantity = InstrumentQuantity(quantity=quantity, unit=unit)
    if quantity.quantity is None:
        raise ValueError("A quantity is required. Missing values cannot imply zero")
    if unit is not None and parse_unit(unit) != parse_unit(quantity.unit):
        raise ValueError("A unit override would change the declared quantity")
    canonical = _unit(quantity.unit)
    commodity = _commodity(quantity.commodity_id, commodity_aliases)
    physical = quantity.physical_quantity
    if physical is not None:
        if physical.magnitude != quantity.quantity or physical.units != parse_unit(canonical):
            raise ValueError("Physical and declared quantities disagree")
        physical_id = _commodity(physical.commodity_id, commodity_aliases)
        if physical_id and commodity and physical_id != commodity:
            raise ValueError("Physical and declared commodities disagree")
        commodity = commodity or physical_id
        if physical.commodity_id != commodity:
            physical = replace(physical, commodity_id=commodity)
    return replace(quantity, unit=canonical, commodity_id=commodity, physical_quantity=physical)

def _check_fields(data, model, extra=()):
    unknown = set(data).difference((f.name for f in fields(model)), extra, {"__term_type__"})
    if unknown:
        raise ValueError(f"Unrecognised {model.__name__} fields: {sorted(unknown)}")


_SECTIONS = {
    **_TERM_CLASSES,
    "terms": InstrumentTerms,
    "quantity_definition": InstrumentQuantity,
    "settlement_definition": SettlementDefinition,
    "notional_definition": InstrumentNotional,
    "notional": InstrumentNotional,
    "benchmark_reference": BenchmarkReference,
    "instrument_reference": InstrumentReference,
    "underlying_reference": UnderlyingReference,
    "underlying_references": UnderlyingReference,
    "dependencies": InstrumentDependency,
    "legs": InstrumentLeg,
    "child_legs": InstrumentLeg,
}


def _prepare(value, name=""):
    """Adapt external spelling before the existing model codecs validate and decode it."""
    if isinstance(value, (tuple, list)):
        return [_prepare(item, name) for item in value]
    if not isinstance(value, Mapping):
        if isinstance(value, str) and name in {
            "instrument_type", "underlying_type", "quantity_type", "price_type",
            "reference_policy", "policy", "capabilities", "settlement_method", "dependency_type",
        }:
            return value.strip().lower()
        if isinstance(value, str) and (name == "currency" or name.endswith("_currency")):
            return _currency(value)
        return value
    if "__type__" in value:
        _validate_number_tag(value)
        return value
    if name in {"parameters", "attributes", "external_identifiers", "external_references",
                "custom_attributes", "provenance", "metadata"}:
        return value
    if name in _SECTIONS and name != "quantity":
        _check_fields(value, _SECTIONS[name])
    if name == "terms" and isinstance(value.get("quantity"), Mapping):
        _check_fields(value["quantity"], QuantityTerms)
    if name == "pricing":
        value = _pricing(value)
    if name == "specification_reference":
        if set(value) - {"specification_id", "version"}:
            raise ValueError("Unsupported specification reference fields")
        _text(value["specification_id"], "specification_id")
    if name == "dependencies":
        if "required" in value and type(value["required"]) is not bool:
            raise TypeError("Dependency required must be a boolean")
    if name in ("legs", "child_legs"):
        if "direction" in value:
            _text(value["direction"], "direction")
        if isinstance(value.get("quantity"), Mapping):
            _check_fields(value["quantity"], InstrumentQuantity)
    return {key: _prepare(item, key) for key, item in value.items()}


def _timezone(parameters):
    if "timezone" not in parameters:
        return parameters
    zone = get_timezone(_text(parameters["timezone"], "timezone"))
    return {**parameters, "timezone": zone.key}


def normalise_metadata(metadata):
    if isinstance(metadata, Mapping):
        _check_fields(metadata, InstrumentMetadata)
        metadata = InstrumentMetadata.from_dict(metadata)
    if not isinstance(metadata, InstrumentMetadata):
        raise TypeError("Expected InstrumentMetadata or its mapping")
    return replace(metadata, source_type=metadata.source_type.lower() if metadata.source_type else None,
                   attributes=_timezone(metadata.attributes))


def _direction(value):
    try:
        return _normalise_direction_str(value)
    except ValueError:
        return normalise_trade_direction(value).value


def _walk(obj, aliases):
    """Visit declared fields only. Keep opaque parameters and ordered legs intact."""
    if isinstance(obj, InstrumentMetadata):
        return normalise_metadata(obj)
    if isinstance(obj, (InstrumentQuantity, QuantityTerms)):
        return normalise_quantity(obj, commodity_aliases=aliases)
    if isinstance(obj, PricingTerms):
        obj = normalise_price(obj)
    if isinstance(obj, tuple):
        return tuple(_walk(v, aliases) for v in obj)
    if not is_dataclass(obj):
        return obj
    if not isinstance(obj, BaseInstrument) and type(obj).__module__ not in {
        InstrumentTerms.__module__, PricingTerms.__module__, __package__ + ".references",
    }:
        return obj
    if isinstance(obj, InstrumentLeg) and obj.ratio <= 0:
        raise ValueError("Leg ratio must be positive. Express its sign through direction")

    changes = {}
    for field in fields(obj):
        value = getattr(obj, field.name)
        if value is None or not field.init:
            continue
        key = field.name
        if key == "instrument_id":
            updated = _identifier(value)
        elif key == "commodity_id":
            updated = _commodity(value, aliases)
        elif key == "target_id" and isinstance(obj, InstrumentDependency):
            if obj.dependency_type in ("instrument", "component_instrument"):
                updated = _identifier(value)
            elif obj.dependency_type == "commodity":
                updated = _commodity(value, aliases)
            else:
                continue
        elif key == "direction" and isinstance(obj, InstrumentLeg):
            updated = _direction(value)
        elif key == "parameters":
            updated = _timezone(value)
        elif key == "unit":
            updated = _unit(value)
        elif key == "currency" or key.endswith("_currency"):
            updated = _currency(value)
        else:
            updated = _walk(value, aliases)
        if updated != value:
            changes[key] = updated
    return replace(obj, **changes) if changes else obj


def normalise_references(references, *, commodity_aliases=None):
    """Canonicalise identity spelling only. Preserve reference order, versions and roles."""
    result = []
    for reference in references:
        if isinstance(reference, Mapping):
            if "dependency_id" in reference:
                model = InstrumentDependency
            elif "reference_id" in reference:
                model = UnderlyingReference
            elif "instrument_id" in reference:
                model = InstrumentReference
            elif "benchmark_id" in reference:
                model = BenchmarkReference
            else:
                raise ValueError("Ambiguous reference. Supply a typed reference")
            _check_fields(reference, model)
            section = "dependencies" if model is InstrumentDependency else ""
            reference = model.from_dict(_prepare(reference, section))
        if not is_dataclass(reference):
            raise TypeError("Expected a typed reference")
        result.append(_walk(reference, commodity_aliases))
    return tuple(result)


def normalise_legs(legs, *, commodity_aliases=None):
    result = []
    for leg in legs:
        if isinstance(leg, Mapping):
            leg = InstrumentLeg.from_dict(_prepare(leg, "legs"))
        if not isinstance(leg, InstrumentLeg):
            raise TypeError("Expected an InstrumentLeg or its mapping")
        result.append(_walk(leg, commodity_aliases))
    return tuple(result)


def normalise_terms(terms, *, commodity_aliases=None):
    if isinstance(terms, Mapping):
        terms = InstrumentTerms.from_dict(_prepare(terms, "terms"))
    if not isinstance(terms, InstrumentTerms):
        raise TypeError("Expected InstrumentTerms or its mapping")
    return _walk(terms, commodity_aliases)


def _read_instrument(data):
    name = data.get("instrument_class", BaseInstrument.instrument_class_name)
    cls = BaseInstrument if name == BaseInstrument.instrument_class_name else _INSTRUMENT_CLASS_REGISTRY.get(name)
    if cls is None:
        raise ValueError(f"Unregistered instrument class {name!r}")
    _check_fields(data, cls, {"instrument_class", "schema_version", "fingerprint"})
    for key in ("instrument_id", "instrument_type", "version"):
        _text(data[key], key)
    if not isinstance(data["terms"], Mapping):
        raise TypeError("Expected a terms mapping")
    if data.get("metadata") is not None:
        _check_fields(data["metadata"], InstrumentMetadata)
    raw = _prepare(data)
    if cls is BaseInstrument:
        return cls(**cls._common_kwargs_from_dict(raw))
    if cls is CompositeInstrument:
        kwargs = cls._common_kwargs_from_dict(raw)
        return cls(**kwargs, components=tuple(_read_instrument(c) for c in data["components"]),
                   component_weights=tuple(_decode_value(w) for w in data.get("component_weights", ())),
                   composition_rule=data.get("composition_rule", "bundle"))
    return cls.from_dict(raw)


def _differences(source, target, path=""):
    if isinstance(source, Mapping) and isinstance(target, Mapping) and "__type__" not in target:
        for key in sorted(source.keys() & target.keys()):
            yield from _differences(source[key], target[key], f"{path}.{key}" if path else key)
    elif isinstance(source, (tuple, list)) and isinstance(target, (tuple, list)) and len(source) == len(target):
        for i, (left, right) in enumerate(zip(source, target)):
            yield from _differences(left, right, f"{path}[{i}]")
    elif source != target:
        yield path


def normalise_instrument(instrument, *, commodity_aliases=None) -> NormalisationResult:
    """Return the canonical definition, independent fingerprints and field-level diagnostics."""
    if isinstance(instrument, Mapping):
        source = freeze_audit_value(instrument)
        original = _encode_value(source)
        definition = _read_instrument(source)
        digest = content_hash({k: v for k, v in original.items() if k != "fingerprint"})
        if "fingerprint" in instrument and instrument["fingerprint"] != digest:
            raise ValueError("Source fingerprint does not match its contents")
    elif isinstance(instrument, BaseInstrument):
        source = definition = instrument
        original = instrument.to_dict(include_fingerprint=False)
        digest = instrument.fingerprint()
    else:
        raise TypeError("Expected a BaseInstrument or its mapping")
    canonical = _walk(definition, commodity_aliases)
    steps = tuple(_differences(original, canonical.to_dict(include_fingerprint=False)))
    canonical_digest = canonical.fingerprint()
    if isinstance(instrument, Mapping) and digest != canonical_digest:
        steps = ("decode_definition", *steps)
    return NormalisationResult(
        source=source, instrument=canonical, applied_steps=steps,
        original_fingerprint=InstrumentFingerprint(digest=digest, instrument_id=definition.instrument_id,
                                                   version=definition.version),
        normalised_fingerprint=InstrumentFingerprint(digest=canonical_digest,
                                                     instrument_id=canonical.instrument_id,
                                                     version=canonical.version),
    )


def get_normalisation_diagnostics(result: InstrumentNormalisationResult) -> tuple[str, ...]:
    """Return the applied steps and changed source paths, without ambient global state."""
    return result.applied_steps
