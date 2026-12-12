"""Offline structured notice import with byte hashes and explicit human review.

This adapter accepts the documented JSON envelope only. It does not scrape,
execute expressions, import objects, infer rules from prose, or promote source
verification. Review authorises ledger ingestion; it does not certify authority.
Unknown formats and unsupported amendment fields fail explicitly.
"""

import json
from dataclasses import dataclass, replace
from datetime import date, time
from enum import Enum
from hashlib import sha256

from ..reference import (
    NoticeAudit,
    ReferenceLedger,
    ReferenceRecord,
    _instant,
    load_reference_records,
)


class ExchangeNoticeType(str, Enum):
    HOLIDAY_AMENDMENT = "holiday_amendment"
    EARLY_CLOSURE = "early_closure"
    LATE_OPENING = "late_opening"
    EMERGENCY_CLOSURE = "emergency_closure"
    SESSION_AMENDMENT = "session_amendment"
    EXPIRY_AMENDMENT = "expiry_amendment"
    DELIVERY_AMENDMENT = "delivery_amendment"
    PROMPT_SUBSTITUTION = "prompt_substitution"
    SETTLEMENT_AMENDMENT = "settlement_amendment"
    REGULATORY_AMENDMENT = "regulatory_amendment"
    PRODUCT_LAUNCH = "product_launch"
    PRODUCT_DELISTING = "product_delisting"


# Explicit target-specific data contracts. These are patches to separately
# registered base rules; import never invents a generic base or priority.
_SCHEMA = {
    "holiday_amendment": (
        "national_holiday",
        "calendar_date",
        {"calendar_id", "date"},
        {"is_business_day"},
    ),
    "early_closure": ("session", "session_date", {"session_date"}, {"close_local"}),
    "late_opening": ("session", "session_date", {"session_date"}, {"open_local"}),
    "emergency_closure": ("session", "session_date", {"session_date"}, {"closed"}),
    "session_amendment": (
        "session",
        "session_date",
        {"session_date"},
        {"open_local", "close_local", "closed", "open_day_offset", "close_day_offset"},
    ),
    "expiry_amendment": ("expiry", "contract_month", {"contract_id"}, {"expiry_date"}),
    "delivery_amendment": (
        "delivery",
        "delivery_date",
        {"contract_id"},
        {"delivery_start", "delivery_end"},
    ),
    "prompt_substitution": (
        "prompt",
        "contract_month",
        {"contract_id"},
        {"prompt_date"},
    ),
    "settlement_amendment": (
        "settlement",
        "contract_month",
        {"contract_id"},
        {"due_date"},
    ),
    "regulatory_amendment": (
        "regulatory",
        "calendar_date",
        {"scheme_id", "event_id"},
        {"event_date"},
    ),
    "product_launch": ("product", "calendar_date", {"product_id"}, {"status"}),
    "product_delisting": ("product", "calendar_date", {"product_id"}, {"status"}),
}
_ALLOWED_TARGETS = {
    "exchange_id",
    "calendar_id",
    "session_date",
    "date",
    "contract_id",
    "product_id",
    "segment_id",
    "scheme_id",
    "event_id",
}


def validate_amendment(record, notice_type, exchange_id):
    category, basis, required_targets, allowed_fields = _SCHEMA[
        ExchangeNoticeType(notice_type).value
    ]
    if not isinstance(record, ReferenceRecord) or record.role != "override":
        raise ValueError(
            "Notices contain target-specific override records, never implicit base rules."
        )
    if record.category != category or record.version_basis != basis:
        raise ValueError("Amendment category/applicability disagrees with notice type.")
    if (
        not required_targets <= record.targets.keys()
        or set(record.targets) - _ALLOWED_TARGETS
    ):
        raise ValueError("Amendment needs its declared target-specific identities.")
    if record.targets.get("exchange_id") != exchange_id:
        raise ValueError("Each amendment must explicitly target its notice exchange.")
    if not record.payload or set(record.payload) - allowed_fields:
        raise ValueError("Unsupported amendment fields for this notice type.")
    for key, value in record.payload.items():
        if key in ("is_business_day", "closed"):
            if type(value) is not bool:
                raise TypeError("Closure and business-day flags must be Boolean.")
        elif key.endswith("_offset"):
            if type(value) is not int:
                raise TypeError("Session day offsets must be integers.")
        elif key.endswith("_local"):
            if time.fromisoformat(value).tzinfo is not None:
                raise ValueError("Session clocks must be timezone-naive.")
        elif key == "status":
            expected = (
                "active"
                if notice_type == ExchangeNoticeType.PRODUCT_LAUNCH
                else "delisted"
            )
            if value != expected:
                raise ValueError("Product status disagrees with notice type.")
        else:
            date.fromisoformat(value)
    for key in ("date", "session_date"):
        if key in record.targets:
            day = date.fromisoformat(record.targets[key])
            if (
                not record.valid_from <= day
                or record.valid_to is not None
                and day >= record.valid_to
            ):
                raise ValueError("Notice target date is outside amendment validity.")
    if (
        notice_type == ExchangeNoticeType.EMERGENCY_CLOSURE
        and record.payload["closed"] is not True
    ):
        raise ValueError("Emergency closure must close the session.")
    if {"delivery_start", "delivery_end"} <= record.payload.keys() and record.payload[
        "delivery_start"
    ] >= record.payload["delivery_end"]:
        raise ValueError("Delivery amendment must have a nonempty half-open window.")
    return record


@dataclass(frozen=True, slots=True)
class ExchangeNotice:
    notice_id: str
    exchange_id: str
    notice_type: ExchangeNoticeType
    source_url: str | None
    document_hash: str
    retrieved_at: object
    amendments: tuple[ReferenceRecord, ...]
    reviewed_by: str | None = None
    reviewed_at: object = None

    def __post_init__(self):
        if any(
            type(value) is not str or not value.strip()
            for value in (self.notice_id, self.exchange_id)
        ):
            raise ValueError("Notice and exchange identities must be nonempty strings.")
        if self.source_url is not None and (
            type(self.source_url) is not str or not self.source_url.strip()
        ):
            raise ValueError("Notice source URL must be nonempty text or unknown.")
        if (
            type(self.document_hash) is not str
            or len(self.document_hash) != 64
            or any(c not in "0123456789abcdef" for c in self.document_hash)
        ):
            raise ValueError("Source bytes require a lowercase SHA-256 hash.")
        object.__setattr__(self, "notice_type", ExchangeNoticeType(self.notice_type))
        object.__setattr__(self, "retrieved_at", _instant(self.retrieved_at))
        object.__setattr__(self, "amendments", tuple(self.amendments))
        if not self.amendments:
            raise ValueError("A notice needs at least one supported amendment.")
        for record in self.amendments:
            validate_amendment(record, self.notice_type, self.exchange_id)
            if record.recorded_at != self.retrieved_at:
                raise ValueError("Notice ingestion time must equal retrieval time.")
        if (self.reviewed_by is None) != (self.reviewed_at is None):
            raise ValueError("Review requires both a reviewer and timestamp.")
        if self.reviewed_by is not None:
            if type(self.reviewed_by) is not str or not self.reviewed_by.strip():
                raise ValueError("Reviewer identity must be nonempty.")
            object.__setattr__(self, "reviewed_at", _instant(self.reviewed_at))
            if self.reviewed_at < self.retrieved_at:
                raise ValueError("Review cannot precede retrieval.")

    def review(self, reviewer, *, reviewed_at):
        return replace(self, reviewed_by=reviewer, reviewed_at=reviewed_at)

    def apply(self, ledger):
        if self.reviewed_by is None:
            raise ValueError("Notice requires explicit review before ledger ingestion.")
        if not isinstance(ledger, ReferenceLedger):
            raise TypeError("Expected ReferenceLedger.")
        records = tuple(
            replace(
                record,
                recorded_at=self.reviewed_at,
                notice_audit=NoticeAudit(
                    notice_id=self.notice_id,
                    exchange_id=self.exchange_id,
                    notice_type=self.notice_type.value,
                    source_document_hash=self.document_hash,
                    notice_source_url=self.source_url,
                    record_source_url=record.source.url,
                    retrieved_at=self.retrieved_at,
                    reviewed_by=self.reviewed_by,
                    reviewed_at=self.reviewed_at,
                ),
            )
            for record in self.amendments
        )
        return ledger.append(*records)


class ExchangeNoticeAdapter:
    """Parse bounded UTF-8 JSON bytes without runtime network access.

    Envelope: schema_version='1.0', notice_id, exchange_id, notice_type,
    source_url, records (the ReferenceRecord JSON schema). recorded_at is set
    from the supplied acquisition time; publication metadata remains untouched.
    """

    def parse(self, source_bytes, *, retrieved_at, max_bytes=2_000_000):
        if type(source_bytes) is not bytes or len(source_bytes) > max_bytes:
            raise ValueError("Notice input must be bounded source bytes.")

        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("Duplicate notice JSON key.")
                result[key] = value
            return result

        def reject(value):
            raise ValueError("Nonfinite notice numeric data is forbidden.")

        try:
            data = json.loads(
                source_bytes.decode("utf-8"),
                object_pairs_hook=unique,
                parse_constant=reject,
            )
        except (UnicodeDecodeError, RecursionError) as exc:
            raise ValueError(
                "Notice must contain bounded UTF-8 structured JSON."
            ) from exc
        expected = {
            "schema_version",
            "notice_id",
            "exchange_id",
            "notice_type",
            "source_url",
            "records",
        }
        if (
            not isinstance(data, dict)
            or set(data) != expected
            or data["schema_version"] != "1.0"
        ):
            raise ValueError("Unsupported structured notice envelope.")
        if (
            not isinstance(data["records"], list)
            or not data["records"]
            or len(data["records"]) > 10_000
        ):
            raise ValueError("Notice amendment count exceeds bounds.")
        retrieved = _instant(retrieved_at)
        for row in data["records"]:
            if not isinstance(row, dict):
                raise TypeError("Notice amendments must be structured records.")
            if row.get("notice_audit") is not None:
                raise ValueError(
                    "Notice audit is generated from source bytes and explicit review, not imported claims."
                )
            if row.get("verification_status") != "unverified":
                raise ValueError(
                    "Notice import accepts unverified records; source verification is a separate reviewed workflow."
                )
            row["recorded_at"] = retrieved.isoformat()
        records = load_reference_records(
            json.dumps({"schema_version": "1.0", "records": data["records"]}),
            max_bytes=max_bytes,
        )
        return ExchangeNotice(
            data["notice_id"],
            data["exchange_id"],
            ExchangeNoticeType(data["notice_type"]),
            data["source_url"],
            sha256(source_bytes).hexdigest(),
            retrieved,
            records,
        )


__all__ = (
    "ExchangeNotice",
    "ExchangeNoticeAdapter",
    "ExchangeNoticeType",
    "validate_amendment",
)
