"""Offline validation and conversion of versioned external spot documents."""

import json
import re
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from importlib.resources import files

from pint.errors import PintError

from ..exceptions import SpotValidationError
from . import trade_records
from .auction_results import auction_result
from .delivery_records import delivery_record
from .physical_records import inspection, measurement
from .registry_records import registry_transfer

_SIMPLE = {
    "spot_product": trade_records.product, "spot_contract": trade_records.contract,
    "spot_trade": trade_records.trade, "pricing_terms": trade_records.pricing,
    "delivery_terms": trade_records.delivery, "quantity_terms": trade_records.quantity,
    "inspection_record": inspection, "auction_result": auction_result,
}
RECORD_TYPES = tuple(sorted((*_SIMPLE, "spot_convention", "measurement_record", "delivery_record", "registry_transfer")))


@dataclass(frozen=True, slots=True)
class SpotRecord:
    record_type: str
    source_id: str
    source_type: str
    recorded_at: datetime
    available_at: datetime
    value: object
    instrument_id: str | None = None


def get_schema(record_type: str) -> dict:
    """Return an independent copy of a packaged Draft 2020-12 schema."""
    if record_type not in RECORD_TYPES:
        raise SpotValidationError("Unknown spot record type")
    root = files("commodex.instruments.spot").joinpath("reference_data", "schemas")
    return json.loads(root.joinpath(f"{record_type}.schema.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=len(RECORD_TYPES))
def _validator(kind):
    from jsonschema import Draft202012Validator, FormatChecker

    # jsonschema's date-time checker depends on a separate optional package.
    checker = FormatChecker()

    @checker.checks("date-time", raises=ValueError)
    def timestamp(value):
        if not isinstance(value, str):
            return True
        if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:[0-5]\d)", value):
            return False
        return datetime.fromisoformat(value).utcoffset() is not None

    return Draft202012Validator(get_schema(kind), format_checker=checker)


def adapt_record(payload) -> SpotRecord:
    """Validate one mapping. Preserve provenance even for models without a source field."""
    try:
        from jsonschema import ValidationError
    except ImportError as exc:
        raise ImportError("Install commodex[schemas] to import spot records") from exc
    if not isinstance(payload, dict) or payload.get("record_type") not in RECORD_TYPES:
        raise SpotValidationError("Expected a recognised spot record")
    kind = payload["record_type"]
    try:
        _validator(kind).validate(payload)
        data = payload["data"]
        recorded = datetime.fromisoformat(payload["recorded_at"])
        source = payload["source_id"]
        available = max([recorded] + [datetime.fromisoformat(v) for k, v in data.items() if k.endswith("_at")])
        if kind == "spot_convention":
            value = trade_records.convention(data, recorded)
        elif kind == "measurement_record":
            value = measurement(data, source)
        elif kind == "delivery_record":
            value = delivery_record(data, source, recorded)
        elif kind == "registry_transfer":
            value = registry_transfer(data, source)
        else:
            value = _SIMPLE[kind](data)
        instrument_id = data.get("contract", data).get("instrument_id")
        return SpotRecord(kind, source, payload["source_type"], recorded, available, value, instrument_id)
    except ValidationError as exc:
        raise SpotValidationError(f"Invalid {kind} at {exc.json_path}") from exc
    except SpotValidationError:
        raise
    except (ValueError, TypeError, LookupError, ArithmeticError, PintError) as exc:
        raise SpotValidationError(f"Invalid {kind} record") from exc


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise SpotValidationError("Duplicate JSON property")
    return result


def load_record(text: str | bytes) -> SpotRecord:
    """Read JSON supplied by the caller without opening paths or URLs."""
    try:
        return adapt_record(json.loads(text, object_pairs_hook=_unique))
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise SpotValidationError("Malformed spot record JSON") from exc
