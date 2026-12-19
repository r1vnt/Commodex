"""Canonical instrument, contract, leg, and external identifier utilities (Section 5).

Builds directly on :mod:`commodex.instruments.specifications.identifiers` to enforce
Commodex's five-level identity hierarchy (Commodity -> Product -> Instrument ->
Trade -> Position), separate economic equivalence from legal contract identity,
preserve identity across external ticker changes and amendments, and detect
collisions without ever using Python's built-in ``hash()`` as a persistent ID.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
import hashlib
import re
from typing import Any, Self
import uuid

from ...core.calendar.exchanges.identifiers import validate_identifier as _validate_segment
from ...core.conventions.types import EffectivePeriod
from ..specifications.exceptions import AmbiguousIdentifierError, IdentifierCollisionError
from ..specifications.identifiers import (
    CommodityId,
    ContractId,
    Identifier,
    IdentifierAlias,
    IdentifierRegistry,
    IdentifierScheme,
    InstrumentId,
    ProductId,
    SpecificationId,
    SpecificationVersion,
    _text,
    get_identifier_history,
    get_identifier_namespace,
    map_identifier,
    normalise_identifier,
    parse_identifier,
    register_alias,
    reverse_map_identifier,
    validate_identifier,
)
from .exceptions import InvalidInstrumentIdError, _chain_errors
from .types import InstrumentVersion, LegId

__all__ = (
    # Identity hierarchy & categories
    "IdentityLevel",
    "CommodityId",
    "ProductId",
    "InstrumentId",
    "ContractId",
    "LegId",
    "SpecificationId",
    "SpecificationVersion",
    "InstrumentVersion",
    "InstrumentRevisionId",
    # Reused Specifications external identifier infrastructure
    "IdentifierScheme",
    "Identifier",
    "IdentifierAlias",
    "IdentifierRegistry",
    "AmbiguousIdentifierError",
    "IdentifierCollisionError",
    "register_alias",
    "map_identifier",
    "reverse_map_identifier",
    "get_identifier_history",
    "get_identifier_namespace",
    # Structured result types
    "ParsedInstrumentId",
    "IdentifierComparison",
    # Section 5.3 required public functions
    "create_instrument_id",
    "create_contract_id",
    "create_leg_id",
    "create_revision_id",
    "parse_instrument_id",
    "normalise_instrument_id",
    "validate_instrument_id",
    "resolve_external_id",
    "resolve_canonical_id",
    "get_identifier_components",
    "get_product_identifier",
    "compare_identifiers",
    "detect_identifier_collision",
)

_SAFE_SEGMENT_RE = re.compile(r"[^A-Z0-9._-]+")
_COMMODEX_PREFIX = "COMMODEX"
_KIND_PRODUCT = "PROD"
_KIND_INSTRUMENT = "INST"
_KIND_CONTRACT = "CTR"
_KIND_LEG = "LEG"


class IdentityLevel(StrEnum):
    """Five-level commodity identity hierarchy plus bilateral contract and leg levels (Section 5.1)."""

    COMMODITY = "commodity"
    PRODUCT = "product"
    INSTRUMENT = "instrument"
    CONTRACT = "contract"
    LEG = "leg"
    TRADE = "trade"
    POSITION = "position"


class InstrumentRevisionId(str):
    """Validated identifier for a specific contractual revision of an instrument or contract."""

    __slots__ = ()

    def __new__(cls, value: str) -> Self:
        return super().__new__(cls, _text(value, "InstrumentRevisionId"))


@dataclass(frozen=True, slots=True, kw_only=True)
class ParsedInstrumentId:
    """Structured decomposition of a canonical or external instrument identifier."""

    raw: str
    canonical: str
    scheme: IdentifierScheme
    namespace: str | None = None
    kind: IdentityLevel | None = None
    product_code: str | None = None
    product_id: ProductId | None = None
    series_code: str | None = None
    contract_code: str | None = None
    leg_code: str | None = None
    venue_code: str | None = None
    segments: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "raw": self.raw,
            "canonical": self.canonical,
            "scheme": self.scheme.value,
            "namespace": self.namespace,
            "kind": self.kind.value if self.kind is not None else None,
            "product_code": self.product_code,
            "product_id": str(self.product_id) if self.product_id is not None else None,
            "series_code": self.series_code,
            "contract_code": self.contract_code,
            "leg_code": self.leg_code,
            "venue_code": self.venue_code,
            "segments": list(self.segments),
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class IdentifierComparison:
    """Structured identity comparison distinguishing canonical, product, and contract identity."""

    left: str
    right: str
    equal: bool
    same_canonical: bool
    same_product: bool
    same_instrument: bool
    same_contract: bool
    relationship: str


# ---------------------------------------------------------------------------
# Internal deterministic helpers (SHA-256 only; never Python built-in hash())
# ---------------------------------------------------------------------------


def _clean_segment(value: str, name: str) -> str:
    raw = _text(str(value), name).upper()
    cleaned = _SAFE_SEGMENT_RE.sub("_", raw).strip("_")
    if not cleaned:
        raise ValueError(f"{name} produced an empty canonical identifier segment")
    _validate_segment(cleaned)
    return cleaned


def _extract_product_code(product_id: ProductId | str) -> str:
    text = _text(str(product_id), "product_id").upper()
    if text.startswith(f"{_COMMODEX_PREFIX}:"):
        parts = text.split(":")
        if len(parts) >= 3 and parts[1] in {_KIND_PRODUCT, _KIND_INSTRUMENT, _KIND_CONTRACT}:
            return _clean_segment(parts[2], "product_id")
        if len(parts) >= 2:
            return _clean_segment(parts[1], "product_id")
    return _clean_segment(text, "product_id")


def _sha256_suffix(*parts: str, length: int = 12) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(p.encode("utf-8"))
        h.update(b"\x1f")
    return h.hexdigest()[:length].upper()


def _is_canonical_commodex(value: str) -> bool:
    return value.strip().upper().startswith(f"{_COMMODEX_PREFIX}:")


# ---------------------------------------------------------------------------
# Section 5.3 — Required public identifier functions
# ---------------------------------------------------------------------------


def create_instrument_id(
    product_id: ProductId | str,
    *,
    series: str | None = None,
    venue_id: str | None = None,
    qualifier: str | None = None,
    segments: Iterable[str] = (),
) -> InstrumentId:
    """Create a deterministic canonical :class:`InstrumentId` for a tradable series.

    Two trades in the same listed contract produce the identical ``InstrumentId``.
    Position direction and floating market prices are intentionally excluded from
    instrument identity.
    """
    if isinstance(segments, (str, bytes)):
        raise TypeError("segments must be an iterable of strings")
    prod_code = _extract_product_code(product_id)
    parts: list[str] = [_COMMODEX_PREFIX, _KIND_INSTRUMENT, prod_code]
    if venue_id is not None:
        parts.append(_clean_segment(venue_id, "venue_id"))
    if series is not None:
        parts.append(_clean_segment(series, "series"))
    if qualifier is not None:
        parts.append(_clean_segment(qualifier, "qualifier"))
    for seg in segments:
        parts.append(_clean_segment(seg, "segment"))
    return InstrumentId(":".join(parts))


def create_contract_id(
    *,
    product_id: ProductId | str | None = None,
    instrument_id: InstrumentId | str | None = None,
    agreement_key: str | None = None,
    counterparties: Iterable[str] = (),
    effective_date: date | None = None,
    replaces_contract_id: ContractId | str | None = None,
    unique: bool = False,
) -> ContractId:
    """Create a canonical :class:`ContractId` for a bilateral or OTC contractual instance.

    - Two independent OTC agreements with identical economic terms obtain distinct
      contract identities when given distinct ``agreement_key`` values or ``unique=True``.
    - A novation or replacement supplying ``replaces_contract_id`` produces a new
      distinct ``ContractId`` rather than reusing the superseded contract's ID.
    - Never uses Python's built-in ``hash()``; deterministic keys use SHA-256.
    """
    if product_id is None and instrument_id is None:
        raise ValueError("Supply at least one of product_id or instrument_id")
    if isinstance(counterparties, (str, bytes)):
        raise TypeError("counterparties must be an iterable of party identifiers")
    if effective_date is not None and type(effective_date) is not date:
        raise TypeError("effective_date must be an exact civil date")

    if product_id is not None:
        root = _extract_product_code(product_id)
    else:
        assert instrument_id is not None
        root = _extract_product_code(str(instrument_id))

    cps = tuple(sorted(_text(str(cp), "counterparty").upper() for cp in counterparties))
    prior = str(ContractId(replaces_contract_id)) if replaces_contract_id is not None else None

    if agreement_key is not None and not unique:
        key_seg = _clean_segment(agreement_key, "agreement_key")
        if prior is not None:
            # Ensure novation/replacement is deterministically distinct even if base key overlaps
            suffix = _sha256_suffix("NOVATION", root, key_seg, prior)
            candidate = ContractId(f"{_COMMODEX_PREFIX}:{_KIND_CONTRACT}:{root}:{key_seg}:NOV-{suffix}")
        else:
            candidate = ContractId(f"{_COMMODEX_PREFIX}:{_KIND_CONTRACT}:{root}:{key_seg}")
    elif unique or (agreement_key is None and not cps and effective_date is None):
        rand_hex = uuid.uuid4().hex[:12].upper()
        candidate = ContractId(f"{_COMMODEX_PREFIX}:{_KIND_CONTRACT}:{root}:OTC-{rand_hex}")
    else:
        digest_parts: list[str] = [root]
        if instrument_id is not None:
            digest_parts.append(str(instrument_id).upper())
        if cps:
            digest_parts.extend(cps)
        if effective_date is not None:
            digest_parts.append(effective_date.isoformat())
        if prior is not None:
            digest_parts.append(f"REPLACES:{prior}")
        suffix = _sha256_suffix(*digest_parts)
        candidate = ContractId(f"{_COMMODEX_PREFIX}:{_KIND_CONTRACT}:{root}:OTC-{suffix}")

    if prior is not None and str(candidate) == prior:
        raise ValueError("Replacement contract_id must differ from replaces_contract_id")
    return candidate


def create_leg_id(
    parent_id: InstrumentId | ContractId | str,
    leg_key: str,
    *,
    index: int | None = None,
) -> LegId:
    """Create a deterministic canonical :class:`LegId` scoped to a parent instrument or contract."""
    parent_text = _text(str(parent_id), "parent_id").upper()
    if parent_text.startswith(f"{_COMMODEX_PREFIX}:"):
        # Strip leading COMMODEX: so leg ID stays clean and canonical
        body_parts = parent_text.split(":")[1:]
        parent_norm = ":".join(_clean_segment(p, "parent segment") for p in body_parts)
    else:
        parent_norm = _clean_segment(parent_text, "parent_id")

    leg_seg = _clean_segment(leg_key, "leg_key")
    if index is not None:
        if isinstance(index, bool) or not isinstance(index, int) or index < 0:
            raise ValueError("index must be a non-negative integer")
        leg_seg = f"{leg_seg}_{index}"
    return LegId(f"{_COMMODEX_PREFIX}:{_KIND_LEG}:{parent_norm}:{leg_seg}")


def create_revision_id(
    target_id: InstrumentId | ContractId | str,
    revision: int | str,
) -> InstrumentRevisionId:
    """Create a revision identifier for an amendment without altering the underlying contract ID."""
    target_text = _text(str(target_id), "target_id").upper()
    if isinstance(revision, bool):
        raise TypeError("revision cannot be a bool")
    if isinstance(revision, int):
        if revision < 1:
            raise ValueError("Numeric revision must be >= 1")
        rev_seg = f"REV{revision}"
    else:
        rev_seg = _clean_segment(str(revision), "revision")
    return InstrumentRevisionId(f"{target_text}:{rev_seg}")


def parse_instrument_id(
    value: str | Identifier | InstrumentId | ContractId | LegId,
    *,
    scheme: IdentifierScheme | str | None = None,
    namespace: str | None = None,
) -> ParsedInstrumentId:
    """Parse a canonical ``COMMODEX:`` or qualified external instrument identifier into components."""
    raw = str(value)
    if isinstance(value, Identifier):
        ident = parse_identifier(value, scheme=scheme, namespace=namespace)
    elif scheme is not None:
        ident = parse_identifier(raw, scheme=scheme, namespace=namespace)
    elif _is_canonical_commodex(raw):
        ident = parse_identifier(raw, scheme=IdentifierScheme.COMMODEX)
    elif ":" in raw:
        ident = parse_identifier(raw, namespace=namespace)
    else:
        # Unqualified canonical-style string (e.g., internal ID): treat as INTERNAL if no scheme
        text = _text(raw, "identifier")
        return ParsedInstrumentId(
            raw=raw,
            canonical=text,
            scheme=IdentifierScheme.INTERNAL,
            namespace=namespace,
            kind=IdentityLevel.INSTRUMENT,
            segments=(text,),
        )

    if ident.scheme is not IdentifierScheme.COMMODEX:
        return ParsedInstrumentId(
            raw=raw,
            canonical=str(ident),
            scheme=ident.scheme,
            namespace=ident.namespace,
            kind=IdentityLevel.INSTRUMENT,
            segments=(ident.value,),
        )

    parts = tuple(ident.value.split(":"))
    # parts[0] == "COMMODEX"
    body = parts[1:]
    kind_tag = body[0] if body else ""

    if kind_tag == _KIND_PRODUCT and len(body) >= 2:
        prod_code = body[1]
        return ParsedInstrumentId(
            raw=raw,
            canonical=ident.value,
            scheme=IdentifierScheme.COMMODEX,
            namespace="COMMODEX",
            kind=IdentityLevel.PRODUCT,
            product_code=prod_code,
            product_id=ProductId(f"{_COMMODEX_PREFIX}:{_KIND_PRODUCT}:{prod_code}"),
            segments=body,
        )

    if kind_tag == _KIND_INSTRUMENT and len(body) >= 2:
        prod_code = body[1]
        series_code = body[-1] if len(body) >= 3 else None
        venue_code = body[2] if len(body) >= 4 else None
        return ParsedInstrumentId(
            raw=raw,
            canonical=ident.value,
            scheme=IdentifierScheme.COMMODEX,
            namespace="COMMODEX",
            kind=IdentityLevel.INSTRUMENT,
            product_code=prod_code,
            product_id=ProductId(f"{_COMMODEX_PREFIX}:{_KIND_PRODUCT}:{prod_code}"),
            series_code=series_code,
            venue_code=venue_code,
            segments=body,
        )

    if kind_tag == _KIND_CONTRACT and len(body) >= 2:
        prod_code = body[1]
        contract_code = ":".join(body[2:]) if len(body) >= 3 else None
        return ParsedInstrumentId(
            raw=raw,
            canonical=ident.value,
            scheme=IdentifierScheme.COMMODEX,
            namespace="COMMODEX",
            kind=IdentityLevel.CONTRACT,
            product_code=prod_code,
            product_id=ProductId(f"{_COMMODEX_PREFIX}:{_KIND_PRODUCT}:{prod_code}"),
            contract_code=contract_code,
            segments=body,
        )

    if kind_tag == _KIND_LEG and len(body) >= 3:
        # Format: COMMODEX:LEG:<PARENT_SEGMENTS...>:<LEG_CODE>
        leg_code = body[-1]
        parent_body = body[1:-1]
        prod_code = (
            parent_body[1]
            if len(parent_body) >= 2 and parent_body[0] in {_KIND_PRODUCT, _KIND_INSTRUMENT, _KIND_CONTRACT}
            else parent_body[0]
        )
        return ParsedInstrumentId(
            raw=raw,
            canonical=ident.value,
            scheme=IdentifierScheme.COMMODEX,
            namespace="COMMODEX",
            kind=IdentityLevel.LEG,
            product_code=prod_code,
            product_id=ProductId(f"{_COMMODEX_PREFIX}:{_KIND_PRODUCT}:{prod_code}"),
            leg_code=leg_code,
            segments=body,
        )

    # Generic COMMODEX:<SEG1>:<SEG2>...
    prod_code = body[0] if body else None
    series_code = body[1] if len(body) >= 2 else None
    return ParsedInstrumentId(
        raw=raw,
        canonical=ident.value,
        scheme=IdentifierScheme.COMMODEX,
        namespace="COMMODEX",
        kind=IdentityLevel.INSTRUMENT,
        product_code=prod_code,
        product_id=ProductId(f"{_COMMODEX_PREFIX}:{_KIND_PRODUCT}:{prod_code}") if prod_code else None,
        series_code=series_code,
        segments=body,
    )


def normalise_instrument_id(
    value: str | Identifier | InstrumentId | ContractId | LegId,
    *,
    scheme: IdentifierScheme | str | None = None,
    namespace: str | None = None,
) -> str:
    """Return the normalised string representation of an instrument or external identifier."""
    parsed = parse_instrument_id(value, scheme=scheme, namespace=namespace)
    if parsed.scheme is IdentifierScheme.COMMODEX:
        return parsed.canonical
    if scheme is not None or ":" in str(value) or isinstance(value, Identifier):
        return normalise_identifier(value, scheme=scheme, namespace=namespace)
    return parsed.canonical


@_chain_errors(InvalidInstrumentIdError)
def validate_instrument_id(
    value: str | Identifier | InstrumentId | ContractId | LegId,
    *,
    scheme: IdentifierScheme | str | None = None,
    namespace: str | None = None,
    allow_external: bool = False,
) -> bool:
    """Validate syntax and rules for an instrument identifier (rejects UTIs and control chars)."""
    text = _text(str(value), "instrument_id")
    if not text.isprintable():
        raise InvalidInstrumentIdError("Instrument identifiers cannot contain control characters")
    if text.upper().startswith("UTI:"):
        raise InvalidInstrumentIdError("A transaction UTI cannot identify an instrument")

    if scheme is not None or isinstance(value, Identifier):
        ident = parse_identifier(value, scheme=scheme, namespace=namespace)
        if ident.scheme is IdentifierScheme.UTI:
            raise InvalidInstrumentIdError("A transaction UTI cannot identify an instrument")
        if not allow_external and ident.scheme is not IdentifierScheme.COMMODEX:
            raise InvalidInstrumentIdError(
                f"External scheme {ident.scheme.name} requires allow_external=True for instrument ID validation"
            )
        validate_identifier(ident)
        return True

    if _is_canonical_commodex(text):
        validate_identifier(text, scheme=IdentifierScheme.COMMODEX)
        return True

    if ":" in text:
        ident = parse_identifier(text, namespace=namespace)
        if ident.scheme is IdentifierScheme.UTI:
            raise InvalidInstrumentIdError("A transaction UTI cannot identify an instrument")
        if not allow_external:
            raise InvalidInstrumentIdError(
                f"External scheme {ident.scheme.name} requires allow_external=True for instrument ID validation"
            )
        return True

    # Plain validated InstrumentId (no control chars, non-blank, not UTI)
    InstrumentId(text)
    return True


def resolve_external_id(
    canonical_id: InstrumentId | ProductId | str,
    *,
    registry: IdentifierRegistry,
    scheme: IdentifierScheme | str | None = None,
    namespace: str | None = None,
    effective_date: date | None = None,
) -> tuple[Identifier, ...]:
    """Resolve a canonical instrument/product ID to its active external identifier(s) as of ``effective_date``."""
    if not isinstance(registry, IdentifierRegistry):
        raise TypeError("registry must be an IdentifierRegistry")
    return registry.reverse_map_identifier(
        canonical_id,
        scheme=scheme,
        namespace=namespace,
        effective_date=effective_date,
    )


def resolve_canonical_id(
    value: str | Identifier | InstrumentId,
    *,
    registry: IdentifierRegistry | None = None,
    scheme: IdentifierScheme | str | None = None,
    namespace: str | None = None,
    effective_date: date | None = None,
) -> InstrumentId:
    """Resolve an external ticker/code/ISIN/FIGI or canonical ID to its permanent :class:`InstrumentId`.

    An external ticker change recorded in ``registry`` with non-overlapping effective
    periods continues resolving to the exact same canonical ``InstrumentId``.
    """
    if isinstance(value, str) and _is_canonical_commodex(value) and scheme is None:
        return InstrumentId(normalise_instrument_id(value))
    if isinstance(value, Identifier) and value.scheme is IdentifierScheme.COMMODEX:
        return InstrumentId(value.value)
    if registry is None:
        raise ValueError("registry is required to resolve an external identifier to a canonical InstrumentId")
    if not isinstance(registry, IdentifierRegistry):
        raise TypeError("registry must be an IdentifierRegistry")
    resolved = registry.resolve_identifier(
        value,
        scheme=scheme,
        namespace=namespace,
        effective_date=effective_date,
    )
    return InstrumentId(resolved)


def get_identifier_components(
    value: str | Identifier | InstrumentId | ContractId | LegId,
    *,
    scheme: IdentifierScheme | str | None = None,
    namespace: str | None = None,
) -> dict[str, Any]:
    """Return a plain dictionary describing all parsed components of an identifier."""
    return parse_instrument_id(value, scheme=scheme, namespace=namespace).to_dict()


def get_product_identifier(
    value: str | ParsedInstrumentId | InstrumentId | ContractId | LegId,
) -> ProductId:
    """Extract the canonical :class:`ProductId` associated with an instrument, contract, or leg ID."""
    parsed = value if isinstance(value, ParsedInstrumentId) else parse_instrument_id(value)
    if parsed.product_id is not None:
        return parsed.product_id
    raise ValueError(f"Cannot derive a ProductId from identifier {parsed.raw!r}")


def compare_identifiers(
    left: str | Identifier | InstrumentId | ContractId | LegId,
    right: str | Identifier | InstrumentId | ContractId | LegId,
    *,
    registry: IdentifierRegistry | None = None,
    effective_date: date | None = None,
) -> IdentifierComparison:
    """Compare two identifiers across canonical, product, instrument, and contract levels."""
    p_left = parse_instrument_id(left)
    p_right = parse_instrument_id(right)

    canon_left = p_left.canonical
    canon_right = p_right.canonical
    if registry is not None:
        if p_left.scheme not in (IdentifierScheme.COMMODEX, IdentifierScheme.INTERNAL):
            try:
                canon_left = str(resolve_canonical_id(left, registry=registry, effective_date=effective_date))
                p_left = parse_instrument_id(canon_left)
            except (LookupError, ValueError, AmbiguousIdentifierError):
                pass
        if p_right.scheme not in (IdentifierScheme.COMMODEX, IdentifierScheme.INTERNAL):
            try:
                canon_right = str(resolve_canonical_id(right, registry=registry, effective_date=effective_date))
                p_right = parse_instrument_id(canon_right)
            except (LookupError, ValueError, AmbiguousIdentifierError):
                pass

    same_canon = canon_left == canon_right
    same_prod = (
        p_left.product_id is not None
        and p_right.product_id is not None
        and p_left.product_id == p_right.product_id
    )
    same_inst = same_canon and p_left.kind is IdentityLevel.INSTRUMENT and p_right.kind is IdentityLevel.INSTRUMENT
    same_ctr = same_canon and p_left.kind is IdentityLevel.CONTRACT and p_right.kind is IdentityLevel.CONTRACT

    if same_canon:
        relationship = "identical"
    elif p_left.kind is IdentityLevel.CONTRACT and p_right.kind is IdentityLevel.CONTRACT and same_prod:
        relationship = "distinct_contracts_same_product"
    elif same_prod:
        relationship = "same_product_different_series"
    else:
        relationship = "unrelated"

    return IdentifierComparison(
        left=canon_left,
        right=canon_right,
        equal=same_canon,
        same_canonical=same_canon,
        same_product=same_prod,
        same_instrument=same_inst,
        same_contract=same_ctr,
        relationship=relationship,
    )


def detect_identifier_collision(
    alias_or_id: str | Identifier,
    canonical_id: InstrumentId | ProductId | str,
    *,
    registry: IdentifierRegistry | None = None,
    existing_bindings: Mapping[str, str] | None = None,
    scheme: IdentifierScheme | str | None = None,
    namespace: str | None = None,
    effective_period: EffectivePeriod = EffectivePeriod(),
) -> bool:
    """Detect whether binding ``alias_or_id`` to ``canonical_id`` collides with an existing assignment."""
    if registry is not None:
        if not isinstance(registry, IdentifierRegistry):
            raise TypeError("registry must be an IdentifierRegistry")
        return registry.detect_identifier_collision(
            alias_or_id,
            canonical_id,
            scheme=scheme,
            namespace=namespace,
            effective_period=effective_period,
        )
    if existing_bindings is not None:
        norm_key = normalise_instrument_id(alias_or_id, scheme=scheme, namespace=namespace)
        target = normalise_instrument_id(str(canonical_id))
        prior = existing_bindings.get(norm_key)
        if prior is None:
            return False
        return normalise_instrument_id(prior) != target
    raise ValueError("Supply either registry or existing_bindings to detect identifier collisions")
