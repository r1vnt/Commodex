"""Bundled futures reference data: record schemas and synthetic examples.

``schemas/<record_type>.schema.json`` describes each version 1 external
record (products, contracts, trades, clearing holdings, settlement prices and
corrections, margin requirements and entries, tenders, assignments, cascade
maps and continuous definitions). ``examples/records/`` holds one example per
record type and ``examples/sectors/<sector>/`` one contract per sector.

Every example is synthetic: its ``source_id`` starts ``SYNTHETIC.`` and none
of its figures are real exchange terms, prices, margin rates or limits.
Typical use::

    from commodex.instruments.futures import reference_data as rd

    rd.example_paths("sectors")                 # ("examples/sectors/agriculture/futures_contract.json", ...)
    record = rd.load_example("examples/records/futures_trade.json")
    record.value                                # a FuturesTrade, labelled synthetic

Validation needs ``jsonschema`` (``pip install commodex[schemas]``).
"""

from __future__ import annotations

from ....core.packaged_reference import (
    PackagedReferenceData,
    ReferenceDataValidationError,
    SchemaViolation,
)

__all__ = (
    "ReferenceDataValidationError",
    "SchemaViolation",
    "example_paths",
    "get_schema",
    "load",
    "load_example",
    "schema_names",
    "validate",
    "violations",
)

_DATA = PackagedReferenceData(__name__)

schema_names = _DATA.schema_names
get_schema = _DATA.get_schema
load = _DATA.load
validate = _DATA.validate
violations = _DATA.violations


def example_paths(group: str | None = None) -> tuple[str, ...]:
    """Every example path (``"examples/records/..."``), optionally only ``"records"`` or ``"sectors"``."""
    root = _DATA._root.joinpath("examples")
    found: list[str] = []

    def walk(node, prefix):
        for child in node.iterdir():
            if child.is_dir():
                walk(child, f"{prefix}/{child.name}")
            elif child.name.endswith(".json"):
                found.append(f"{prefix}/{child.name}")

    start = root.joinpath(group) if group else root
    if start.is_dir():
        walk(start, f"examples/{group}" if group else "examples")
    return tuple(sorted(found))


def load_example(path: str):
    """One example adapted through ``futures.adapters.records``: a ``FuturesRecord`` with its typed value."""
    from ..adapters.records import load_record

    return load_record(_DATA.read_text(path))
