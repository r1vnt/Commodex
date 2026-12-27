"""Offline validation and conversion of versioned external swap records.

Every record is a JSON envelope::

    {"schema_version": "1.0.0", "record_type": "swap_trade",
     "source_type": "synthetic" | "user_defined" | "external_provider",
     "source_id": "...", "recorded_at": "2027-02-10T15:00:00Z", "data": {...}}

:func:`adapt_record` checks the envelope and ``data`` against the packaged
Draft 2020-12 schema for its record type (``commodex[schemas]``), then builds
the typed objects through the swap classes themselves, so an external
record can never produce a swap the library would reject. The schemas are
generated from those same classes (``scripts/swaps/generate_reference_data.py``),
so a record format and the code it feeds cannot drift apart.

Record types: ``swap_product``, ``swap`` (optionally wrapped in a registered
sector), ``swap_leg``, ``swap_schedule``, ``swap_trade``, ``fixing``,
``election``, ``amendment``, ``novation``, ``termination``,
``clearing_record``, ``collateral_record`` and ``netting_group``.

Provenance stays on every product, swap and trade a record defines: the
metadata records the source type and id, and a ``synthetic`` record is
labelled ``SYNTHETIC`` (its ``source_id`` must start ``SYNTHETIC.``) so a
fixture can never pass for real data. Every record keeps its identifiers and
its received and recorded timestamps, which regulatory reporting needs.
Nothing here opens files, paths or URLs, and nothing connects to a
benchmark, clearing house, trade repository or confirmation platform.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime

from ...base.support.records import (
    SCHEMA_VERSION,
    SYNTHETIC_PREFIX,
    available_at,
    load_json,
    packaged_schema,
    schema_validator,
    stamped_metadata,
)
from ...base.support.terms import TermConverter
from ...base.types import PartyReference
from ..base import SwapInstrument, SwapLeg, SwapProduct, SwapTrade
from ..collateral.records import CollateralRecord
from ..exceptions import SwapError, SwapValidationError
from ..features.elections import FeatureElection
from ..legs.fixed import FixedPriceSchedule
from ..lifecycle.instructions import (
    AmendmentInstruction,
    ClearingInstruction,
    NovationInstruction,
    TerminationInstruction,
)
from ..pricing.disruption import PublishedFixing
from ..registry import SECTORS, sector_preset
from ..sectors.common import SectorSwap
from ..settlement.statements import NettingStatement
from ..types import LegPriceRule, LegSchedule

__all__ = [
    "CONVERTER",
    "RECORD_CLASSES",
    "RECORD_TYPES",
    "SCHEMA_VERSION",
    "SYNTHETIC_PREFIX",
    "SwapRecord",
    "adapt_record",
    "get_schema",
    "load_record",
]

PACKAGE = "commodex.instruments.swaps"


def _party(value):
    if isinstance(value, str):
        return PartyReference(party_id=value)
    return CONVERTER.record(PartyReference, value)


def _price_rule(value):
    """A price rule; its fixed price schedule, conversion factors and formula are records of their own."""
    from ...base.support.physical import PhysicalFactor
    from ..legs.formula import FormulaDefinition

    if not isinstance(value, Mapping):
        raise SwapValidationError("A price rule is given as an object")
    data = dict(value)
    given = {}
    formula = data.pop("formula", None)
    if formula is not None:
        given["formula"] = CONVERTER.record(FormulaDefinition, formula)
    schedule = data.pop("fixed_schedule", None)
    if schedule is not None:
        given["fixed_schedule"] = CONVERTER.record(FixedPriceSchedule, schedule)
    factors = data.pop("conversion_factors", None)
    if factors:
        given["conversion_factors"] = tuple(CONVERTER.record(PhysicalFactor, f) for f in factors)
    return CONVERTER.record(LegPriceRule, data, given=given)


CONVERTER = TermConverter(SwapValidationError, {PartyReference: _party, LegPriceRule: _price_rule})

RECORD_CLASSES: Mapping[str, type] = {
    "swap_product": SwapProduct,
    "swap": SwapInstrument,
    "swap_leg": SwapLeg,
    "swap_schedule": LegSchedule,
    "swap_trade": SwapTrade,
    "fixing": PublishedFixing,
    "election": FeatureElection,
    "amendment": AmendmentInstruction,
    "novation": NovationInstruction,
    "termination": TerminationInstruction,
    "clearing_record": ClearingInstruction,
    "collateral_record": CollateralRecord,
    "netting_group": NettingStatement,
}
RECORD_TYPES = tuple(sorted(RECORD_CLASSES))


@dataclass(frozen=True, slots=True)
class SwapRecord:
    """One adapted record: the typed value plus where and when it came from."""

    record_type: str
    source_id: str
    source_type: str
    recorded_at: datetime
    available_at: datetime  # the latest of recorded_at and every *_at stamp in the data
    value: object
    instrument_id: str | None = None
    sector: str | None = None  # the sector a swap record declares; the value is then its sector swap

    @property
    def synthetic(self) -> bool:
        return self.source_type == "synthetic"


def get_schema(record_type: str) -> dict:
    """An independent copy of a packaged Draft 2020-12 schema."""
    if record_type not in RECORD_TYPES:
        raise SwapValidationError(f"Unknown swap record type {record_type!r}")
    return packaged_schema(PACKAGE, record_type)


def _sector_swap(name: str, swap: SwapInstrument, terms: Mapping | None):
    import dataclasses
    import typing

    if name not in SECTORS:
        raise SwapValidationError(f"Unknown sector {name!r}; registered sectors are {sorted(SECTORS)}")
    preset = sector_preset(name)
    hints = typing.get_type_hints(preset.sector_class)
    names = {f.name for f in dataclasses.fields(preset.sector_class) if f.init} - {"swap"}
    terms = dict(terms or {})
    unknown = sorted(set(terms) - names)
    if unknown:
        raise SwapValidationError(f"Sector {name!r} has no terms {unknown}")
    return preset.build(swap, **{key: CONVERTER.convert(hints[key], value) for key, value in terms.items()})


def _parse(kind: str, data: Mapping):
    if kind == "swap":
        swap = CONVERTER.record(SwapInstrument, data["swap"])
        return _sector_swap(data["sector"], swap, data.get("sector_terms")) if data.get("sector") else swap
    return CONVERTER.record(RECORD_CLASSES[kind], data)


def _label(value, args):
    """Stamp provenance on every product, swap and trade a value carries."""
    if isinstance(value, SwapInstrument):
        return replace(value, metadata=stamped_metadata(value.metadata, *args))
    if isinstance(value, SwapProduct):
        return replace(value, metadata=stamped_metadata(value.metadata, *args))
    if isinstance(value, SwapTrade):
        return replace(value, instrument=_label(value.instrument, args),
                       metadata=stamped_metadata(value.metadata, *args))
    if isinstance(value, SectorSwap):
        return replace(value, swap=_label(value.swap, args))
    return value


def _instrument_id(value) -> str | None:
    for candidate in (value, getattr(value, "swap", None), getattr(value, "instrument", None)):
        if isinstance(candidate, SwapInstrument):
            return str(candidate.instrument_id)
    found = getattr(value, "instrument_id", None)
    return str(found) if found is not None else None


def adapt_record(payload) -> SwapRecord:
    """Validate one mapping and build its typed value, keeping its provenance."""
    try:
        from jsonschema import ValidationError
    except ImportError as exc:
        raise ImportError("Install commodex[schemas] to import swap records") from exc
    if not isinstance(payload, dict) or payload.get("record_type") not in RECORD_TYPES:
        raise SwapValidationError("Expected a recognised swap record")
    kind = payload["record_type"]
    try:
        schema_validator(PACKAGE, kind).validate(payload)
        data, source, source_type = payload["data"], payload["source_id"], payload["source_type"]
        if source_type == "synthetic" and not source.startswith(SYNTHETIC_PREFIX):
            raise SwapValidationError(f"Synthetic records must have a source_id starting {SYNTHETIC_PREFIX!r}")
        recorded = datetime.fromisoformat(payload["recorded_at"])
        value = _label(_parse(kind, data), (source_type, source, recorded))
        return SwapRecord(kind, source, source_type, recorded, available_at(recorded, data), value,
                          _instrument_id(value), data.get("sector") if kind == "swap" else None)
    except ValidationError as exc:
        raise SwapValidationError(f"Invalid {kind} at {exc.json_path}: {exc.message}") from exc
    except SwapError:
        raise
    except (ValueError, TypeError, LookupError, ArithmeticError) as exc:
        raise SwapValidationError(f"Invalid {kind} record ({exc})") from exc


def load_record(text: str | bytes) -> SwapRecord:
    """Read caller-supplied JSON text. Never opens paths or URLs."""
    return adapt_record(load_json(text, error=SwapValidationError))
