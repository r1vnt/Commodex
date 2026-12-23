"""Offline validation and conversion of versioned external forward records (section 29).

Every record is a JSON envelope::

    {"schema_version": "1.0.0", "record_type": "forward_contract",
     "source_type": "synthetic" | "user_defined" | "external_provider",
     "source_id": "...", "recorded_at": "2027-01-04T09:00:00Z", "data": {...}}

:func:`adapt_record` checks the envelope and ``data`` against the packaged
Draft 2020-12 schema for its record type (``commodex[schemas]``), then builds
the typed objects through the forward factory, so an external record can
never produce a forward that the library would reject.

Provenance is kept on every definition: its metadata records the source type
and source id, and anything from a ``synthetic`` record is labelled
``synthetic`` (``verification_status = SYNTHETIC``) so a fixture can never pass
for real data. Nothing here opens files, paths or URLs: callers pass text or
mappings.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from datetime import datetime
from functools import lru_cache
from importlib.resources import files

from pint.errors import PintError

from ...base.enums import VerificationStatus
from ..base import ForwardInstrument, ForwardProduct, ForwardTrade
from ..contracts.outright import ForwardContract
from ..exceptions import ForwardError, ForwardValidationError
from ..lifecycle.amendments import ForwardAmendment
from ..metadata import forward_metadata
from ..structures.multi_leg import StructureLeg
from . import (
    broker_records,
    clearing_records,
    confirmations,
    delivery_records,
    external_instruments,
    nomination_records,
    trade_records,
)

__all__ = [
    "RECORD_TYPES",
    "SCHEMA_VERSION",
    "SYNTHETIC_PREFIX",
    "ForwardRecord",
    "adapt_record",
    "get_schema",
    "load_record",
]

SCHEMA_VERSION = "1.0.0"
SYNTHETIC_PREFIX = "SYNTHETIC."

_PARSERS = {
    "forward_product": external_instruments.product,
    "forward_contract": trade_records.contract,
    "forward_trade": trade_records.trade,
    "forward_leg": trade_records.leg,
    "forward_convention": trade_records.convention,
    "forward_pricing": trade_records.pricing,
    "forward_quantity": trade_records.quantity,
    "forward_delivery": trade_records.delivery,
    "forward_settlement": trade_records.settlement,
    "forward_strip": trade_records.strip,
    "forward_flexibility": trade_records.flexibility,
    "forward_election": trade_records.election,
    "forward_amendment": trade_records.amendment,
    "forward_exposure": trade_records.exposure,
    "otc_confirmation": confirmations.otc_confirmation,
    "broker_record": broker_records.broker_trade,
    "etrm_record": external_instruments.etrm_record,
    "clearing_record": clearing_records.clearing_record,
    "delivery_schedule": delivery_records.delivery_schedule,
    "curve_assignment": external_instruments.curve_assignment,
}
_WITH_SOURCE = {"delivery_record": delivery_records.delivery_record,
                "nomination_record": nomination_records.nomination_record}
RECORD_TYPES = tuple(sorted((*_PARSERS, *_WITH_SOURCE)))

_STATUS = {"synthetic": VerificationStatus.SYNTHETIC, "user_defined": VerificationStatus.USER_DEFINED,
           "external_provider": VerificationStatus.EXTERNALLY_SUPPLIED}


@dataclass(frozen=True, slots=True)
class ForwardRecord:
    """One adapted record: the typed value plus where and when it came from."""

    record_type: str
    source_id: str
    source_type: str
    recorded_at: datetime
    available_at: datetime
    value: object
    instrument_id: str | None = None

    @property
    def synthetic(self) -> bool:
        return self.source_type == "synthetic"


def get_schema(record_type: str) -> dict:
    """An independent copy of a packaged Draft 2020-12 schema."""
    if record_type not in RECORD_TYPES:
        raise ForwardValidationError(f"Unknown forward record type {record_type!r}")
    root = files("commodex.instruments.forwards").joinpath("reference_data", "schemas")
    return json.loads(root.joinpath(f"{record_type}.schema.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=len(RECORD_TYPES))
def _validator(kind):
    from jsonschema import Draft202012Validator, FormatChecker

    checker = FormatChecker()  # date-time checking otherwise needs a further optional package

    @checker.checks("date-time", raises=ValueError)
    def timestamp(value):
        if not isinstance(value, str):
            return True
        if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:[0-5]\d)", value):
            return False
        return datetime.fromisoformat(value).utcoffset() is not None

    return Draft202012Validator(get_schema(kind), format_checker=checker)


def _label_instrument(instrument: ForwardInstrument, source_type: str, source_id: str, recorded_at: datetime):
    base = instrument.metadata
    status = _STATUS[source_type]
    if (source_type == "external_provider" and base is not None
            and base.verification_status is VerificationStatus.INDEPENDENTLY_VERIFIED):
        status = base.verification_status  # a named confirmer verified it
    fields = {"source_type": source_type, "verification_status": status, "recorded_at": recorded_at}
    if not (base and (base.provider_id or base.source_id)):
        fields["source_id"] = source_id
    if status is not VerificationStatus.INDEPENDENTLY_VERIFIED and base is not None and base.verified_by:
        fields["verified_by"] = None  # a synthetic or user record cannot carry a verification claim
    return replace(instrument, metadata=forward_metadata(base=base, **fields))


def _label(value, record_args):
    """Stamp provenance on every forward definition a value carries."""
    if isinstance(value, ForwardInstrument):
        return _label_instrument(value, *record_args)
    if isinstance(value, ForwardContract):
        return replace(value, instrument=_label_instrument(value.instrument, *record_args))
    if isinstance(value, (ForwardTrade, ForwardAmendment)):
        name = "instrument" if isinstance(value, ForwardTrade) else "amended_terms"
        return replace(value, **{name: _label_instrument(getattr(value, name), *record_args)})
    if isinstance(value, StructureLeg):
        return replace(value, contract=_label(value.contract, record_args))
    if isinstance(value, ForwardProduct):
        fields = {"source_type": record_args[0], "verification_status": _STATUS[record_args[0]],
                  "source_id": record_args[1]}
        return replace(value, metadata=forward_metadata(base=value.metadata, **fields))
    return value


def _instrument_id(kind, data, value):
    for source in (data, data.get("contract", {}), data.get("trade", {}).get("contract", {}),
                   data.get("amended_contract", {})):
        if isinstance(source, dict) and "instrument_id" in source:
            return source["instrument_id"]
    if kind == "forward_strip":
        return data["strip_id"]
    return None


def adapt_record(payload) -> ForwardRecord:
    """Validate one mapping and build its typed value, keeping its provenance."""
    try:
        from jsonschema import ValidationError
    except ImportError as exc:
        raise ImportError("Install commodex[schemas] to import forward records") from exc
    if not isinstance(payload, dict) or payload.get("record_type") not in RECORD_TYPES:
        raise ForwardValidationError("Expected a recognised forward record")
    kind = payload["record_type"]
    try:
        _validator(kind).validate(payload)
        data, source, source_type = payload["data"], payload["source_id"], payload["source_type"]
        if source_type == "synthetic" and not source.startswith(SYNTHETIC_PREFIX):
            raise ForwardValidationError(f"Synthetic records must have a source_id starting {SYNTHETIC_PREFIX!r}")
        recorded = datetime.fromisoformat(payload["recorded_at"])
        stamps = [datetime.fromisoformat(v) for k, v in data.items() if k.endswith("_at") and isinstance(v, str)]
        available = max([recorded, *stamps])
        value = _WITH_SOURCE[kind](data, source) if kind in _WITH_SOURCE else _PARSERS[kind](data)
        value = _label(value, (source_type, source, recorded))
        return ForwardRecord(kind, source, source_type, recorded, available, value, _instrument_id(kind, data, value))
    except ValidationError as exc:
        raise ForwardValidationError(f"Invalid {kind} at {exc.json_path}: {exc.message}") from exc
    except ForwardError:
        raise
    except (ValueError, TypeError, LookupError, ArithmeticError, PintError) as exc:
        raise ForwardValidationError(f"Invalid {kind} record ({exc})") from exc


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ForwardValidationError("Duplicate JSON property")
    return result


def load_record(text: str | bytes) -> ForwardRecord:
    """Read caller-supplied JSON text. Never opens paths or URLs."""
    try:
        return adapt_record(json.loads(text, object_pairs_hook=_unique))
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise ForwardValidationError("Malformed forward record JSON") from exc
