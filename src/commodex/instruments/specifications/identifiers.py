"""Permanent product and instrument identities, dated aliases and transaction links."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date
from enum import StrEnum
from threading import RLock
from typing import Self

from ...core.calendar.exchanges.identifiers import validate_identifier as validate_segment, validate_mic
from ...core.calendar.prompt_codes import parse_month_code
from ...core.conventions.types import EffectivePeriod
from .exceptions import AmbiguousIdentifierError, IdentifierCollisionError


def _text(value: str, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    if not value.strip():
        raise ValueError(f"{name} cannot be blank")
    return value.strip()


class _Identifier(str):
    __slots__ = ()

    def __new__(cls, value: str) -> Self:
        if isinstance(value, _Identifier) and not isinstance(value, cls):
            raise TypeError(f"Expected {cls.__name__}, got {type(value).__name__}")
        text = _text(value, cls.__name__)
        if cls in (ProductId, InstrumentId):
            if text.upper().startswith("UTI:"):
                raise ValueError("A transaction UTI cannot identify a product or instrument")
            if text.upper().startswith("COMMODEX:"):
                text = _normalise(text, IdentifierScheme.COMMODEX)
        return super().__new__(cls, text)


class SpecificationId(_Identifier):
    __slots__ = ()


class ProductId(_Identifier):
    __slots__ = ()


class InstrumentId(_Identifier):
    __slots__ = ()


class CommodityId(_Identifier):
    __slots__ = ()


class ContractId(_Identifier):
    __slots__ = ()


class GradeId(_Identifier):
    __slots__ = ()


class LocationId(_Identifier):
    __slots__ = ()


class VenueId(_Identifier):
    __slots__ = ()


class SpecificationVersion(_Identifier):
    __slots__ = ()


class IdentifierScheme(StrEnum):
    COMMODEX = "commodex"
    EXCHANGE_PRODUCT_CODE = "exchange_product_code"
    EXCHANGE_CONTRACT_CODE = "exchange_contract_code"
    MIC = "mic"
    ISIN = "isin"
    FIGI = "figi"
    CFI = "cfi"
    UPI = "upi"
    UTI = "uti"
    BLOOMBERG_TICKER = "bloomberg_ticker"
    RIC = "ric"
    BROKER_SYMBOL = "broker_symbol"
    CLEARING_CODE = "clearing_code"
    INTERNAL = "internal"
    BENCHMARK = "benchmark"
    CUSTOM = "custom"


_SCOPED = {
    IdentifierScheme.EXCHANGE_PRODUCT_CODE, IdentifierScheme.EXCHANGE_CONTRACT_CODE,
    IdentifierScheme.BROKER_SYMBOL, IdentifierScheme.CLEARING_CODE,
    IdentifierScheme.INTERNAL, IdentifierScheme.BENCHMARK, IdentifierScheme.CUSTOM,
}
_ATTRIBUTES = {IdentifierScheme.MIC, IdentifierScheme.CFI}
_PATTERNS = {
    IdentifierScheme.CFI: r"[A-Z]{6}",
    IdentifierScheme.UPI: r"QZ[A-Z0-9]{10}",
    IdentifierScheme.UTI: r"[A-Z0-9]{18}[0-9]{2}[A-Z0-9]{1,32}",
}


# AmbiguousIdentifierError and IdentifierCollisionError are imported from .exceptions


def _scheme(value: str) -> IdentifierScheme:
    return IdentifierScheme(_text(value, "scheme").lower())


def _normalise(value: str, scheme: IdentifierScheme) -> str:
    value = _text(value, "identifier")
    if not value.isprintable():
        raise ValueError("Identifiers cannot contain control characters")
    if scheme == IdentifierScheme.COMMODEX:
        parts = value.upper().split(":")
        if parts[0] != "COMMODEX" or len(parts) < 2:
            raise ValueError("Canonical IDs must start with COMMODEX:")
        for part in parts[1:]:
            validate_segment(part)
        return ":".join(parts)
    if scheme == IdentifierScheme.MIC:
        return validate_mic(value.upper())
    if scheme == IdentifierScheme.ISIN:
        from ...core.units.identifiers import validate_isin

        return validate_isin(value)
    if scheme == IdentifierScheme.FIGI:
        from ...core.units.identifiers import validate_figi

        return validate_figi(value)
    if scheme in _PATTERNS:
        value = value.upper()
        if not re.fullmatch(_PATTERNS[scheme], value):
            raise ValueError(f"Invalid {scheme.name} syntax")
    # Case, punctuation and embedded spaces can distinguish vendor symbols.
    return value


@dataclass(frozen=True, slots=True)
class Identifier:
    """A qualified symbol. A scoped symbol without a namespace is a search key."""

    scheme: IdentifierScheme
    value: str
    namespace: str | None = None

    def __post_init__(self):
        scheme = _scheme(self.scheme)
        object.__setattr__(self, "scheme", scheme)
        object.__setattr__(self, "value", _normalise(self.value, scheme))
        if self.namespace is not None:
            namespace = _text(self.namespace, "namespace")
            if scheme not in _SCOPED or ":" in namespace or not namespace.isprintable():
                raise ValueError("Invalid namespace for identifier scheme")
            object.__setattr__(self, "namespace", namespace)
        elif scheme in _SCOPED and ":" in self.value:
            raise ValueError("Supply a namespace for a scoped value containing ':'")

    def __str__(self):
        if self.scheme == IdentifierScheme.COMMODEX:
            return self.value
        prefix = self.scheme.name
        if self.namespace is not None:
            prefix += ":" + self.namespace
        return f"{prefix}:{self.value}"

    def contract_month(self, *, product_code: str, **options):
        """Interpret a monthly contract suffix under Calendar's year and profile rules."""
        if self.scheme != IdentifierScheme.EXCHANGE_CONTRACT_CODE:
            raise ValueError("Expected an exchange contract code")
        root = _text(product_code, "product_code")
        if not self.value.startswith(root) or self.value == root:
            raise ValueError("Contract code requires the supplied product prefix and a prompt")
        return parse_month_code(self.value[len(root):], **options)


def parse_identifier(
    value: str | Identifier, scheme: IdentifierScheme | str | None = None, *,
    namespace: str | None = None,
) -> Identifier:
    """Parse SCHEME:value, SCHEME:namespace:value or a raw value with explicit scheme."""
    if isinstance(value, Identifier):
        if scheme is not None and _scheme(scheme) != value.scheme:
            raise ValueError("Conflicting schemes")
        if namespace is not None and value.namespace not in (None, namespace):
            raise ValueError("Conflicting namespaces")
        return value if namespace is None else Identifier(value.scheme, value.value, namespace)
    text = _text(value, "identifier")
    if scheme is None:
        prefix, sep, body = text.partition(":")
        if not sep:
            raise ValueError("Supply an explicit scheme for an unqualified identifier")
        scheme = _scheme(prefix)
        if scheme != IdentifierScheme.COMMODEX:
            text = body
            if scheme in _SCOPED and ":" in body:
                scope, text = body.split(":", 1)
                if namespace is not None and namespace != scope:
                    raise ValueError("Conflicting namespaces")
                namespace = scope
    return Identifier(_scheme(scheme), text, namespace)


def normalise_identifier(value, scheme=None, *, namespace=None) -> str:
    """Return the normalised symbol, retaining the prefix for permanent IDs."""
    return parse_identifier(value, scheme, namespace=namespace).value


def validate_identifier(value, scheme=None, *, namespace=None) -> bool:
    """Raise for malformed syntax. No external allocation or ownership is inferred."""
    parse_identifier(value, scheme, namespace=namespace)
    return True


def get_identifier_namespace(value, scheme=None, *, namespace=None) -> str:
    identifier = parse_identifier(value, scheme, namespace=namespace)
    return identifier.namespace or identifier.scheme.name


def _canonical(value):
    if isinstance(value, _Identifier) and not isinstance(value, (ProductId, InstrumentId)):
        raise TypeError("Expected a product or instrument ID")
    identifier = parse_identifier(value)
    if identifier.scheme != IdentifierScheme.COMMODEX:
        raise ValueError("Expected a permanent COMMODEX identifier")
    if isinstance(value, (ProductId, InstrumentId)):
        return type(value)(identifier.value)
    return identifier.value


@dataclass(frozen=True, slots=True)
class IdentifierAlias:
    identifier: Identifier
    canonical_id: str
    effective_period: EffectivePeriod = EffectivePeriod()

    def __post_init__(self):
        symbol = parse_identifier(self.identifier)
        if symbol.scheme in (IdentifierScheme.COMMODEX, IdentifierScheme.UTI):
            raise ValueError("Permanent IDs and transaction UTIs cannot be aliases")
        if symbol.scheme in _SCOPED and symbol.namespace is None:
            raise ValueError(f"{symbol.scheme.name} registration requires a namespace")
        if not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("Expected an EffectivePeriod")
        canonical = _canonical(self.canonical_id)
        if isinstance(canonical, ProductId) and symbol.scheme == IdentifierScheme.EXCHANGE_CONTRACT_CODE:
            raise ValueError("An exchange contract code requires an instrument")
        if isinstance(canonical, InstrumentId) and symbol.scheme in (
            IdentifierScheme.EXCHANGE_PRODUCT_CODE, IdentifierScheme.UPI
        ):
            raise ValueError("A product code requires a product")
        object.__setattr__(self, "identifier", symbol)
        object.__setattr__(self, "canonical_id", canonical)


def _matches(query, symbol):
    return (query.scheme == symbol.scheme and query.value == symbol.value
            and query.namespace in (None, symbol.namespace))


def _unique(values):
    matches = set(values)
    if not matches:
        raise LookupError("No matching identifier")
    if len(matches) != 1:
        raise AmbiguousIdentifierError("Multiple matches. Specify a namespace or effective date")
    return matches.pop()


def _overlap(left, right):
    return not (
        left.end is not None and right.start is not None and left.end <= right.start
        or right.end is not None and left.start is not None and right.end <= left.start
    )


class IdentifierRegistry:
    """Independent symbol history. Undated queries consider all assignments.

    MIC and CFI are nonunique attributes available through reverse lookup.
    UTIs are kept exclusively in the transaction relationship table.
    """

    def __init__(self):
        self._lock = RLock()
        self._history: list[IdentifierAlias] = []
        self._transactions: dict[str, set[InstrumentId]] = {}

    def detect_identifier_collision(
        self, alias, canonical_id, *, scheme=None, namespace=None, effective_period=EffectivePeriod(),
    ) -> bool:
        candidate = IdentifierAlias(
            parse_identifier(alias, scheme, namespace=namespace), canonical_id, effective_period
        )
        with self._lock:
            return self._collides(candidate)

    def _collides(self, candidate):
        if candidate.identifier.scheme in _ATTRIBUTES:
            return False
        return any(
            row.identifier == candidate.identifier and row.canonical_id != candidate.canonical_id
            and _overlap(row.effective_period, candidate.effective_period)
            for row in self._history
        )

    def register_alias(
        self, alias, canonical_id, *, scheme=None, namespace=None,
        effective_period=EffectivePeriod(), allow_ambiguous=False,
    ) -> IdentifierAlias:
        """Bind a qualified alias to a permanent ID for the half-open effective period."""
        row = IdentifierAlias(
            parse_identifier(alias, scheme, namespace=namespace), canonical_id, effective_period
        )
        with self._lock:
            if row in self._history:
                raise ValueError("Duplicate identifier assignment")
            if not allow_ambiguous and self._collides(row):
                raise IdentifierCollisionError(f"Conflicting assignment for {row.identifier}")
            self._history.append(row)
        return row

    def retire_alias(self, assignment: IdentifierAlias, *, end: date) -> IdentifierAlias:
        """Close a specific open assignment at its first inactive civil date."""
        if not isinstance(assignment, IdentifierAlias):
            raise TypeError("Expected a registered IdentifierAlias")
        if type(end) is not date or assignment.effective_period.end is not None:
            raise ValueError("Supply an open assignment and a civil end date")
        closed = replace(assignment, effective_period=EffectivePeriod(assignment.effective_period.start, end))
        with self._lock:
            if assignment not in self._history:
                raise LookupError("No matching open assignment")
            if closed in self._history:
                raise ValueError("Duplicate identifier assignment")
            self._history[self._history.index(assignment)] = closed
        return closed

    def get_identifier_history(self, value, *, scheme=None, namespace=None) -> tuple[IdentifierAlias, ...]:
        """All assignments of a symbol or all historical aliases of a permanent ID."""
        query = parse_identifier(value, scheme, namespace=namespace)
        if query.scheme == IdentifierScheme.UTI:
            raise ValueError("Use instruments_for_transaction for UTIs")
        with self._lock:
            if query.scheme == IdentifierScheme.COMMODEX:
                rows = [row for row in self._history if row.canonical_id == query.value]
            else:
                rows = [row for row in self._history if _matches(query, row.identifier)]
        return tuple(sorted(rows, key=lambda row: (
            row.effective_period.start or date.min, row.effective_period.end or date.max,
            str(row.identifier), row.canonical_id,
        )))

    def resolve_identifier(self, value, *, scheme=None, namespace=None, effective_date=None) -> str:
        query = parse_identifier(value, scheme, namespace=namespace)
        if query.scheme == IdentifierScheme.COMMODEX:
            return _canonical(value)
        if query.scheme in _ATTRIBUTES or query.scheme == IdentifierScheme.UTI:
            raise ValueError(f"{query.scheme.name} is not a product or instrument identity")
        return _unique(
            row.canonical_id for row in self.get_identifier_history(query)
            if effective_date is None or row.effective_period.contains(effective_date)
        )

    resolve_alias = resolve_identifier

    def reverse_map_identifier(
        self, canonical_id, scheme=None, *, namespace=None, effective_date=None,
    ) -> tuple[Identifier, ...]:
        """Return all distinct identifiers matching the target scheme and namespace."""
        canonical = _canonical(canonical_id)
        target = None if scheme is None else _scheme(scheme)
        if target == IdentifierScheme.UTI:
            raise ValueError("Transaction UTIs cannot be instrument aliases")
        return tuple(dict.fromkeys(
            row.identifier for row in self.get_identifier_history(canonical)
            if target in (None, row.identifier.scheme)
            and namespace in (None, row.identifier.namespace)
            and (effective_date is None or row.effective_period.contains(effective_date))
        ))

    def map_identifier(
        self, value, target_scheme, *, scheme=None, namespace=None,
        target_namespace=None, effective_date=None,
    ) -> Identifier:
        """Crosswalk through a unique permanent ID using one business date."""
        with self._lock:
            canonical = self.resolve_identifier(
                value, scheme=scheme, namespace=namespace, effective_date=effective_date
            )
            if _scheme(target_scheme) == IdentifierScheme.COMMODEX:
                return parse_identifier(canonical)
            return _unique(self.reverse_map_identifier(
                canonical, target_scheme, namespace=target_namespace, effective_date=effective_date
            ))

    def link_transaction(self, uti: Identifier | str, instrument_id: InstrumentId | str) -> None:
        """Record a transaction leg without adding any reusable symbol assignment."""
        if isinstance(instrument_id, ProductId):
            raise TypeError("A transaction leg requires an instrument")
        instrument = InstrumentId(_canonical(instrument_id))
        key = _transaction_key(uti)
        with self._lock:
            self._transactions.setdefault(key, set()).add(instrument)

    def instruments_for_transaction(self, uti: Identifier | str) -> tuple[InstrumentId, ...]:
        with self._lock:
            return tuple(sorted(self._transactions.get(_transaction_key(uti), ())))


def _transaction_key(uti):
    if isinstance(uti, str) and uti.upper().startswith("UTI:"):
        uti = parse_identifier(uti)
    return normalise_identifier(uti, IdentifierScheme.UTI)


def register_alias(*args, registry: IdentifierRegistry, **kwargs):
    return registry.register_alias(*args, **kwargs)


def resolve_alias(*args, registry: IdentifierRegistry, **kwargs):
    return registry.resolve_alias(*args, **kwargs)


def resolve_identifier(*args, registry: IdentifierRegistry, **kwargs):
    return registry.resolve_identifier(*args, **kwargs)


def map_identifier(*args, registry: IdentifierRegistry, **kwargs):
    return registry.map_identifier(*args, **kwargs)


def reverse_map_identifier(*args, registry: IdentifierRegistry, **kwargs):
    return registry.reverse_map_identifier(*args, **kwargs)


def get_identifier_history(*args, registry: IdentifierRegistry, **kwargs):
    return registry.get_identifier_history(*args, **kwargs)


def detect_identifier_collision(*args, registry: IdentifierRegistry, **kwargs):
    return registry.detect_identifier_collision(*args, **kwargs)
