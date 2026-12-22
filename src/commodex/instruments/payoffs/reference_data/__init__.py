"""Bundled payoff reference data: JSON schemas for every payoff family, an example, a template and golden values.

The schema documents are a portable exchange format, separate from the
payoff codec in :mod:`commodex.instruments.payoffs.serialisation`. Typical use::

    from commodex.instruments.payoffs import reference_data as rd

    rd.validate(document, rd.payoff_schema_for(document))
    rd.golden_values()["call"]              # Decimal('15000')

Validation needs ``jsonschema`` (``pip install commodex[schemas]``).
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ....core.packaged_reference import PackagedReferenceData, ReferenceDataValidationError, SchemaViolation

__all__ = (
    "ReferenceDataValidationError",
    "SchemaViolation",
    "document_names",
    "get_schema",
    "golden_values",
    "load",
    "missing_files",
    "payoff_schema_for",
    "schema_names",
    "unlisted_files",
    "validate",
    "validate_payoff",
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

# Schemas describing documents other than a single payoff definition.
_NON_PAYOFF = frozenset({"payoff", "expression", "result", "snapshot", "state"})


def payoff_schema_for(document: Mapping[str, Any]) -> str:
    """The family schema for a payoff document, from its ``payoff_type`` (``"payoff"`` if there is none)."""
    kind = document.get("payoff_type") if isinstance(document, Mapping) else None
    return kind if isinstance(kind, str) and kind in set(schema_names()) - _NON_PAYOFF else "payoff"


def validate_payoff(document: Mapping[str, Any]) -> Mapping[str, Any]:
    """Validate against the generic payoff schema, then against its family schema when it has one."""
    validate(document, "payoff")
    family = payoff_schema_for(document)
    if family != "payoff":
        validate(document, family)
    return document


def golden_values() -> Mapping[str, Decimal]:
    """The golden regression results (case name to exact value) from ``synthetic/golden.json``."""
    return MappingProxyType({k: Decimal(str(v)) for k, v in load("synthetic/golden.json").items()})
