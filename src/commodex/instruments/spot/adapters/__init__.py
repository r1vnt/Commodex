"""Offline external record adapters. Schema validation uses the optional schemas extra."""

from .provider import SpotRecordProvider
from .records import RECORD_TYPES, SpotRecord, adapt_record, get_schema, load_record

__all__ = ["RECORD_TYPES", "SpotRecord", "SpotRecordProvider", "adapt_record", "get_schema", "load_record"]
