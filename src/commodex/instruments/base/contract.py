"""Contractual instance abstractions separating agreements from instrument definitions (Section 10).

Distinguishes standardised listed instruments from individual bilateral,
cleared bilateral, physical, multi-leg, and framework contracts, and enforces
consistent Section 10.3 attribute attribution between listed instruments and
OTC contracts:
- Listed futures: maturity, lot size, and settlement live in the instrument /
  product specification; execution price lives on the trade; counterparty lives
  on the trade/clearing arrangement; position quantity lives in the portfolio.
- OTC contracts: maturity, agreed quantity, fixed price, counterparties, and
  settlement live in the contractual instance.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime
from enum import StrEnum
from typing import Any, Self

from ...core.calendar.lifecycle.types import content_hash
from ...core.calendar.types import UTCTimestamp
from ..specifications.identifiers import ContractId, _text
from .context import _coerce_date, _coerce_utc, _opt_text
from .enums import ClearingType, MarketType, ValidationSeverity
from .identifiers import InstrumentRevisionId, create_contract_id, create_revision_id
from .types import (
    INSTRUMENT_SCHEMA_VERSION,
    InstrumentFingerprint,
    InstrumentMetadata,
    InstrumentReference,
    InstrumentTerms,
    InstrumentValidationIssue,
    InstrumentValidationResult,
    PartyReference,
    _decode_value,
    _encode_value,
    _freeze_mapping,
)

__all__ = (
    # Section 10.1 contract structure enum & supporting types
    "ContractStructureType",
    "MasterAgreementReference",
    "ContractRevisionRecord",
    "ContractAttributionProfile",
    # Section 10.2 contractual instance
    "InstrumentContract",
    # Contract construction, revision, novation, attribution & validation helpers
    "create_bilateral_contract",
    "create_cleared_bilateral_contract",
    "create_physical_contract",
    "create_framework_contract",
    "create_subsequent_transaction_contract",
    "amend_contract",
    "novate_contract",
    "get_contract_attribution",
    "validate_contract",
)


class ContractStructureType(StrEnum):
    """Contractual structure taxonomy (Section 10.1)."""

    LISTED_INSTRUMENT = "listed_instrument"
    BILATERAL_CONTRACT = "bilateral_contract"
    CLEARED_BILATERAL_CONTRACT = "cleared_bilateral_contract"
    PHYSICAL_CONTRACT = "physical_contract"
    MASTER_AGREEMENT = "master_agreement"
    MULTI_LEG_CONTRACT = "multi_leg_contract"
    FRAMEWORK_CONTRACT = "framework_contract"
    CONTRACT_REVISION = "contract_revision"


@dataclass(frozen=True, slots=True, kw_only=True)
class MasterAgreementReference:
    """Immutable reference to a governing master agreement or framework (e.g. ISDA, EFET, NAESB, GTC)."""

    agreement_id: str
    agreement_type: str = "master_agreement"
    version: str | None = None
    execution_date: date | None = None
    jurisdiction: str | None = None
    party_references: tuple[PartyReference, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "agreement_id", _text(self.agreement_id, "agreement_id"))
        object.__setattr__(self, "agreement_type", _text(self.agreement_type, "agreement_type"))
        object.__setattr__(self, "version", _opt_text(self.version, "version"))
        object.__setattr__(self, "execution_date", _coerce_date(self.execution_date, "execution_date"))
        object.__setattr__(self, "jurisdiction", _opt_text(self.jurisdiction, "jurisdiction"))
        parties = tuple(
            p if isinstance(p, PartyReference) else PartyReference.from_dict(p)
            for p in self.party_references
        )
        object.__setattr__(self, "party_references", parties)

    def to_dict(self) -> dict[str, Any]:
        return {
            "agreement_id": self.agreement_id,
            "agreement_type": self.agreement_type,
            "version": self.version,
            "execution_date": self.execution_date.isoformat() if self.execution_date is not None else None,
            "jurisdiction": self.jurisdiction,
            "party_references": [p.to_dict() for p in self.party_references],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            agreement_id=str(data["agreement_id"]),
            agreement_type=str(data.get("agreement_type") or "master_agreement"),
            version=data.get("version"),
            execution_date=_coerce_date(data.get("execution_date"), "execution_date"),
            jurisdiction=data.get("jurisdiction"),
            party_references=tuple(PartyReference.from_dict(p) for p in (data.get("party_references") or ())),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ContractRevisionRecord:
    """Immutable audit record of an amendment to an existing contractual agreement."""

    revision_id: InstrumentRevisionId
    contract_id: ContractId
    from_version: str
    to_version: str
    effective_date: date
    recorded_at: UTCTimestamp | None = None
    reason: str = ""
    previous_fingerprint: InstrumentFingerprint | None = None
    new_fingerprint: InstrumentFingerprint | None = None
    changes: Mapping[str, Any] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        object.__setattr__(self, "revision_id", InstrumentRevisionId(self.revision_id))
        object.__setattr__(self, "contract_id", ContractId(self.contract_id))
        object.__setattr__(self, "from_version", _text(self.from_version, "from_version"))
        object.__setattr__(self, "to_version", _text(self.to_version, "to_version"))
        eff = _coerce_date(self.effective_date, "effective_date")
        if eff is None:
            raise ValueError("effective_date is required on ContractRevisionRecord")
        object.__setattr__(self, "effective_date", eff)
        object.__setattr__(self, "recorded_at", _coerce_utc(self.recorded_at, "recorded_at"))
        if not isinstance(self.reason, str):
            raise TypeError("reason must be a string")
        if self.previous_fingerprint is not None and not isinstance(self.previous_fingerprint, InstrumentFingerprint):
            raise TypeError("previous_fingerprint must be an InstrumentFingerprint or None")
        if self.new_fingerprint is not None and not isinstance(self.new_fingerprint, InstrumentFingerprint):
            raise TypeError("new_fingerprint must be an InstrumentFingerprint or None")
        object.__setattr__(self, "changes", _freeze_mapping(self.changes or {}, "changes"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "revision_id": str(self.revision_id),
            "contract_id": str(self.contract_id),
            "from_version": self.from_version,
            "to_version": self.to_version,
            "effective_date": self.effective_date.isoformat(),
            "recorded_at": self.recorded_at.isoformat() if self.recorded_at is not None else None,
            "reason": self.reason,
            "previous_fingerprint": (
                self.previous_fingerprint.to_dict() if self.previous_fingerprint is not None else None
            ),
            "new_fingerprint": self.new_fingerprint.to_dict() if self.new_fingerprint is not None else None,
            "changes": _encode_value(self.changes),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        prev_fp = data.get("previous_fingerprint")
        new_fp = data.get("new_fingerprint")
        return cls(
            revision_id=InstrumentRevisionId(str(data["revision_id"])),
            contract_id=ContractId(str(data["contract_id"])),
            from_version=str(data["from_version"]),
            to_version=str(data["to_version"]),
            effective_date=_coerce_date(data["effective_date"], "effective_date"),  # type: ignore[arg-type]
            recorded_at=_coerce_utc(data.get("recorded_at"), "recorded_at"),
            reason=str(data.get("reason") or ""),
            previous_fingerprint=InstrumentFingerprint.from_dict(prev_fp) if prev_fp is not None else None,
            new_fingerprint=InstrumentFingerprint.from_dict(new_fp) if new_fp is not None else None,
            changes=_decode_value(data.get("changes") or {}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ContractAttributionProfile:
    """Section 10.3 ownership map distinguishing listed instruments from OTC contracts."""

    is_listed: bool
    maturity_owner: str
    contract_quantity_owner: str
    agreed_execution_price_owner: str
    counterparty_owner: str
    position_quantity_owner: str
    settlement_owner: str


_LISTED_ATTRIBUTION = ContractAttributionProfile(
    is_listed=True,
    maturity_owner="instrument_definition",
    contract_quantity_owner="product_specification",
    agreed_execution_price_owner="trade",
    counterparty_owner="trade_or_clearing_arrangement",
    position_quantity_owner="portfolio",
    settlement_owner="product_specification",
)

_OTC_ATTRIBUTION = ContractAttributionProfile(
    is_listed=False,
    maturity_owner="contractual_terms",
    contract_quantity_owner="agreed_contract_quantity",
    agreed_execution_price_owner="contractual_fixed_price",
    counterparty_owner="contractual_party_reference",
    position_quantity_owner="contractual_quantity_or_portfolio",
    settlement_owner="agreed_contractual_terms",
)


@dataclass(frozen=True, kw_only=True)
class InstrumentContract:
    """Immutable contractual instance referencing an instrument definition (Section 10.2)."""

    contract_id: ContractId
    instrument_reference: InstrumentReference
    formation_date: date
    effective_date: date | None = None
    termination_date: date | None = None
    terms: InstrumentTerms
    party_references: tuple[PartyReference, ...] = ()
    governing_agreement_reference: str | None = None
    version: str = "1.0.0"
    contract_structure: ContractStructureType = ContractStructureType.BILATERAL_CONTRACT
    market_type: MarketType = MarketType.OTC
    clearing_type: ClearingType | None = None
    clearing_house_id: str | None = None
    master_agreement: MasterAgreementReference | None = None
    parent_framework_contract_id: ContractId | None = None
    replaces_contract_id: ContractId | None = None
    revisions: tuple[ContractRevisionRecord, ...] = ()
    metadata: InstrumentMetadata | None = None

    def __post_init__(self) -> None:
        cid = ContractId(self.contract_id)
        object.__setattr__(self, "contract_id", cid)
        iref = (
            self.instrument_reference
            if isinstance(self.instrument_reference, InstrumentReference)
            else InstrumentReference.from_dict(self.instrument_reference)
        )
        object.__setattr__(self, "instrument_reference", iref)

        fdate = _coerce_date(self.formation_date, "formation_date")
        if fdate is None:
            raise ValueError("formation_date is required on InstrumentContract")
        edate = _coerce_date(self.effective_date, "effective_date")
        tdate = _coerce_date(self.termination_date, "termination_date")
        if edate is not None and tdate is not None and tdate < edate:
            raise ValueError("termination_date cannot precede effective_date")
        if tdate is not None and tdate < fdate:
            raise ValueError("termination_date cannot precede formation_date")
        object.__setattr__(self, "formation_date", fdate)
        object.__setattr__(self, "effective_date", edate)
        object.__setattr__(self, "termination_date", tdate)

        if not isinstance(self.terms, InstrumentTerms):
            raise TypeError("terms must be an InstrumentTerms instance")

        parties = tuple(
            p if isinstance(p, PartyReference) else PartyReference.from_dict(p)
            for p in self.party_references
        )
        party_keys = [(p.party_id, p.role) for p in parties]
        if len(set(party_keys)) != len(party_keys):
            raise ValueError("Duplicate (party_id, role) entries in party_references")
        object.__setattr__(self, "party_references", parties)

        gov_ref = _opt_text(self.governing_agreement_reference, "governing_agreement_reference")
        if self.master_agreement is not None:
            if not isinstance(self.master_agreement, MasterAgreementReference):
                raise TypeError("master_agreement must be a MasterAgreementReference or None")
            if gov_ref is None:
                gov_ref = self.master_agreement.agreement_id
        object.__setattr__(self, "governing_agreement_reference", gov_ref)
        object.__setattr__(self, "version", _text(self.version, "version"))

        cs = (
            self.contract_structure
            if isinstance(self.contract_structure, ContractStructureType)
            else ContractStructureType(str(self.contract_structure).strip().lower())
        )
        object.__setattr__(self, "contract_structure", cs)

        mt = (
            self.market_type
            if isinstance(self.market_type, MarketType)
            else MarketType(str(self.market_type).strip().lower())
        )
        object.__setattr__(self, "market_type", mt)

        ct: ClearingType
        if self.clearing_type is None:
            if cs in {ContractStructureType.LISTED_INSTRUMENT, ContractStructureType.CLEARED_BILATERAL_CONTRACT} or mt is MarketType.EXCHANGE:
                ct = ClearingType.CENTRALLY_CLEARED
            elif cs in {ContractStructureType.MASTER_AGREEMENT, ContractStructureType.FRAMEWORK_CONTRACT}:
                ct = ClearingType.NOT_APPLICABLE
            else:
                ct = ClearingType.BILATERAL
        else:
            ct = (
                self.clearing_type
                if isinstance(self.clearing_type, ClearingType)
                else ClearingType(str(self.clearing_type).strip().lower())
            )
        object.__setattr__(self, "clearing_type", ct)
        object.__setattr__(self, "clearing_house_id", _opt_text(self.clearing_house_id, "clearing_house_id"))

        if self.parent_framework_contract_id is not None:
            pf = ContractId(self.parent_framework_contract_id)
            if pf == cid:
                raise ValueError("parent_framework_contract_id cannot equal contract_id")
            object.__setattr__(self, "parent_framework_contract_id", pf)

        if self.replaces_contract_id is not None:
            rc = ContractId(self.replaces_contract_id)
            if rc == cid:
                raise ValueError("replaces_contract_id cannot equal contract_id")
            object.__setattr__(self, "replaces_contract_id", rc)

        revs = tuple(
            r if isinstance(r, ContractRevisionRecord) else ContractRevisionRecord.from_dict(r)
            for r in self.revisions
        )
        if any(r.contract_id != cid for r in revs):
            raise ValueError("All ContractRevisionRecord entries must match contract.contract_id")
        object.__setattr__(self, "revisions", revs)

        if self.metadata is not None and not isinstance(self.metadata, InstrumentMetadata):
            raise TypeError("metadata must be an InstrumentMetadata or None")

    @property
    def is_listed(self) -> bool:
        return self.contract_structure is ContractStructureType.LISTED_INSTRUMENT or self.market_type is MarketType.EXCHANGE

    @property
    def is_cleared(self) -> bool:
        return self.clearing_type is ClearingType.CENTRALLY_CLEARED

    @property
    def is_amended(self) -> bool:
        return bool(self.revisions) or self.contract_structure is ContractStructureType.CONTRACT_REVISION

    def get_attribution(self) -> ContractAttributionProfile:
        """Return the Section 10.3 listed-vs-OTC attribute ownership profile for this contract."""
        return get_contract_attribution(self)

    def fingerprint(self) -> str:
        """Return a deterministic SHA-256 content hash of this contractual instance."""
        return content_hash(self.to_dict(include_fingerprint=False))

    def equivalent_to(
        self,
        other: object,
        *,
        ignore_contract_id: bool = False,
        ignore_metadata: bool = True,
    ) -> bool:
        """Compare economic/contractual equivalence (separating legal identity when requested)."""
        if not isinstance(other, InstrumentContract):
            return False
        left = self.to_dict(include_fingerprint=False)
        right = other.to_dict(include_fingerprint=False)
        if ignore_metadata:
            left.pop("metadata", None)
            right.pop("metadata", None)
        if ignore_contract_id:
            for k in ("contract_id", "revisions", "replaces_contract_id"):
                left.pop(k, None)
                right.pop(k, None)
        return content_hash(left) == content_hash(right)

    def to_dict(self, *, include_fingerprint: bool = True) -> dict[str, Any]:
        data: dict[str, Any] = {
            "schema_version": INSTRUMENT_SCHEMA_VERSION,
            "object_type": "instrument_contract",
            "contract_id": str(self.contract_id),
            "instrument_reference": self.instrument_reference.to_dict(),
            "formation_date": self.formation_date.isoformat(),
            "effective_date": self.effective_date.isoformat() if self.effective_date is not None else None,
            "termination_date": self.termination_date.isoformat() if self.termination_date is not None else None,
            "terms": self.terms.to_dict(),
            "party_references": [p.to_dict() for p in self.party_references],
            "governing_agreement_reference": self.governing_agreement_reference,
            "version": self.version,
            "contract_structure": self.contract_structure.value,
            "market_type": self.market_type.value,
            "clearing_type": self.clearing_type.value if self.clearing_type is not None else None,
            "clearing_house_id": self.clearing_house_id,
            "master_agreement": self.master_agreement.to_dict() if self.master_agreement is not None else None,
            "parent_framework_contract_id": (
                str(self.parent_framework_contract_id) if self.parent_framework_contract_id is not None else None
            ),
            "replaces_contract_id": (
                str(self.replaces_contract_id) if self.replaces_contract_id is not None else None
            ),
            "revisions": [r.to_dict() for r in self.revisions],
            "metadata": self.metadata.to_dict() if self.metadata is not None else None,
        }
        if include_fingerprint:
            data["fingerprint"] = content_hash(data)
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        ma = data.get("master_agreement")
        meta = data.get("metadata")
        return cls(
            contract_id=ContractId(str(data["contract_id"])),
            instrument_reference=InstrumentReference.from_dict(data["instrument_reference"]),
            formation_date=_coerce_date(data["formation_date"], "formation_date"),  # type: ignore[arg-type]
            effective_date=_coerce_date(data.get("effective_date"), "effective_date"),
            termination_date=_coerce_date(data.get("termination_date"), "termination_date"),
            terms=InstrumentTerms.from_dict(data["terms"]),
            party_references=tuple(PartyReference.from_dict(p) for p in (data.get("party_references") or ())),
            governing_agreement_reference=data.get("governing_agreement_reference"),
            version=str(data.get("version") or "1.0.0"),
            contract_structure=ContractStructureType(str(data.get("contract_structure") or "bilateral_contract")),
            market_type=MarketType(str(data.get("market_type") or "otc")),
            clearing_type=ClearingType(str(data["clearing_type"])) if data.get("clearing_type") is not None else None,
            clearing_house_id=data.get("clearing_house_id"),
            master_agreement=MasterAgreementReference.from_dict(ma) if ma is not None else None,
            parent_framework_contract_id=(
                ContractId(str(data["parent_framework_contract_id"]))
                if data.get("parent_framework_contract_id") is not None
                else None
            ),
            replaces_contract_id=(
                ContractId(str(data["replaces_contract_id"]))
                if data.get("replaces_contract_id") is not None
                else None
            ),
            revisions=tuple(ContractRevisionRecord.from_dict(r) for r in (data.get("revisions") or ())),
            metadata=InstrumentMetadata.from_dict(meta) if meta is not None else None,
        )


# ---------------------------------------------------------------------------
# Public contract construction, revision, novation, attribution & validation
# ---------------------------------------------------------------------------


def get_contract_attribution(
    target: InstrumentContract | MarketType | ContractStructureType,
) -> ContractAttributionProfile:
    """Return the Section 10.3 attribute attribution map for listed vs. OTC contracts."""
    if isinstance(target, InstrumentContract):
        return _LISTED_ATTRIBUTION if target.is_listed else _OTC_ATTRIBUTION
    if isinstance(target, ContractStructureType):
        return _LISTED_ATTRIBUTION if target is ContractStructureType.LISTED_INSTRUMENT else _OTC_ATTRIBUTION
    if isinstance(target, MarketType):
        return _LISTED_ATTRIBUTION if target is MarketType.EXCHANGE else _OTC_ATTRIBUTION
    raise TypeError(f"Expected InstrumentContract, MarketType, or ContractStructureType, got {type(target).__name__}")


def create_bilateral_contract(
    *,
    contract_id: ContractId | str,
    instrument_reference: InstrumentReference,
    formation_date: date,
    terms: InstrumentTerms,
    party_references: Iterable[PartyReference],
    effective_date: date | None = None,
    termination_date: date | None = None,
    governing_agreement_reference: str | None = None,
    master_agreement: MasterAgreementReference | None = None,
    version: str = "1.0.0",
    metadata: InstrumentMetadata | None = None,
) -> InstrumentContract:
    """Create a bilateral OTC contractual instance."""
    return InstrumentContract(
        contract_id=ContractId(contract_id),
        instrument_reference=instrument_reference,
        formation_date=formation_date,
        effective_date=effective_date,
        termination_date=termination_date,
        terms=terms,
        party_references=tuple(party_references),
        governing_agreement_reference=governing_agreement_reference,
        master_agreement=master_agreement,
        version=version,
        contract_structure=ContractStructureType.BILATERAL_CONTRACT,
        market_type=MarketType.OTC,
        clearing_type=ClearingType.BILATERAL,
        metadata=metadata,
    )


def create_cleared_bilateral_contract(
    *,
    contract_id: ContractId | str,
    instrument_reference: InstrumentReference,
    formation_date: date,
    terms: InstrumentTerms,
    clearing_house_id: str,
    party_references: Iterable[PartyReference] = (),
    effective_date: date | None = None,
    termination_date: date | None = None,
    governing_agreement_reference: str | None = None,
    version: str = "1.0.0",
    metadata: InstrumentMetadata | None = None,
) -> InstrumentContract:
    """Create a bilaterally negotiated contract subject to central clearing."""
    return InstrumentContract(
        contract_id=ContractId(contract_id),
        instrument_reference=instrument_reference,
        formation_date=formation_date,
        effective_date=effective_date,
        termination_date=termination_date,
        terms=terms,
        party_references=tuple(party_references),
        governing_agreement_reference=governing_agreement_reference,
        version=version,
        contract_structure=ContractStructureType.CLEARED_BILATERAL_CONTRACT,
        market_type=MarketType.OTC,
        clearing_type=ClearingType.CENTRALLY_CLEARED,
        clearing_house_id=_text(clearing_house_id, "clearing_house_id"),
        metadata=metadata,
    )


def create_physical_contract(
    *,
    contract_id: ContractId | str,
    instrument_reference: InstrumentReference,
    formation_date: date,
    terms: InstrumentTerms,
    party_references: Iterable[PartyReference],
    effective_date: date | None = None,
    termination_date: date | None = None,
    governing_agreement_reference: str | None = None,
    master_agreement: MasterAgreementReference | None = None,
    version: str = "1.0.0",
    metadata: InstrumentMetadata | None = None,
) -> InstrumentContract:
    """Create a commercial physical commodity supply or delivery contract."""
    return InstrumentContract(
        contract_id=ContractId(contract_id),
        instrument_reference=instrument_reference,
        formation_date=formation_date,
        effective_date=effective_date,
        termination_date=termination_date,
        terms=terms,
        party_references=tuple(party_references),
        governing_agreement_reference=governing_agreement_reference,
        master_agreement=master_agreement,
        version=version,
        contract_structure=ContractStructureType.PHYSICAL_CONTRACT,
        market_type=MarketType.PHYSICAL,
        clearing_type=ClearingType.BILATERAL,
        metadata=metadata,
    )


def create_framework_contract(
    *,
    contract_id: ContractId | str,
    instrument_reference: InstrumentReference,
    formation_date: date,
    terms: InstrumentTerms,
    party_references: Iterable[PartyReference],
    effective_date: date | None = None,
    termination_date: date | None = None,
    master_agreement: MasterAgreementReference | None = None,
    version: str = "1.0.0",
    metadata: InstrumentMetadata | None = None,
) -> InstrumentContract:
    """Create a framework agreement governing subsequent child transaction contracts."""
    return InstrumentContract(
        contract_id=ContractId(contract_id),
        instrument_reference=instrument_reference,
        formation_date=formation_date,
        effective_date=effective_date,
        termination_date=termination_date,
        terms=terms,
        party_references=tuple(party_references),
        master_agreement=master_agreement,
        version=version,
        contract_structure=ContractStructureType.FRAMEWORK_CONTRACT,
        market_type=MarketType.OTC,
        clearing_type=ClearingType.NOT_APPLICABLE,
        metadata=metadata,
    )


def create_subsequent_transaction_contract(
    framework: InstrumentContract,
    *,
    contract_id: ContractId | str,
    instrument_reference: InstrumentReference | None = None,
    formation_date: date,
    terms: InstrumentTerms,
    effective_date: date | None = None,
    termination_date: date | None = None,
    party_references: Iterable[PartyReference] | None = None,
    contract_structure: ContractStructureType = ContractStructureType.BILATERAL_CONTRACT,
    version: str = "1.0.0",
) -> InstrumentContract:
    """Create a child contractual agreement executed under an existing framework contract."""
    if not isinstance(framework, InstrumentContract):
        raise TypeError("framework must be an InstrumentContract")
    if framework.contract_structure not in {
        ContractStructureType.FRAMEWORK_CONTRACT,
        ContractStructureType.MASTER_AGREEMENT,
    }:
        raise ValueError("Parent contract must be a FRAMEWORK_CONTRACT or MASTER_AGREEMENT")
    return InstrumentContract(
        contract_id=ContractId(contract_id),
        instrument_reference=instrument_reference or framework.instrument_reference,
        formation_date=formation_date,
        effective_date=effective_date,
        termination_date=termination_date,
        terms=terms,
        party_references=tuple(party_references) if party_references is not None else framework.party_references,
        governing_agreement_reference=framework.governing_agreement_reference or str(framework.contract_id),
        master_agreement=framework.master_agreement,
        parent_framework_contract_id=framework.contract_id,
        version=version,
        contract_structure=contract_structure,
        market_type=MarketType.OTC,
        clearing_type=ClearingType.BILATERAL,
    )


def amend_contract(
    contract: InstrumentContract,
    *,
    new_version: str,
    effective_date: date,
    recorded_at: datetime | UTCTimestamp | None = None,
    reason: str = "",
    updated_terms: InstrumentTerms | None = None,
    updated_termination_date: date | None = None,
    changes: Mapping[str, Any] | None = None,
) -> InstrumentContract:
    """Create an amended contract revision preserving the original ``contract_id``."""
    if not isinstance(contract, InstrumentContract):
        raise TypeError("contract must be an InstrumentContract")
    ver = _text(new_version, "new_version")
    if ver == contract.version:
        raise ValueError("Amended contract must specify a new version distinct from the current version")

    prev_fp = InstrumentFingerprint(digest=contract.fingerprint())
    tentative = replace(
        contract,
        version=ver,
        terms=updated_terms if updated_terms is not None else contract.terms,
        termination_date=(
            updated_termination_date if updated_termination_date is not None else contract.termination_date
        ),
        contract_structure=(
            contract.contract_structure
            if contract.contract_structure is not ContractStructureType.LISTED_INSTRUMENT
            else ContractStructureType.CONTRACT_REVISION
        ),
    )
    new_fp = InstrumentFingerprint(digest=tentative.fingerprint())
    rev = ContractRevisionRecord(
        revision_id=create_revision_id(contract.contract_id, len(contract.revisions) + 1),
        contract_id=contract.contract_id,
        from_version=contract.version,
        to_version=ver,
        effective_date=effective_date,
        recorded_at=recorded_at,
        reason=reason,
        previous_fingerprint=prev_fp,
        new_fingerprint=new_fp,
        changes=dict(changes or {}),
    )
    return replace(tentative, revisions=(*contract.revisions, rev))


def novate_contract(
    contract: InstrumentContract,
    *,
    formation_date: date,
    new_party_references: Iterable[PartyReference],
    new_contract_id: ContractId | str | None = None,
    agreement_key: str | None = None,
    effective_date: date | None = None,
    clearing_house_id: str | None = None,
    version: str = "1.0.0",
) -> InstrumentContract:
    """Novate or replace ``contract`` under a brand-new ``ContractId`` linked via ``replaces_contract_id``."""
    if not isinstance(contract, InstrumentContract):
        raise TypeError("contract must be an InstrumentContract")
    cid = (
        ContractId(new_contract_id)
        if new_contract_id is not None
        else create_contract_id(
            instrument_id=contract.instrument_reference.instrument_id,
            agreement_key=agreement_key,
            replaces_contract_id=contract.contract_id,
            unique=agreement_key is None,
        )
    )
    if cid == contract.contract_id:
        raise ValueError("Novated contract must have a new contract_id distinct from the replaced contract")

    new_struct = (
        ContractStructureType.CLEARED_BILATERAL_CONTRACT
        if clearing_house_id is not None
        else contract.contract_structure
    )
    new_clearing = (
        ClearingType.CENTRALLY_CLEARED if clearing_house_id is not None else contract.clearing_type
    )
    return InstrumentContract(
        contract_id=cid,
        instrument_reference=contract.instrument_reference,
        formation_date=formation_date,
        effective_date=effective_date or formation_date,
        termination_date=contract.termination_date,
        terms=contract.terms,
        party_references=tuple(new_party_references),
        governing_agreement_reference=contract.governing_agreement_reference,
        master_agreement=contract.master_agreement,
        parent_framework_contract_id=contract.parent_framework_contract_id,
        replaces_contract_id=contract.contract_id,
        version=version,
        contract_structure=new_struct,
        market_type=contract.market_type,
        clearing_type=new_clearing,
        clearing_house_id=clearing_house_id or contract.clearing_house_id,
        metadata=contract.metadata,
    )


def validate_contract(contract: InstrumentContract) -> InstrumentValidationResult:
    """Validate structural coherence of an :class:`InstrumentContract` (Sections 10.1 - 10.3)."""
    if not isinstance(contract, InstrumentContract):
        raise TypeError("contract must be an InstrumentContract")

    issues: list[InstrumentValidationIssue] = []
    cs = contract.contract_structure
    sd = contract.terms.settlement_definition

    # Bilateral / physical agreements require counterparties
    if cs in {
        ContractStructureType.BILATERAL_CONTRACT,
        ContractStructureType.PHYSICAL_CONTRACT,
        ContractStructureType.FRAMEWORK_CONTRACT,
    } and len(contract.party_references) < 2:
        issues.append(
            InstrumentValidationIssue(
                code="CTR_PARTIES_REQUIRED",
                severity=ValidationSeverity.ERROR,
                message=f"{cs.value} requires at least two party_references",
                field_path="party_references",
            )
        )

    # Cleared bilateral requires central clearing & clearing house
    if cs is ContractStructureType.CLEARED_BILATERAL_CONTRACT:
        if contract.clearing_type is not ClearingType.CENTRALLY_CLEARED:
            issues.append(
                InstrumentValidationIssue(
                    code="CTR_CLEARED_TYPE_MISMATCH",
                    severity=ValidationSeverity.ERROR,
                    message="CLEARED_BILATERAL_CONTRACT must have clearing_type=CENTRALLY_CLEARED",
                    field_path="clearing_type",
                )
            )
        if not contract.clearing_house_id:
            issues.append(
                InstrumentValidationIssue(
                    code="CTR_CLEARING_HOUSE_REQUIRED",
                    severity=ValidationSeverity.ERROR,
                    message="CLEARED_BILATERAL_CONTRACT requires clearing_house_id",
                    field_path="clearing_house_id",
                )
            )

    # Multi-leg contract requires multiple legs or obligations
    if cs is ContractStructureType.MULTI_LEG_CONTRACT:
        if len(contract.terms.legs) < 2 and len(contract.terms.obligations) < 2:
            issues.append(
                InstrumentValidationIssue(
                    code="CTR_MULTI_LEG_INSUFFICIENT",
                    severity=ValidationSeverity.ERROR,
                    message="MULTI_LEG_CONTRACT requires at least two legs or contractual obligations",
                    field_path="terms.legs",
                )
            )

    # Physical contract must not declare cash-only settlement without physical obligations
    if cs is ContractStructureType.PHYSICAL_CONTRACT and sd is not None:
        if sd.settlement_method in {"cash", "net_cash", "gross_cash"} and sd.delivery_mechanism is None:
            issues.append(
                InstrumentValidationIssue(
                    code="CTR_PHYSICAL_CASH_ONLY",
                    severity=ValidationSeverity.ERROR,
                    message="PHYSICAL_CONTRACT cannot specify cash-only settlement without a delivery mechanism",
                    field_path="terms.settlement_definition",
                )
            )

    # Listed instrument attribution check (Section 10.3)
    if cs is ContractStructureType.LISTED_INSTRUMENT and contract.party_references:
        issues.append(
            InstrumentValidationIssue(
                code="CTR_LISTED_PARTY_WARNING",
                severity=ValidationSeverity.WARNING,
                message="Listed instruments normally carry counterparties on trades/clearing arrangements rather than the instrument itself",
                field_path="party_references",
            )
        )

    has_errors = any(i.severity is ValidationSeverity.ERROR for i in issues)
    return InstrumentValidationResult(
        is_valid=not has_errors,
        issues=tuple(issues),
        instrument_id=contract.instrument_reference.instrument_id,
    )
