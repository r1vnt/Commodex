"""Portable quantity serialisation and Draft 2020-12 JSON Schema exports."""
from __future__ import annotations

from dataclasses import MISSING, fields, is_dataclass
from decimal import Decimal
from enum import Enum
from typing import Any, Literal, get_args, get_origin, get_type_hints

from commodex.core.units.registry import quantity_from_dict, quantity_to_dict

JSON_SCHEMA_DRAFT = "https://json-schema.org/draft/2020-12/schema"


def quantity_json_schema(*, include_metadata: bool = True) -> dict[str, Any]:
    """Return Draft 2020-12 JSON Schema for ``quantity_to_dict`` payloads."""
    props: dict[str, Any] = {
        "m": {"type": ["string", "number", "array"]},
        "u": {"type": "string", "minLength": 1},
    }
    required = ["m", "u"]
    if include_metadata:
        props.update({
            "schema_version": {"type": "integer", "minimum": 1},
            "registry_version": {"type": "string", "minLength": 1},
            "definition_hash": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
        })
        required.extend(["schema_version", "registry_version", "definition_hash"])
    return {
        "$schema": JSON_SCHEMA_DRAFT,
        "$id": "https://commodex.dev/schemas/quantity.json",
        "title": "CommodexQuantity",
        "type": "object",
        "properties": props,
        "required": required,
        "additionalProperties": False,
    }


def semantic_quantity_json_schema() -> dict[str, Any]:
    """Return Draft 2020-12 JSON Schema for ``PhysicalQuantity``, ``PositionQuantity``, and ``ExposureQuantity``."""
    base = quantity_json_schema(include_metadata=True)
    props = dict(base["properties"])
    props["quantity_kind"] = {"type": "string", "enum": ["physical", "position", "exposure"]}
    return {
        "$schema": JSON_SCHEMA_DRAFT,
        "$id": "https://commodex.dev/schemas/semantic_quantity.json",
        "title": "CommodexSemanticQuantity",
        "type": "object",
        "properties": props,
        "required": [*base["required"], "quantity_kind"],
        "additionalProperties": False,
    }


def conversion_result_json_schema() -> dict[str, Any]:
    """Return Draft 2020-12 JSON Schema for ``ConversionResult.to_dict()`` audit records."""
    qty_ref = {
        "type": "object",
        "properties": {"magnitude": {"type": "string"}, "unit": {"type": "string"}},
        "required": ["magnitude", "unit"],
        "additionalProperties": False,
    }
    return {
        "$schema": JSON_SCHEMA_DRAFT,
        "$id": "https://commodex.dev/schemas/conversion_result.json",
        "title": "ConversionResult",
        "type": "object",
        "properties": {
            "quantity": qty_ref,
            "original_quantity": qty_ref,
            "commodity_id": {"type": ["string", "null"]},
            "conversion_path": {"type": "array", "items": {"type": "string"}},
            "assay_id": {"type": ["string", "null"]},
            "assay_version": {"type": ["string", "null"]},
            "reference_conditions": {"type": ["object", "null"]},
            "classification": {"type": "string"},
            "method": {"type": "string"},
            "standard": {"type": ["string", "null"]},
            "standard_version": {"type": ["string", "null"]},
            "registry_version": {"type": "string"},
            "registry_hash": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "estimated": {"type": "boolean"},
            "uncertainty": {"type": ["string", "null"]},
            "warnings": {"type": "array", "items": {"type": "string"}},
        },
        "required": [
            "quantity",
            "original_quantity",
            "conversion_path",
            "classification",
            "method",
            "registry_version",
            "registry_hash",
            "estimated",
            "warnings",
        ],
        "additionalProperties": False,
    }


def _annotation_to_schema(annotation: Any, field_name: str) -> dict[str, Any]:
    origin = get_origin(annotation)
    args = get_args(annotation)
    if origin is Literal:
        return {"enum": list(args)}
    if args:
        non_none = [a for a in args if a is not type(None)]
        allows_null = len(non_none) != len(args)
        if len(non_none) == 1:
            sub = _annotation_to_schema(non_none[0], field_name)
            if allows_null and "type" in sub:
                cur_t = sub["type"]
                sub = {**sub, "type": [*cur_t, "null"] if isinstance(cur_t, list) else [cur_t, "null"]}
            return sub
        # Numeric union e.g. float | Decimal | int
        if all(a in (int, float, Decimal) for a in non_none):
            schema: dict[str, Any] = {"type": ["number", "string", "null"] if allows_null else ["number", "string"]}
            if field_name.endswith(("_pct", "_percentage")) and "_per_" not in field_name:
                schema["minimum"] = 0
                schema["maximum"] = 100
            return schema
    if isinstance(annotation, type) and issubclass(annotation, Enum):
        return {"type": "string", "enum": [m.value for m in annotation]}
    if annotation is bool:
        return {"type": "boolean"}
    if annotation is int:
        return {"type": "integer"}
    if annotation in (float, Decimal):
        num_s: dict[str, Any] = {"type": ["number", "string"] if annotation is Decimal else "number"}
        if field_name.endswith(("_pct", "_percentage")) and "_per_" not in field_name:
            num_s["minimum"] = 0
            num_s["maximum"] = 100
        return num_s
    if annotation is str:
        return {"type": "string"}
    if origin in (tuple, list):
        return {"type": "array"}
    if origin is not None and "Mapping" in str(origin) or annotation is dict:
        return {"type": "object"}
    return {}


def dataclass_json_schema(cls: type[Any]) -> dict[str, Any]:
    """Generate a Draft 2020-12 JSON Schema for any Commodex assay or request dataclass."""
    if not isinstance(cls, type) or not is_dataclass(cls):
        raise TypeError(f"Expected a dataclass type, got {cls!r}.")
    try:
        hints = get_type_hints(cls)
    except Exception:
        hints = {}
    props: dict[str, Any] = {}
    required: list[str] = []
    for f in fields(cls):
        ann = hints.get(f.name, f.type)
        props[f.name] = _annotation_to_schema(ann, f.name)
        if f.default is MISSING and f.default_factory is MISSING:
            required.append(f.name)
    schema: dict[str, Any] = {
        "$schema": JSON_SCHEMA_DRAFT,
        "$id": f"https://commodex.dev/schemas/{cls.__name__}.json",
        "title": cls.__name__,
        "type": "object",
        "properties": props,
        "additionalProperties": False,
    }
    if required:
        schema["required"] = required
    return schema


def export_json_schemas() -> dict[str, dict[str, Any]]:
    """Export the canonical catalogue of Commodex JSON Schemas keyed by schema name."""
    import commodex.core.units as cu

    catalogue: dict[str, dict[str, Any]] = {
        "Quantity": quantity_json_schema(include_metadata=True),
        "SemanticQuantity": semantic_quantity_json_schema(),
        "ConversionResult": conversion_result_json_schema(),
    }
    for name in cu.__all__:
        obj = getattr(cu, name)
        if isinstance(obj, type) and is_dataclass(obj) and name not in catalogue and name not in {
            "PhysicalQuantity",
            "PositionQuantity",
            "ExposureQuantity",
        }:
            catalogue[name] = dataclass_json_schema(obj)
    return catalogue


__all__ = (
    "JSON_SCHEMA_DRAFT",
    "conversion_result_json_schema",
    "dataclass_json_schema",
    "export_json_schemas",
    "quantity_from_dict",
    "quantity_json_schema",
    "quantity_to_dict",
    "semantic_quantity_json_schema",
)
