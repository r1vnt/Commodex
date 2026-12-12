"""Environmental identities reference a declared units snapshot; schedules are separate."""

import json
from importlib.resources import files

from ..physical_markets.base import PhysicalMarketRegistry
from . import (
    carbon_allowances,
    carbon_offsets,
    renewable_certificates,
    renewable_fuel_credits,
)


def list_environmental_instruments(*, reference_version="2026-11-29"):
    data = json.loads(
        files("commodex.core.calendar")
        .joinpath("reference_data", "commodity_mappings", "environmental.json")
        .read_text(encoding="utf-8")
    )
    if data["source_version"] != reference_version:
        raise ValueError(
            "Environmental units snapshot is not available for the requested version."
        )
    return tuple(data["identifiers"])


def register_units_classifications(
    registry, unit_records, *, reference_version="2026-11-29"
):
    """Classify native unit IDs without copying assay implementations or values."""
    import re

    environmental = set(
        list_environmental_instruments(reference_version=reference_version)
    )
    records = tuple(unit_records)
    if len(records) > 100000:
        raise ValueError("Unit classification input exceeds resource limits.")
    values = []
    for record in records:
        identifier = record["id"]
        if type(identifier) is not str or not identifier:
            raise ValueError("Invalid native unit identifier.")
        if identifier not in environmental and re.search(
            r"\[instrument_|\[renewable_identification_number\]",
            record.get("definition", ""),
        ):
            raise ValueError(
                "Unresolved environmental identifier requires an updated units snapshot mapping: "
                + identifier
            )
        kind = (
            "environmental_instrument"
            if identifier in environmental
            else "analytical_property"
            if re.fullmatch(r"(API_gravity|api_gravity|specific_gravity)", identifier)
            else "measurement_unit"
        )
        values.append((identifier, kind))
    registry.classify_units(values)
    return tuple(values)


__all__ = ("list_environmental_instruments", "register_units_classifications")


__all__ += (
    "PhysicalMarketRegistry",
    "carbon_allowances",
    "carbon_offsets",
    "renewable_certificates",
    "renewable_fuel_credits",
)
