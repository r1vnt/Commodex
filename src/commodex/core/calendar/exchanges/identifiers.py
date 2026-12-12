"""Canonical Commodex identifiers are distinct from externally assigned MICs."""

import csv
import io
import re
from dataclasses import dataclass, replace
from hashlib import sha256
from typing import NewType
from urllib.parse import urlparse

ExchangeGroupID = NewType("ExchangeGroupID", str)
ExchangeID = NewType("ExchangeID", str)
VenueID = NewType("VenueID", str)
OperatingMIC = NewType("OperatingMIC", str)
SegmentMIC = NewType("SegmentMIC", str)
ClearingHouseID = NewType("ClearingHouseID", str)
MarketOperatorID = NewType("MarketOperatorID", str)
ProductGroupID = NewType("ProductGroupID", str)
ProductID = NewType("ProductID", str)
CommodityID = NewType("CommodityID", str)
BenchmarkID = NewType("BenchmarkID", str)
CalendarID = NewType("CalendarID", str)
CalendarVersionID = NewType("CalendarVersionID", str)
SessionTemplateID = NewType("SessionTemplateID", str)


def validate_identifier(value):
    if type(value) is not str or not re.fullmatch(r"[A-Z0-9][A-Z0-9_.-]{0,191}", value):
        raise ValueError(
            "Canonical identifiers require uppercase letters, digits, dots, underscores or hyphens."
        )
    return value


def validate_mic(value):
    if type(value) is not str or not re.fullmatch(r"[A-Z0-9]{4}", value):
        raise ValueError(
            "A MIC requires four uppercase alphanumeric characters; syntax does not verify ISO registration."
        )
    return value


@dataclass(frozen=True, slots=True)
class MICRecord:
    mic: str
    operating_mic: str
    kind: str
    name: str
    status: str
    country_code: str
    metadata: object

    def __post_init__(self):
        validate_mic(self.mic)
        validate_mic(self.operating_mic)
        if self.kind not in {"OPRT", "SGMT"}:
            raise ValueError("MIC must be operating or segment.")
        if self.kind == "OPRT" and self.mic != self.operating_mic:
            raise ValueError("Operating MIC record must reference itself.")
        if not self.name or len(self.country_code) != 2:
            raise ValueError("MIC name/country data is incomplete.")


def import_mic_catalogue(payload, *, metadata, max_records=20000):
    """Import a supplied ISO RA CSV; never guess MICs from venue names.

    Official source: https://www.iso20022.org/market-identifier-codes
    Fetching/version selection remains explicit. Merely supplying this URL does
    not elevate the caller's independent verification status.
    """
    from .types import ReferenceMetadata

    if not isinstance(metadata, ReferenceMetadata):
        raise TypeError("MIC imports require reference metadata.")
    if urlparse(metadata.source_url or "").hostname not in {
        "iso20022.org",
        "www.iso20022.org",
    }:
        raise ValueError(
            "MIC reference imports require an attributed official ISO RA source."
        )
    if type(max_records) is not int or not 1 <= max_records <= 100000:
        raise ValueError("MIC record limit is invalid.")
    raw = payload.encode("utf-8") if isinstance(payload, str) else payload
    if not isinstance(raw, bytes) or len(raw) > 33554432:
        raise ValueError("MIC CSV must be bounded UTF-8 data.")
    checksum = sha256(raw).hexdigest()
    if (
        metadata.source_content_hash is not None
        and metadata.source_content_hash != checksum
    ):
        raise ValueError("MIC source checksum mismatch.")
    metadata = replace(metadata, source_content_hash=checksum)
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    required = {
        "MIC",
        "OPERATING MIC",
        "OPRT/SGMT",
        "MARKET NAME-INSTITUTION DESCRIPTION",
        "STATUS",
        "ISO COUNTRY CODE (ISO 3166)",
    }
    if reader.fieldnames is None or not required <= set(reader.fieldnames):
        raise ValueError("Unsupported ISO RA CSV column schema.")
    records, seen = [], set()
    for row in reader:
        if len(records) >= max_records:
            raise ValueError("MIC CSV exceeds max_records.")
        if row["MIC"] in seen:
            raise ValueError("Duplicate MIC in catalogue snapshot.")
        seen.add(row["MIC"])
        records.append(
            MICRecord(
                row["MIC"],
                row["OPERATING MIC"],
                row["OPRT/SGMT"],
                row["MARKET NAME-INSTITUTION DESCRIPTION"],
                row["STATUS"],
                row["ISO COUNTRY CODE (ISO 3166)"],
                metadata,
            )
        )
    return tuple(records)


__all__ = (
    "BenchmarkID",
    "CalendarID",
    "CalendarVersionID",
    "ClearingHouseID",
    "CommodityID",
    "ExchangeGroupID",
    "ExchangeID",
    "MICRecord",
    "MarketOperatorID",
    "OperatingMIC",
    "ProductGroupID",
    "ProductID",
    "SegmentMIC",
    "SessionTemplateID",
    "VenueID",
    "import_mic_catalogue",
    "validate_identifier",
    "validate_mic",
)
