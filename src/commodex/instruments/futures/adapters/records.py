"""Offline validation and conversion of versioned external futures records.

Every record is a JSON envelope::

    {"schema_version": "1.0.0", "record_type": "futures_trade",
     "source_type": "synthetic" | "user_defined" | "external_provider",
     "source_id": "...", "recorded_at": "2027-02-10T15:00:00Z", "data": {...}}

:func:`adapt_record` checks the envelope and ``data`` against the packaged
Draft 2020-12 schema for its record type (``commodex[schemas]``), then builds
the typed objects through the futures factory, so an external record can
never produce a contract the library would reject.

Provenance stays on every product and contract the record defines: the
metadata records the source type and id, and a ``synthetic`` record is
labelled ``SYNTHETIC`` so a fixture can never pass for real data. A synthetic
``source_id`` must start with ``SYNTHETIC.``. Nothing here opens files, paths
or URLs, and nothing connects to an exchange, clearing house or broker:
callers pass text or mappings they already hold.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime

from ...base.support.records import (
    SCHEMA_VERSION,
    SOURCE_STATUS,
    SYNTHETIC_PREFIX,
    available_at,
    load_json,
    packaged_schema,
    schema_validator,
    stamped_metadata,
)
from ..base import FuturesInstrument, FuturesProduct, FuturesTrade
from ..delivery.tender import DeliveryTender
from ..exceptions import FuturesError, FuturesValidationError
from ..expiry.cascading import CascadeMap
from ..registry import SECTORS
from ..sectors.common import SectorContract
from . import (
    clearing_statements,
    delivery_records,
    executions,
    margin_records,
    product_definitions,
    settlement_prices,
)

__all__ = [
    "RECORD_TYPES",
    "SCHEMA_VERSION",
    "SYNTHETIC_PREFIX",
    "FuturesRecord",
    "adapt_record",
    "get_schema",
    "load_record",
]


_PARSERS = {
    "futures_product": lambda d, s: product_definitions.product(d),
    "futures_contract": lambda d, s: product_definitions.sector_or_contract(d),
    "futures_trade": lambda d, s: executions.trade(d),
    "futures_holding": clearing_statements.statement,
    "settlement_price": settlement_prices.price,
    "settlement_correction": settlement_prices.correction,
    "margin_requirement": margin_records.requirement,
    "margin_entry": margin_records.entry,
    "delivery_tender": delivery_records.tender,
    "delivery_assignment": delivery_records.assignment,
    "continuous_definition": lambda d, s: product_definitions.continuous_definition(d),
}
RECORD_TYPES = tuple(sorted((*_PARSERS, "cascade_map")))

_STATUS = SOURCE_STATUS


@dataclass(frozen=True, slots=True)
class FuturesRecord:
    """One adapted record: the typed value plus where and when it came from."""

    record_type: str
    source_id: str
    source_type: str
    recorded_at: datetime
    available_at: datetime  # the latest of recorded_at and every *_at stamp in the data
    value: object
    instrument_id: str | None = None
    sector: str | None = None  # the sector a contract record declares; the value is then its sector contract

    @property
    def synthetic(self) -> bool:
        return self.source_type == "synthetic"


def get_schema(record_type: str) -> dict:
    """An independent copy of a packaged Draft 2020-12 schema."""
    if record_type not in RECORD_TYPES:
        raise FuturesValidationError(f"Unknown futures record type {record_type!r}")
    return packaged_schema("commodex.instruments.futures", record_type)


def _validator(kind):
    return schema_validator("commodex.instruments.futures", kind)


_metadata = stamped_metadata


def _label(value, args):
    """Stamp provenance on every product and contract a value carries."""
    if isinstance(value, (FuturesProduct, FuturesInstrument)):
        return replace(value, metadata=_metadata(value.metadata, *args))
    if isinstance(value, (FuturesTrade, DeliveryTender)):
        return replace(value, instrument=_label(value.instrument, args))
    if isinstance(value, SectorContract):
        return replace(value, contract=_label(value.contract, args))
    if isinstance(value, CascadeMap):
        return CascadeMap(rules=tuple(
            replace(rule, steps=tuple(replace(step, child_product=_label(step.child_product, args))
                                      for step in rule.steps)) for rule in value.rules))
    return value


def _instrument_id(value) -> str | None:
    if isinstance(value, FuturesInstrument):
        return str(value.instrument_id)
    if isinstance(value, SectorContract):
        return str(value.contract.instrument_id)
    instrument = getattr(value, "instrument", None)
    if isinstance(instrument, FuturesInstrument):
        return str(instrument.instrument_id)
    found = getattr(value, "instrument_id", None)
    return str(found) if found is not None else None


def adapt_record(payload, *, products: Mapping[str, FuturesProduct] | None = None) -> FuturesRecord:
    """Validate one mapping and build its typed value, keeping its provenance.

    ``products`` resolves products that a record names by id (cascade-map steps).
    """
    try:
        from jsonschema import ValidationError
    except ImportError as exc:
        raise ImportError("Install commodex[schemas] to import futures records") from exc
    if not isinstance(payload, dict) or payload.get("record_type") not in RECORD_TYPES:
        raise FuturesValidationError("Expected a recognised futures record")
    kind = payload["record_type"]
    try:
        _validator(kind).validate(payload)
        data, source, source_type = payload["data"], payload["source_id"], payload["source_type"]
        if source_type == "synthetic" and not source.startswith(SYNTHETIC_PREFIX):
            raise FuturesValidationError(f"Synthetic records must have a source_id starting {SYNTHETIC_PREFIX!r}")
        sector = data.get("sector") if kind == "futures_contract" else None
        if sector is not None and sector not in SECTORS:
            raise FuturesValidationError(f"Unknown sector {sector!r}; registered sectors are {sorted(SECTORS)}")
        recorded = datetime.fromisoformat(payload["recorded_at"])
        available = available_at(recorded, data)
        built = (product_definitions.cascade_map(data, products) if kind == "cascade_map"
                 else _PARSERS[kind](data, source))
        value = _label(built, (source_type, source, recorded))
        return FuturesRecord(kind, source, source_type, recorded, available, value, _instrument_id(value), sector)
    except ValidationError as exc:
        raise FuturesValidationError(f"Invalid {kind} at {exc.json_path}: {exc.message}") from exc
    except FuturesError:
        raise
    except (ValueError, TypeError, LookupError, ArithmeticError) as exc:
        raise FuturesValidationError(f"Invalid {kind} record ({exc})") from exc


def load_record(text: str | bytes, *, products: Mapping[str, FuturesProduct] | None = None) -> FuturesRecord:
    """Read caller-supplied JSON text. Never opens paths or URLs."""
    return adapt_record(load_json(text, error=FuturesValidationError), products=products)
