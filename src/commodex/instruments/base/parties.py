"""Contractual party roles, relationship validation, and opaque reference resolution (Section 12).

Supports the full set of commodity-market party roles beyond buyer/seller
(swap payers, option holder/writer, supplier/offtaker, shipper/carrier,
storage operator, capacity holder, clearing member, central counterparty,
agent, guarantor, financing roles) while strictly forbidding sensitive
counterparty records, banking credentials, or KYC PII inside instrument
definitions.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

from ..specifications.identifiers import _text
from .base import BaseInstrument
from .context import InstrumentContext
from .contract import InstrumentContract
from .enums import ValidationSeverity
from .types import (
    InstrumentTerms,
    InstrumentValidationIssue,
    InstrumentValidationResult,
    PartyReference,
)

__all__ = (
    # Section 12.1 party roles & sensitive-field guard
    "PartyRole",
    "FORBIDDEN_PARTY_FIELDS",
    "PartyRelationship",
    "CounterpartyResolverProtocol",
    "ResolvedCounterparty",
    # Section 12.2 required public functions
    "get_party",
    "get_parties",
    "get_party_by_role",
    "get_roles_for_party",
    "validate_party_roles",
    "validate_party_relationships",
    "resolve_counterparty_reference",
)


class PartyRole(StrEnum):
    """Standard commodity contractual party roles (Section 12.1)."""

    BUYER = "buyer"
    SELLER = "seller"
    PAYER = "payer"
    RECEIVER = "receiver"
    FIXED_PAYER = "fixed_payer"
    FLOATING_PAYER = "floating_payer"
    OPTION_HOLDER = "option_holder"
    OPTION_WRITER = "option_writer"
    ISSUER = "issuer"
    BORROWER = "borrower"
    LENDER = "lender"
    SUPPLIER = "supplier"
    OFFTAKER = "offtaker"
    SHIPPER = "shipper"
    CARRIER = "carrier"
    STORAGE_OPERATOR = "storage_operator"
    CAPACITY_HOLDER = "capacity_holder"
    CLEARING_MEMBER = "clearing_member"
    CENTRAL_COUNTERPARTY = "central_counterparty"
    AGENT = "agent"
    GUARANTOR = "guarantor"


# Sensitive banking credentials and KYC PII that MUST NOT be stored inside instrument definitions.
FORBIDDEN_PARTY_FIELDS: frozenset[str] = frozenset(
    {
        "iban",
        "swift_bic",
        "bank_account_number",
        "routing_number",
        "sort_code",
        "aba_number",
        "credit_card",
        "card_number",
        "cvv",
        "password",
        "secret",
        "api_key",
        "private_key",
        "ssn",
        "social_security_number",
        "passport_number",
        "national_id",
        "tax_id",
        "tin",
        "kyc_document",
        "kyc_dossier",
        "beneficial_owner_pii",
        "date_of_birth",
        "home_address",
    }
)

# Mutually exclusive opposing roles that the same party cannot simultaneously hold on one contract
_OPPOSING_ROLE_PAIRS: tuple[tuple[PartyRole, PartyRole], ...] = (
    (PartyRole.BUYER, PartyRole.SELLER),
    (PartyRole.PAYER, PartyRole.RECEIVER),
    (PartyRole.FIXED_PAYER, PartyRole.FLOATING_PAYER),
    (PartyRole.OPTION_HOLDER, PartyRole.OPTION_WRITER),
    (PartyRole.BORROWER, PartyRole.LENDER),
    (PartyRole.SUPPLIER, PartyRole.OFFTAKER),
)

# Complementary pairs checked during relationship validation
_COMPLEMENTARY_ROLE_PAIRS: tuple[tuple[PartyRole, PartyRole], ...] = (
    (PartyRole.BUYER, PartyRole.SELLER),
    (PartyRole.FIXED_PAYER, PartyRole.FLOATING_PAYER),
    (PartyRole.OPTION_HOLDER, PartyRole.OPTION_WRITER),
    (PartyRole.BORROWER, PartyRole.LENDER),
    (PartyRole.SUPPLIER, PartyRole.OFFTAKER),
    (PartyRole.SHIPPER, PartyRole.CARRIER),
    (PartyRole.STORAGE_OPERATOR, PartyRole.CAPACITY_HOLDER),
)

PartyTarget = BaseInstrument | InstrumentContract | InstrumentTerms | Iterable[PartyReference]


@dataclass(frozen=True, slots=True, kw_only=True)
class PartyRelationship:
    """Explicit contractual relationship linking two opaque party references."""

    relationship_type: str
    from_party_id: str
    to_party_id: str
    from_role: PartyRole | str | None = None
    to_role: PartyRole | str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "relationship_type", _text(self.relationship_type, "relationship_type").lower())
        object.__setattr__(self, "from_party_id", _text(self.from_party_id, "from_party_id"))
        object.__setattr__(self, "to_party_id", _text(self.to_party_id, "to_party_id"))
        if self.from_role is not None:
            fr = self.from_role.value if isinstance(self.from_role, PartyRole) else _text(str(self.from_role), "from_role").lower()
            object.__setattr__(self, "from_role", fr)
        if self.to_role is not None:
            tr = self.to_role.value if isinstance(self.to_role, PartyRole) else _text(str(self.to_role), "to_role").lower()
            object.__setattr__(self, "to_role", tr)
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


@runtime_checkable
class CounterpartyResolverProtocol(Protocol):
    """Protocol for offline resolution of opaque counterparty references."""

    def resolve_party(
        self,
        party_id: str,
        *,
        role: str | None = None,
        context: InstrumentContext | None = None,
    ) -> Any: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedCounterparty:
    """Immutable result of resolving an opaque :class:`PartyReference` externally."""

    reference: PartyReference
    party_id: str
    role: str
    legal_entity_identifier: str | None = None
    external_record: Any = None


def _normalise_role(role: PartyRole | str) -> str:
    if isinstance(role, PartyRole):
        return role.value
    return _text(str(role), "role").lower()


def _check_no_sensitive_keys(obj: Any, *, path: str = "party") -> list[str]:
    found: list[str] = []
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            ks = str(k).strip().lower()
            if ks in FORBIDDEN_PARTY_FIELDS:
                found.append(f"{path}.{k}")
            found.extend(_check_no_sensitive_keys(v, path=f"{path}.{k}"))
    elif isinstance(obj, (tuple, list)):
        for idx, item in enumerate(obj):
            found.extend(_check_no_sensitive_keys(item, path=f"{path}[{idx}]"))
    return found


# ---------------------------------------------------------------------------
# Section 12.2 — Required public functions
# ---------------------------------------------------------------------------


def get_parties(target: PartyTarget) -> tuple[PartyReference, ...]:
    """Return all opaque :class:`PartyReference` records attached to ``target``."""
    if isinstance(target, InstrumentContract):
        combined = list(target.party_references) + list(target.terms.parties)
        seen: dict[tuple[str, str], PartyReference] = {}
        for p in combined:
            seen.setdefault((p.party_id, p.role), p)
        return tuple(seen.values())
    if isinstance(target, BaseInstrument):
        return tuple(target.get_terms().parties)
    if isinstance(target, InstrumentTerms):
        return tuple(target.parties)
    if isinstance(target, (str, bytes)):
        raise TypeError("Expected BaseInstrument, InstrumentContract, InstrumentTerms, or iterable of PartyReference")
    parties = tuple(target)
    if any(not isinstance(p, PartyReference) for p in parties):
        raise TypeError("All party entries must be PartyReference instances")
    return parties


def get_party(
    target: PartyTarget,
    party_id: str,
    *,
    role: PartyRole | str | None = None,
) -> PartyReference | None:
    """Look up a specific :class:`PartyReference` by ``party_id`` (and optional ``role``)."""
    pid = _text(party_id, "party_id")
    role_key = _normalise_role(role) if role is not None else None
    for p in get_parties(target):
        if p.party_id == pid and (role_key is None or p.role == role_key):
            return p
    return None


def get_party_by_role(
    target: PartyTarget,
    role: PartyRole | str,
) -> tuple[PartyReference, ...]:
    """Return all :class:`PartyReference` entries holding ``role``."""
    role_key = _normalise_role(role)
    return tuple(p for p in get_parties(target) if p.role == role_key)


def get_roles_for_party(
    target: PartyTarget,
    party_id: str,
) -> tuple[str, ...]:
    """Return all distinct contractual roles held by ``party_id`` in deterministic order."""
    pid = _text(party_id, "party_id")
    return tuple(sorted({p.role for p in get_parties(target) if p.party_id == pid}))


def validate_party_roles(
    target: PartyTarget,
    *,
    required_roles: Iterable[PartyRole | str] = (),
    allow_custom_roles: bool = False,
) -> InstrumentValidationResult:
    """Validate party role assignments, opposing-role conflicts, and required roles."""
    parties = get_parties(target)
    issues: list[InstrumentValidationIssue] = []
    valid_role_values = {r.value for r in PartyRole}

    seen_pairs: set[tuple[str, str]] = set()
    roles_by_party: dict[str, set[str]] = {}
    present_roles: set[str] = set()

    for idx, p in enumerate(parties):
        pair = (p.party_id, p.role)
        if pair in seen_pairs:
            issues.append(
                InstrumentValidationIssue(
                    code="PARTY_DUPLICATE_ROLE",
                    severity=ValidationSeverity.ERROR,
                    message=f"Duplicate party role assignment ({p.party_id!r}, {p.role!r})",
                    field_path=f"parties[{idx}]",
                )
            )
        seen_pairs.add(pair)
        roles_by_party.setdefault(p.party_id, set()).add(p.role)
        present_roles.add(p.role)

        if not allow_custom_roles and p.role not in valid_role_values:
            issues.append(
                InstrumentValidationIssue(
                    code="PARTY_UNKNOWN_ROLE",
                    severity=ValidationSeverity.ERROR,
                    message=f"Unrecognised party role {p.role!r} for party {p.party_id!r}",
                    field_path=f"parties[{idx}].role",
                )
            )

    # Check required roles
    for req in required_roles:
        rk = _normalise_role(req)
        if rk not in present_roles:
            issues.append(
                InstrumentValidationIssue(
                    code="PARTY_MISSING_REQUIRED_ROLE",
                    severity=ValidationSeverity.ERROR,
                    message=f"Required party role {rk!r} is not assigned",
                    field_path="parties",
                )
            )

    # Same party cannot hold mutually opposing roles simultaneously
    for pid, held in sorted(roles_by_party.items()):
        for left, right in _OPPOSING_ROLE_PAIRS:
            if left.value in held and right.value in held:
                issues.append(
                    InstrumentValidationIssue(
                        code="PARTY_CONFLICTING_ROLES",
                        severity=ValidationSeverity.ERROR,
                        message=(
                            f"Party {pid!r} cannot simultaneously hold opposing roles "
                            f"{left.value!r} and {right.value!r}"
                        ),
                        field_path="parties",
                    )
                )

    has_errors = any(i.severity is ValidationSeverity.ERROR for i in issues)
    return InstrumentValidationResult(is_valid=not has_errors, issues=tuple(issues))


def validate_party_relationships(
    target: PartyTarget,
    *,
    relationships: Iterable[PartyRelationship] = (),
    require_opposing_pairs: bool = True,
) -> InstrumentValidationResult:
    """Validate structural completeness and consistency of party relationships."""
    parties = get_parties(target)
    issues: list[InstrumentValidationIssue] = []

    present_roles: dict[str, set[str]] = {}
    party_ids: set[str] = set()
    for p in parties:
        present_roles.setdefault(p.role, set()).add(p.party_id)
        party_ids.add(p.party_id)

    # Check complementary pairs (if one side of a bilateral pair is declared, verify the counterpart exists)
    if require_opposing_pairs:
        for left, right in _COMPLEMENTARY_ROLE_PAIRS:
            has_left = bool(present_roles.get(left.value))
            has_right = bool(present_roles.get(right.value))
            if has_left != has_right:
                missing = right.value if has_left else left.value
                present = left.value if has_left else right.value
                issues.append(
                    InstrumentValidationIssue(
                        code="PARTY_UNMATCHED_COMPLEMENTARY_ROLE",
                        severity=ValidationSeverity.ERROR,
                        message=(
                            f"Role {present!r} is assigned without complementary role {missing!r}"
                        ),
                        field_path="parties",
                    )
                )

    # Clearing member without central counterparty emits a warning
    if present_roles.get(PartyRole.CLEARING_MEMBER.value) and not present_roles.get(
        PartyRole.CENTRAL_COUNTERPARTY.value
    ):
        issues.append(
            InstrumentValidationIssue(
                code="PARTY_CLEARING_MEMBER_WITHOUT_CCP",
                severity=ValidationSeverity.WARNING,
                message="CLEARING_MEMBER is specified without an accompanying CENTRAL_COUNTERPARTY reference",
                field_path="parties",
            )
        )

    # Validate explicit PartyRelationship links
    for idx, rel in enumerate(relationships):
        if not isinstance(rel, PartyRelationship):
            raise TypeError("relationships must contain PartyRelationship instances")
        if rel.from_party_id == rel.to_party_id:
            issues.append(
                InstrumentValidationIssue(
                    code="PARTY_SELF_RELATIONSHIP",
                    severity=ValidationSeverity.ERROR,
                    message=(
                        f"Party {rel.from_party_id!r} cannot form a {rel.relationship_type!r} "
                        f"relationship with itself"
                    ),
                    field_path=f"relationships[{idx}]",
                )
            )
        if party_ids:
            if rel.from_party_id not in party_ids:
                issues.append(
                    InstrumentValidationIssue(
                        code="PARTY_UNKNOWN_RELATIONSHIP_SOURCE",
                        severity=ValidationSeverity.ERROR,
                        message=f"Relationship source party {rel.from_party_id!r} is not present in party list",
                        field_path=f"relationships[{idx}].from_party_id",
                    )
                )
            if rel.to_party_id not in party_ids:
                issues.append(
                    InstrumentValidationIssue(
                        code="PARTY_UNKNOWN_RELATIONSHIP_TARGET",
                        severity=ValidationSeverity.ERROR,
                        message=f"Relationship target party {rel.to_party_id!r} is not present in party list",
                        field_path=f"relationships[{idx}].to_party_id",
                    )
                )

    has_errors = any(i.severity is ValidationSeverity.ERROR for i in issues)
    return InstrumentValidationResult(is_valid=not has_errors, issues=tuple(issues))


def resolve_counterparty_reference(
    reference: PartyReference,
    *,
    resolver: CounterpartyResolverProtocol | Any,
    context: InstrumentContext | None = None,
    reject_sensitive_fields: bool = True,
) -> ResolvedCounterparty:
    """Resolve an opaque :class:`PartyReference` externally while blocking banking/KYC PII leakage."""
    if not isinstance(reference, PartyReference):
        raise TypeError("reference must be a PartyReference")
    if resolver is None:
        raise ValueError("An offline resolver is required to resolve a PartyReference")

    if isinstance(resolver, CounterpartyResolverProtocol):
        record = resolver.resolve_party(reference.party_id, role=reference.role, context=context)
    elif callable(resolver):
        record = resolver(reference.party_id, role=reference.role, context=context)
    else:
        raise TypeError("resolver must implement CounterpartyResolverProtocol or be callable")

    if reject_sensitive_fields:
        sensitive = _check_no_sensitive_keys(record, path="counterparty")
        if sensitive:
            raise ValueError(
                f"Sensitive counterparty/banking/KYC field(s) {sensitive!r} are forbidden in instrument resolution"
            )

    lei = reference.legal_entity_identifier
    if lei is None and isinstance(record, Mapping) and record.get("legal_entity_identifier"):
        lei = _text(str(record["legal_entity_identifier"]), "legal_entity_identifier")

    return ResolvedCounterparty(
        reference=reference,
        party_id=reference.party_id,
        role=reference.role,
        legal_entity_identifier=lei,
        external_record=record,
    )
