"""Offline structured notice import with byte hashes and explicit human review.

This adapter accepts the documented JSON envelope only. It does not scrape,
execute expressions, import objects, infer rules from prose, or promote source
verification. Review authorises ledger ingestion; it does not certify authority.
Unknown formats and unsupported amendment fields fail explicitly.
"""

import json
import re
from dataclasses import dataclass, fields, replace
from datetime import date, time
from enum import Enum
from hashlib import sha256
from math import isfinite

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

# Module-level constants, so freeze them: accidental mutation becomes impossible.
_SCHEMA = {
    key: (category, basis, frozenset(required), frozenset(allowed))
    for key, (category, basis, required, allowed) in _SCHEMA.items()
}

# Fail at import, not at first use, if the enum and the schema ever drift apart
# (a new notice type without a schema entry, or a typo in a key).
if set(_SCHEMA) != {member.value for member in ExchangeNoticeType}:
    raise RuntimeError("_SCHEMA must define exactly one entry per ExchangeNoticeType.")

_ALLOWED_TARGETS = frozenset(
    {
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
)

_FLAG_FIELDS = frozenset(("is_business_day", "closed"))  # Payload keys that must be real bools.
_DATE_TARGETS = ("date", "session_date")  # Target keys holding an ISO date that must sit inside the validity window.
_DELIVERY_START = "delivery_start"
_DELIVERY_END = "delivery_end"


def validate_amendment(record, notice_type, exchange_id):
    # Normalise once: raises ValueError for an unknown type, and gives one canonical
    # enum member to compare against below, whether callers pass the member or its raw value.
    ntype = ExchangeNoticeType(notice_type)
    category, basis, required_targets, allowed_fields = _SCHEMA[ntype.value]
    if not isinstance(record, ReferenceRecord) or record.role != "override":
        raise ValueError("Notices contain target-specific override records, never implicit base rules.")
    if record.category != category or record.version_basis != basis:
        raise ValueError("Amendment category/applicability disagrees with notice type.")

    targets = record.targets  # Bound once; used several times below.
    payload = record.payload
    # keys() views support set comparison directly, so no temporary sets are built.
    if not required_targets <= targets.keys() or not targets.keys() <= _ALLOWED_TARGETS:
        raise ValueError("Amendment needs its declared target-specific identities.")
    if targets.get("exchange_id") != exchange_id:
        raise ValueError("Each amendment must explicitly target its notice exchange.")
    if not payload or not payload.keys() <= allowed_fields:
        raise ValueError("Unsupported amendment fields for this notice type.")

    # Decided once instead of on every "status" key.
    expected_status = "active" if ntype is ExchangeNoticeType.PRODUCT_LAUNCH else "delisted"
    for key, value in payload.items():
        if key in _FLAG_FIELDS:  # frozenset lookup instead of a tuple scan.
            if type(value) is not bool:
                raise TypeError("Closure and business-day flags must be Boolean.")
        elif key.endswith("_offset"):
            if type(value) is not int:
                raise TypeError("Session day offsets must be integers.")
        elif key.endswith("_local"):
            if time.fromisoformat(value).tzinfo is not None:
                raise ValueError("Session clocks must be timezone-naive.")
        elif key == "status":
            if value != expected_status:
                raise ValueError("Product status disagrees with notice type.")
        else:
            date.fromisoformat(value)  # Anything else allowed is an ISO date; raises if malformed.

    # The target date must fall inside the half-open validity window [valid_from, valid_to).
    for key in _DATE_TARGETS:
        if key in targets:
            day = date.fromisoformat(targets[key])
            valid_to = record.valid_to
            if day < record.valid_from or (valid_to is not None and day >= valid_to):
                raise ValueError("Notice target date is outside amendment validity.")

    # .get so a payload without "closed" fails with the intended ValueError, not a KeyError.
    if ntype is ExchangeNoticeType.EMERGENCY_CLOSURE and payload.get("closed") is not True:
        raise ValueError("Emergency closure must close the session.")

    if _DELIVERY_START in payload and _DELIVERY_END in payload:
        # Compare parsed dates, not the raw strings. On Python 3.11+ fromisoformat accepts
        # non-canonical forms (e.g. "20240105"), which don't sort correctly as text.
        if date.fromisoformat(payload[_DELIVERY_START]) >= date.fromisoformat(payload[_DELIVERY_END]):
            raise ValueError("Delivery amendment must have a nonempty half-open window.")
    return record


_SHA256 = re.compile(r"[0-9a-f]{64}")  # Lowercase hex SHA-256 digest, compiled once.


def _blank(value):
    # True for anything that isn't a nonempty, non-whitespace exact str.
    # "not value or value.isspace()" is equivalent to "not value.strip()"
    # without allocating a stripped copy.
    return type(value) is not str or not value or value.isspace()


def _checked_review(reviewed_by, reviewed_at, retrieved_at):
    """Validate a reviewer/timestamp pair and return (reviewed_by, reviewed_at as an instant).

    Shared by __post_init__ and review() so the two can't drift apart.
    """
    if (reviewed_by is None) != (reviewed_at is None):
        raise ValueError("Review requires both a reviewer and timestamp.")
    if reviewed_by is None:  # Not reviewed: nothing more to check.
        return None, None
    if _blank(reviewed_by):
        raise ValueError("Reviewer identity must be nonempty.")
    reviewed_at = _instant(reviewed_at)
    if reviewed_at < retrieved_at:
        raise ValueError("Review cannot precede retrieval.")
    return reviewed_by, reviewed_at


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
        # Direct checks instead of any(...) over a generator, which costs more than the checks themselves.
        if _blank(self.notice_id) or _blank(self.exchange_id):
            raise ValueError("Notice and exchange identities must be nonempty strings.")
        if self.source_url is not None and _blank(self.source_url):
            raise ValueError("Notice source URL must be nonempty text or unknown.")

        # One C-speed regex match replaces the length check plus a Python-level loop over 64 characters.
        digest = self.document_hash
        if type(digest) is not str or _SHA256.fullmatch(digest) is None:
            raise ValueError("Source bytes require a lowercase SHA-256 hash.")

        # Normalise each field, and only write back when it actually changed. Every
        # object.__setattr__ call costs something, and replace() re-enters here with
        # values that are already normalised.
        notice_type = ExchangeNoticeType(self.notice_type)  # Returns the same member fast if it already is one.
        if notice_type is not self.notice_type:
            object.__setattr__(self, "notice_type", notice_type)
        retrieved_at = _instant(self.retrieved_at)
        if retrieved_at is not self.retrieved_at:
            object.__setattr__(self, "retrieved_at", retrieved_at)
        amendments = self.amendments
        if type(amendments) is not tuple:
            amendments = tuple(amendments)
            object.__setattr__(self, "amendments", amendments)
        if not amendments:
            raise ValueError("A notice needs at least one supported amendment.")

        # Uses the local, already-normalised values rather than re-reading self.* each pass.
        for record in amendments:
            validate_amendment(record, notice_type, self.exchange_id)
            if record.recorded_at != retrieved_at:
                raise ValueError("Notice ingestion time must equal retrieval time.")

        # The reviewer is returned unchanged, so only the normalised timestamp needs writing back.
        _, reviewed_at = _checked_review(self.reviewed_by, self.reviewed_at, retrieved_at)
        if reviewed_at is not self.reviewed_at:
            object.__setattr__(self, "reviewed_at", reviewed_at)

    def review(self, reviewer, *, reviewed_at):
        # Only the review fields change, and the amendments were fully validated when
        # this immutable notice was built. So validate just the new review and copy
        # the rest, instead of replace(), which re-runs __post_init__ and re-validates
        # every amendment.
        reviewer, reviewed_at = _checked_review(reviewer, reviewed_at, self.retrieved_at)
        new = object.__new__(type(self))
        for name in _UNCHANGED_BY_REVIEW:
            object.__setattr__(new, name, getattr(self, name))
        object.__setattr__(new, "reviewed_by", reviewer)
        object.__setattr__(new, "reviewed_at", reviewed_at)
        return new

    def apply(self, ledger):
        if self.reviewed_by is None:
            raise ValueError("Notice requires explicit review before ledger ingestion.")
        if not isinstance(ledger, ReferenceLedger):
            raise TypeError("Expected ReferenceLedger.")
        # Everything shared by every record's audit is read once, outside the loop.
        notice_id = self.notice_id
        exchange_id = self.exchange_id
        notice_type = self.notice_type.value
        document_hash = self.document_hash
        notice_url = self.source_url
        retrieved_at = self.retrieved_at
        reviewed_by = self.reviewed_by
        reviewed_at = self.reviewed_at
        records = tuple(
            replace(
                record,
                recorded_at=reviewed_at,  # Ledger ingestion time is the review time.
                notice_audit=NoticeAudit(
                    notice_id=notice_id,
                    exchange_id=exchange_id,
                    notice_type=notice_type,
                    source_document_hash=document_hash,
                    notice_source_url=notice_url,
                    record_source_url=record.source.url,  # The only per-record audit field.
                    retrieved_at=retrieved_at,
                    reviewed_by=reviewed_by,
                    reviewed_at=reviewed_at,
                ),
            )
            for record in self.amendments
        )
        return ledger.append(*records)


# Every field except the two that review() sets. Derived from the dataclass so it
# can't drift if fields are added later.
_UNCHANGED_BY_REVIEW = tuple(
    f.name for f in fields(ExchangeNotice) if f.name not in ("reviewed_by", "reviewed_at")
)

_ENVELOPE_KEYS = frozenset(
    (
        "schema_version",
        "notice_id",
        "exchange_id",
        "notice_type",
        "source_url",
        "records",
    )
)  # Built once instead of on every parse.
_MAX_RECORDS = 10_000


def _unique(pairs):
    # dict(pairs) runs in C. If any key repeated, the dict is shorter than the
    # pair list, so one length comparison replaces a Python-level loop per object.
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate notice JSON key.")
    return result


def _reject(value):
    # Called by the decoder for the literals NaN, Infinity and -Infinity.
    raise ValueError("Nonfinite notice numeric data is forbidden.")


def _finite_float(text):
    # parse_constant never sees numbers like 1e999, which float() turns into inf,
    # so finite-ness has to be checked on the float path too. Only float tokens pay for this.
    value = float(text)
    if not isfinite(value):
        raise ValueError("Nonfinite notice numeric data is forbidden.")
    return value


# Built once. json.loads with custom hooks would construct a new decoder (and
# scanner) on every call.
_DECODER = json.JSONDecoder(
    object_pairs_hook=_unique,
    parse_constant=_reject,
    parse_float=_finite_float,
)


class ExchangeNoticeAdapter:
    """Parse bounded UTF-8 JSON bytes without runtime network access.

    Envelope: schema_version='1.0', notice_id, exchange_id, notice_type,
    source_url, records (the ReferenceRecord JSON schema). recorded_at is set
    from the supplied acquisition time; publication metadata remains untouched.
    """

    def parse(self, source_bytes, *, retrieved_at, max_bytes=2_000_000):
        if type(source_bytes) is not bytes or len(source_bytes) > max_bytes:
            raise ValueError("Notice input must be bounded source bytes.")

        # Cheap argument check first, so a bad timestamp fails before up to
        # max_bytes of JSON is parsed.
        retrieved = _instant(retrieved_at)

        try:
            # Explicit UTF-8 decode (not json.loads on bytes) so UTF-16/32 input is rejected.
            data = _DECODER.decode(source_bytes.decode("utf-8"))
        except (UnicodeDecodeError, RecursionError) as exc:
            raise ValueError(
                "Notice must contain bounded UTF-8 structured JSON."
            ) from exc

        # keys() views compare directly with a set, so no temporary set(data) is built.
        if (
            not isinstance(data, dict)
            or data.keys() != _ENVELOPE_KEYS
            or data["schema_version"] != "1.0"
        ):
            raise ValueError("Unsupported structured notice envelope.")

        rows = data["records"]  # Bound once; used several times below.
        if not isinstance(rows, list) or not rows or len(rows) > _MAX_RECORDS:
            raise ValueError("Notice amendment count exceeds bounds.")

        recorded_at = retrieved.isoformat()  # Same string for every row, so computed once, not per row.
        for row in rows:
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
            row["recorded_at"] = recorded_at

        # Compact separators shrink the re-serialised text, which also keeps it further
        # from the max_bytes limit that load_reference_records enforces on it.
        records = load_reference_records(
            json.dumps(
                {"schema_version": "1.0", "records": rows}, separators=(",", ":")
            ),
            max_bytes=max_bytes,
        )
        return ExchangeNotice(
            data["notice_id"],
            data["exchange_id"],
            ExchangeNoticeType(data["notice_type"]),
            data["source_url"],
            sha256(source_bytes).hexdigest(),  # Hash of the original bytes, not the re-serialised text.
            retrieved,
            records,
        )


__all__ = (
    "ExchangeNotice",
    "ExchangeNoticeAdapter",
    "ExchangeNoticeType",
    "validate_amendment",
)