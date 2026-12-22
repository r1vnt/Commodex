"""Bundled specification reference data: JSON schemas, a template, examples, the commodity groups and a manifest.

Everything here is synthetic or a template; commercial exchange
specifications must be supplied externally. Typical use::

    from commodex.instruments.specifications import reference_data as rd

    rd.validate(document, "product")
    spec = rd.load_specification("examples/example_crude_future.json")
    rd.GROUPS["energy"]

Validation needs ``jsonschema`` (``pip install commodex[schemas]``).
"""

from __future__ import annotations

from ....core.packaged_reference import PackagedReferenceData, ReferenceDataValidationError, SchemaViolation
from .commodity_groups import GROUPS, SUBTYPES

__all__ = (
    "GROUPS",
    "SUBTYPES",
    "ReferenceDataValidationError",
    "SchemaViolation",
    "document_names",
    "get_schema",
    "load",
    "load_specification",
    "missing_files",
    "schema_names",
    "unlisted_files",
    "validate",
    "violations",
)

_DATA = PackagedReferenceData(__name__)

schema_names = _DATA.schema_names
get_schema = _DATA.get_schema
document_names = _DATA.document_names
load = _DATA.load
validate = _DATA.validate
violations = _DATA.violations
missing_files = _DATA.missing_files
unlisted_files = _DATA.unlisted_files


def load_specification(path: str = "examples/example_crude_future.json", *, validate_schema: bool = False):
    """A bundled document parsed into a ``ProductSpecification``, optionally schema-checked first."""
    import json

    from ..adapters.base import parse_specification_record

    raw = json.loads(_DATA.read_text(path))
    if validate_schema:
        validate(raw, "product")
    return parse_specification_record(raw, provider_id=f"reference_data:{path}")
