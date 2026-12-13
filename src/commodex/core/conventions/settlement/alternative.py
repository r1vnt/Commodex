"""Contractual alternative settlement mechanisms, eligibility rules and outcomes.

Covers non-interchangeable alternative discharge mechanisms—including
Alternative Delivery Procedures (ADP), EFP, EFR, EFRP, book transfers,
mutually agreed alternative delivery, cash substitution, and contractual
settlement elections—strictly at the core conventions layer.

Each convention explicitly declares its eligibility rules, venue constraints,
required contractual references, and resulting obligation types. This module
does not submit transactions to exchanges and never permits electing an
alternative mechanism unless all applicable contractual requirements are met.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from types import MappingProxyType
from typing import cast

from ...calendar.provenance import freeze_audit_value
from ..types import (
    ConventionId,
    ConventionMetadata,
    ConventionVersion,
    EffectivePeriod,
)
from .enums import SettlementEvent, SettlementMethod
from .types import (
    CashObligation,
    PhysicalObligation,
    SettlementAdjustment,
    SettlementContext,
    SettlementConvention,
    SettlementElection,
    SettlementInstruction,
    SettlementObligation,
    SettlementReference,
    SettlementResult,
)

__all__ = [
    "AlternativeEligibilityRule",
    "AlternativeObligationOutcome",
    "AlternativeReferenceRequirement",
    "AlternativeSettlementConvention",
    "AlternativeSettlementMechanism",
    "AlternativeSettlementRequest",
    "default_alternative_convention",
    "evaluate_alternative_settlement",
    "validate_alternative_eligibility",
]

_CASH_METHODS = frozenset(
    {
        SettlementMethod.CASH,
        SettlementMethod.NET_CASH,
        SettlementMethod.GROSS_CASH,
    }
)

_PHYSICAL_METHODS = frozenset(
    {
        SettlementMethod.PHYSICAL,
        SettlementMethod.NET_PHYSICAL,
        SettlementMethod.GROSS_PHYSICAL,
    }
)


class AlternativeSettlementMechanism(StrEnum):
    """Non-interchangeable contractual alternative settlement mechanisms."""

    ALTERNATIVE_DELIVERY_PROCEDURE = "alternative_delivery_procedure"
    """Exchange-governed ADP discharging physical futures delivery on agreed bilateral terms."""

    EXCHANGE_FOR_PHYSICAL = "exchange_for_physical"
    """EFP: exchange of a futures position for a related physical commodity position."""

    EXCHANGE_FOR_RISK = "exchange_for_risk"
    """EFR: exchange of a futures position for a related OTC swap or derivative risk position."""

    EXCHANGE_FOR_RELATED_POSITIONS = "exchange_for_related_positions"
    """EFRP: venue-governed exchange of futures for an eligible related position."""

    BOOK_TRANSFER = "book_transfer"
    """Title or entitlement transfer across books without physical movement."""

    MUTUALLY_AGREED_ALTERNATIVE_DELIVERY = "mutually_agreed_alternative_delivery"
    """Bilateral contractual agreement modifying delivery point, timing, or discharge terms."""

    CASH_SUBSTITUTION = "cash_substitution"
    """Contractually authorised monetary payment substituting for physical delivery."""

    CONTRACTUAL_SETTLEMENT_ELECTION = "contractual_settlement_election"
    """Formal exercise of a contractual right to elect an authorised settlement method."""


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_date(value: object, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact date")
    return value


def _exact_bool(value: object, name: str) -> bool:
    if type(value) is not bool:
        raise TypeError(f"{name} must be a bool")
    return value


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


def _str_frozenset(values: Iterable[str], name: str) -> frozenset[str]:
    if isinstance(values, str):
        raise TypeError(f"{name} must be a collection of strings")
    return frozenset(_text(item, name) for item in values)


@dataclass(frozen=True, slots=True)
class AlternativeEligibilityRule:
    """Contractual and venue-specific preconditions for an alternative settlement mechanism."""

    requires_mutual_consent: bool = True
    requires_venue_rule_authorisation: bool = False
    allowed_venues: Iterable[str] = ()
    requires_related_position: bool = False
    requires_clearing_house_release: bool = False
    election_deadline: date | None = None
    allowed_electing_parties: Iterable[str] = ()
    allowed_base_methods: Iterable[SettlementMethod | str] = ()
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _exact_bool(self.requires_mutual_consent, "requires_mutual_consent")
        _exact_bool(self.requires_venue_rule_authorisation, "requires_venue_rule_authorisation")
        object.__setattr__(
            self, "allowed_venues", _str_frozenset(self.allowed_venues, "allowed_venues")
        )
        _exact_bool(self.requires_related_position, "requires_related_position")
        _exact_bool(self.requires_clearing_house_release, "requires_clearing_house_release")
        if self.election_deadline is not None:
            _exact_date(self.election_deadline, "election_deadline")
        object.__setattr__(
            self,
            "allowed_electing_parties",
            _str_frozenset(self.allowed_electing_parties, "allowed_electing_parties"),
        )
        if isinstance(self.allowed_base_methods, str):
            raise TypeError("allowed_base_methods must be a collection of SettlementMethod")
        object.__setattr__(
            self,
            "allowed_base_methods",
            frozenset(SettlementMethod(m) for m in self.allowed_base_methods),
        )
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class AlternativeReferenceRequirement:
    """Contractual or venue reference that must accompany an alternative settlement request."""

    reference_name: str
    mandatory: bool = True
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "reference_name", _text(self.reference_name, "reference_name"))
        _exact_bool(self.mandatory, "mandatory")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


@dataclass(frozen=True, slots=True)
class AlternativeObligationOutcome:
    """Resulting obligation types and discharge semantics of an alternative mechanism."""

    resulting_method: SettlementMethod | str
    allows_cash_obligations: bool = True
    allows_physical_obligations: bool = False
    requires_cash_obligation: bool = False
    requires_physical_obligation: bool = False
    extinguishes_original_obligation: bool = True
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "resulting_method", SettlementMethod(self.resulting_method))
        _exact_bool(self.allows_cash_obligations, "allows_cash_obligations")
        _exact_bool(self.allows_physical_obligations, "allows_physical_obligations")
        _exact_bool(self.requires_cash_obligation, "requires_cash_obligation")
        _exact_bool(self.requires_physical_obligation, "requires_physical_obligation")
        _exact_bool(self.extinguishes_original_obligation, "extinguishes_original_obligation")
        if not self.allows_cash_obligations and not self.allows_physical_obligations:
            raise ValueError(
                "AlternativeObligationOutcome must allow cash obligations, physical obligations, or both"
            )
        if self.requires_cash_obligation and not self.allows_cash_obligations:
            raise ValueError("requires_cash_obligation cannot be True when cash obligations are disallowed")
        if self.requires_physical_obligation and not self.allows_physical_obligations:
            raise ValueError(
                "requires_physical_obligation cannot be True when physical obligations are disallowed"
            )
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


@dataclass(frozen=True, slots=True)
class AlternativeSettlementConvention:
    """Declarative convention for a specific alternative settlement mechanism."""

    convention_id: ConventionId | str
    version: ConventionVersion | str
    mechanism: AlternativeSettlementMechanism | str
    eligibility: AlternativeEligibilityRule
    outcome: AlternativeObligationOutcome
    required_references: Iterable[AlternativeReferenceRequirement | str] = ()
    venue_id: str | None = None
    event: SettlementEvent | str = SettlementEvent.FINAL_SETTLEMENT
    calendar_id: str | None = None
    effective_period: EffectivePeriod = EffectivePeriod()
    metadata: ConventionMetadata = ConventionMetadata()
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        object.__setattr__(self, "version", ConventionVersion(self.version))
        object.__setattr__(self, "mechanism", AlternativeSettlementMechanism(self.mechanism))
        if not isinstance(self.eligibility, AlternativeEligibilityRule):
            raise TypeError("eligibility must be an AlternativeEligibilityRule")
        if not isinstance(self.outcome, AlternativeObligationOutcome):
            raise TypeError("outcome must be an AlternativeObligationOutcome")
        if isinstance(self.required_references, str):
            raise TypeError("required_references must be an iterable of requirements")
        reqs: list[AlternativeReferenceRequirement] = []
        seen: set[str] = set()
        for item in self.required_references:
            req = AlternativeReferenceRequirement(item) if isinstance(item, str) else item
            if not isinstance(req, AlternativeReferenceRequirement):
                raise TypeError(
                    "required_references must contain AlternativeReferenceRequirement or str items"
                )
            if req.reference_name in seen:
                raise ValueError(f"Duplicate reference requirement {req.reference_name!r}")
            seen.add(req.reference_name)
            reqs.append(req)
        object.__setattr__(self, "required_references", tuple(reqs))

        venue = _opt_text(self.venue_id, "venue_id")
        allowed_venues = cast(frozenset[str], self.eligibility.allowed_venues)
        if venue is not None and allowed_venues and venue not in allowed_venues:
            raise ValueError(
                f"venue_id {venue!r} is not in eligibility.allowed_venues"
            )
        object.__setattr__(self, "venue_id", venue)
        object.__setattr__(self, "event", SettlementEvent(self.event))
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        if not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        if not isinstance(self.metadata, ConventionMetadata):
            raise TypeError("metadata must be ConventionMetadata")
        object.__setattr__(self, "parameters", _freeze(self.parameters))

    @property
    def reference(self) -> SettlementReference:
        """Return the versioned :class:`SettlementReference` for this convention."""
        return SettlementReference(self.convention_id, self.version)

    @property
    def mandatory_reference_names(self) -> frozenset[str]:
        """Return all mandatory reference names required by this convention."""
        return frozenset(
            req.reference_name
            for req in self.required_references
            if req.mandatory
        )

    def to_settlement_convention(self) -> SettlementConvention:
        """Project to a core :class:`SettlementConvention` for registry interoperability."""
        merged_params: dict[str, object] = dict(self.parameters)
        merged_params.update(
            {
                "alternative_mechanism": cast(AlternativeSettlementMechanism, self.mechanism).value,
                "requires_mutual_consent": self.eligibility.requires_mutual_consent,
                "requires_venue_rule_authorisation": self.eligibility.requires_venue_rule_authorisation,
                "mandatory_references": tuple(sorted(self.mandatory_reference_names)),
                "extinguishes_original_obligation": self.outcome.extinguishes_original_obligation,
            }
        )
        if self.venue_id is not None:
            merged_params["venue_id"] = self.venue_id
        return SettlementConvention(
            convention_id=self.convention_id,
            version=self.version,
            method=self.outcome.resulting_method,
            event=self.event,
            calendar_id=self.calendar_id,
            effective_period=self.effective_period,
            metadata=self.metadata,
            parameters=merged_params,
        )


@dataclass(frozen=True, slots=True)
class AlternativeSettlementRequest:
    """Contractual request and evidence references for invoking an alternative mechanism."""

    request_id: str
    contract_id: str
    mechanism: AlternativeSettlementMechanism | str
    request_date: date
    initiating_party_id: str
    counterparty_id: str
    base_method: SettlementMethod | str
    references: Mapping[str, str] = field(default_factory=dict)
    venue_id: str | None = None
    mutual_consent_obtained: bool = False
    related_position_id: str | None = None
    clearing_house_released: bool = False
    election: SettlementElection | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "request_id", _text(self.request_id, "request_id"))
        object.__setattr__(self, "contract_id", _text(self.contract_id, "contract_id"))
        object.__setattr__(self, "mechanism", AlternativeSettlementMechanism(self.mechanism))
        _exact_date(self.request_date, "request_date")
        object.__setattr__(
            self, "initiating_party_id", _text(self.initiating_party_id, "initiating_party_id")
        )
        object.__setattr__(self, "counterparty_id", _text(self.counterparty_id, "counterparty_id"))
        object.__setattr__(self, "base_method", SettlementMethod(self.base_method))
        if not isinstance(self.references, Mapping):
            raise TypeError("references must be a mapping of reference names to values")
        cleaned_refs: dict[str, str] = {}
        for k, v in self.references.items():
            cleaned_refs[_text(k, "reference name")] = _text(v, f"reference {k!r}")
        object.__setattr__(self, "references", MappingProxyType(cleaned_refs))
        object.__setattr__(self, "venue_id", _opt_text(self.venue_id, "venue_id"))
        _exact_bool(self.mutual_consent_obtained, "mutual_consent_obtained")
        object.__setattr__(
            self,
            "related_position_id",
            _opt_text(self.related_position_id, "related_position_id"),
        )
        _exact_bool(self.clearing_house_released, "clearing_house_released")
        if self.election is not None and not isinstance(self.election, SettlementElection):
            raise TypeError("election must be a SettlementElection")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


def default_alternative_convention(
    mechanism: AlternativeSettlementMechanism | str,
    *,
    convention_id: ConventionId | str | None = None,
    version: ConventionVersion | str = "1",
    venue_id: str | None = None,
    allowed_venues: Iterable[str] = (),
    election_deadline: date | None = None,
    calendar_id: str | None = None,
    effective_period: EffectivePeriod = EffectivePeriod(),
    metadata: ConventionMetadata = ConventionMetadata(),
    parameters: Mapping[str, object] | None = None,
) -> AlternativeSettlementConvention:
    """Build a canonical :class:`AlternativeSettlementConvention` with mechanism-specific rules."""
    mech = AlternativeSettlementMechanism(mechanism)
    cid = convention_id if convention_id is not None else f"ALT-{mech.value.upper()}"
    params = {} if parameters is None else parameters
    venues = tuple(allowed_venues) if allowed_venues else ((venue_id,) if venue_id is not None else ())

    if mech is AlternativeSettlementMechanism.ALTERNATIVE_DELIVERY_PROCEDURE:
        return AlternativeSettlementConvention(
            convention_id=cid,
            version=version,
            mechanism=mech,
            venue_id=venue_id,
            eligibility=AlternativeEligibilityRule(
                requires_mutual_consent=True,
                requires_venue_rule_authorisation=True,
                allowed_venues=venues,
                requires_clearing_house_release=True,
                election_deadline=election_deadline,
                allowed_base_methods=(
                    SettlementMethod.PHYSICAL,
                    SettlementMethod.NET_PHYSICAL,
                    SettlementMethod.GROSS_PHYSICAL,
                ),
            ),
            required_references=(
                AlternativeReferenceRequirement(
                    "exchange_rule_reference",
                    description="Applicable exchange ADP rule reference",
                ),
                AlternativeReferenceRequirement(
                    "adp_agreement_reference",
                    description="Bilateral ADP agreement identifier",
                ),
                AlternativeReferenceRequirement(
                    "clearing_house_release_reference",
                    description="Confirmation releasing the clearing house from delivery obligations",
                ),
            ),
            outcome=AlternativeObligationOutcome(
                resulting_method=SettlementMethod.HYBRID,
                allows_cash_obligations=True,
                allows_physical_obligations=True,
                requires_physical_obligation=False,
                extinguishes_original_obligation=True,
                description="Replaces exchange physical delivery with agreed bilateral discharge obligations",
            ),
            calendar_id=calendar_id,
            effective_period=effective_period,
            metadata=metadata,
            parameters=params,
        )

    if mech is AlternativeSettlementMechanism.EXCHANGE_FOR_PHYSICAL:
        return AlternativeSettlementConvention(
            convention_id=cid,
            version=version,
            mechanism=mech,
            venue_id=venue_id,
            eligibility=AlternativeEligibilityRule(
                requires_mutual_consent=True,
                requires_venue_rule_authorisation=True,
                allowed_venues=venues,
                requires_related_position=True,
                election_deadline=election_deadline,
            ),
            required_references=(
                AlternativeReferenceRequirement("exchange_rule_reference"),
                AlternativeReferenceRequirement("futures_position_id"),
                AlternativeReferenceRequirement("related_physical_position_id"),
                AlternativeReferenceRequirement("counterparty_consent_reference"),
            ),
            outcome=AlternativeObligationOutcome(
                resulting_method=SettlementMethod.HYBRID,
                allows_cash_obligations=True,
                allows_physical_obligations=True,
                requires_physical_obligation=True,
                extinguishes_original_obligation=True,
                description="Exchanges futures position for a bona fide physical commodity obligation",
            ),
            calendar_id=calendar_id,
            effective_period=effective_period,
            metadata=metadata,
            parameters=params,
        )

    if mech is AlternativeSettlementMechanism.EXCHANGE_FOR_RISK:
        return AlternativeSettlementConvention(
            convention_id=cid,
            version=version,
            mechanism=mech,
            venue_id=venue_id,
            eligibility=AlternativeEligibilityRule(
                requires_mutual_consent=True,
                requires_venue_rule_authorisation=True,
                allowed_venues=venues,
                requires_related_position=True,
                election_deadline=election_deadline,
            ),
            required_references=(
                AlternativeReferenceRequirement("exchange_rule_reference"),
                AlternativeReferenceRequirement("futures_position_id"),
                AlternativeReferenceRequirement("related_otc_risk_position_id"),
                AlternativeReferenceRequirement("counterparty_consent_reference"),
            ),
            outcome=AlternativeObligationOutcome(
                resulting_method=SettlementMethod.CASH,
                allows_cash_obligations=True,
                allows_physical_obligations=False,
                requires_cash_obligation=True,
                extinguishes_original_obligation=True,
                description="Exchanges futures position for a related OTC financial risk position",
            ),
            calendar_id=calendar_id,
            effective_period=effective_period,
            metadata=metadata,
            parameters=params,
        )

    if mech is AlternativeSettlementMechanism.EXCHANGE_FOR_RELATED_POSITIONS:
        return AlternativeSettlementConvention(
            convention_id=cid,
            version=version,
            mechanism=mech,
            venue_id=venue_id,
            eligibility=AlternativeEligibilityRule(
                requires_mutual_consent=True,
                requires_venue_rule_authorisation=True,
                allowed_venues=venues,
                requires_related_position=True,
                election_deadline=election_deadline,
            ),
            required_references=(
                AlternativeReferenceRequirement("exchange_rule_reference"),
                AlternativeReferenceRequirement("futures_position_id"),
                AlternativeReferenceRequirement("related_position_id"),
                AlternativeReferenceRequirement("related_position_type"),
                AlternativeReferenceRequirement("counterparty_consent_reference"),
            ),
            outcome=AlternativeObligationOutcome(
                resulting_method=SettlementMethod.HYBRID,
                allows_cash_obligations=True,
                allows_physical_obligations=True,
                extinguishes_original_obligation=True,
                description="Venue-governed exchange of futures for an eligible related position",
            ),
            calendar_id=calendar_id,
            effective_period=effective_period,
            metadata=metadata,
            parameters=params,
        )

    if mech is AlternativeSettlementMechanism.BOOK_TRANSFER:
        return AlternativeSettlementConvention(
            convention_id=cid,
            version=version,
            mechanism=mech,
            venue_id=venue_id,
            eligibility=AlternativeEligibilityRule(
                requires_mutual_consent=True,
                requires_venue_rule_authorisation=False,
                election_deadline=election_deadline,
                allowed_base_methods=(
                    SettlementMethod.PHYSICAL,
                    SettlementMethod.NET_PHYSICAL,
                    SettlementMethod.GROSS_PHYSICAL,
                ),
            ),
            required_references=(
                AlternativeReferenceRequirement("book_transfer_reference"),
                AlternativeReferenceRequirement("custodian_or_hub_id"),
                AlternativeReferenceRequirement("counterparty_consent_reference"),
            ),
            outcome=AlternativeObligationOutcome(
                resulting_method=SettlementMethod.PHYSICAL,
                allows_cash_obligations=True,
                allows_physical_obligations=True,
                requires_physical_obligation=True,
                extinguishes_original_obligation=True,
                description="Discharges physical delivery via entitlement transfer across books",
            ),
            calendar_id=calendar_id,
            effective_period=effective_period,
            metadata=metadata,
            parameters=params,
        )

    if mech is AlternativeSettlementMechanism.MUTUALLY_AGREED_ALTERNATIVE_DELIVERY:
        return AlternativeSettlementConvention(
            convention_id=cid,
            version=version,
            mechanism=mech,
            venue_id=venue_id,
            eligibility=AlternativeEligibilityRule(
                requires_mutual_consent=True,
                requires_venue_rule_authorisation=False,
                election_deadline=election_deadline,
                allowed_base_methods=(
                    SettlementMethod.PHYSICAL,
                    SettlementMethod.NET_PHYSICAL,
                    SettlementMethod.GROSS_PHYSICAL,
                    SettlementMethod.HYBRID,
                ),
            ),
            required_references=(
                AlternativeReferenceRequirement("bilateral_amendment_reference"),
                AlternativeReferenceRequirement("counterparty_consent_reference"),
            ),
            outcome=AlternativeObligationOutcome(
                resulting_method=SettlementMethod.HYBRID,
                allows_cash_obligations=True,
                allows_physical_obligations=True,
                requires_physical_obligation=True,
                extinguishes_original_obligation=True,
                description="Modified physical delivery and any agreed monetary differential",
            ),
            calendar_id=calendar_id,
            effective_period=effective_period,
            metadata=metadata,
            parameters=params,
        )

    if mech is AlternativeSettlementMechanism.CASH_SUBSTITUTION:
        return AlternativeSettlementConvention(
            convention_id=cid,
            version=version,
            mechanism=mech,
            venue_id=venue_id,
            eligibility=AlternativeEligibilityRule(
                requires_mutual_consent=True,
                requires_venue_rule_authorisation=False,
                election_deadline=election_deadline,
                allowed_base_methods=(
                    SettlementMethod.PHYSICAL,
                    SettlementMethod.NET_PHYSICAL,
                    SettlementMethod.GROSS_PHYSICAL,
                    SettlementMethod.HYBRID,
                ),
            ),
            required_references=(
                AlternativeReferenceRequirement("cash_substitution_basis_reference"),
                AlternativeReferenceRequirement("substitution_price_reference"),
            ),
            outcome=AlternativeObligationOutcome(
                resulting_method=SettlementMethod.CASH,
                allows_cash_obligations=True,
                allows_physical_obligations=False,
                requires_cash_obligation=True,
                extinguishes_original_obligation=True,
                description="Monetary payment extinguishing the original physical delivery obligation",
            ),
            calendar_id=calendar_id,
            effective_period=effective_period,
            metadata=metadata,
            parameters=params,
        )

    # AlternativeSettlementMechanism.CONTRACTUAL_SETTLEMENT_ELECTION
    return AlternativeSettlementConvention(
        convention_id=cid,
        version=version,
        mechanism=mech,
        venue_id=venue_id,
        eligibility=AlternativeEligibilityRule(
            requires_mutual_consent=False,
            requires_venue_rule_authorisation=False,
            election_deadline=election_deadline,
            allowed_base_methods=(SettlementMethod.OPTIONAL,),
        ),
        required_references=(
            AlternativeReferenceRequirement("contract_election_clause_reference"),
            AlternativeReferenceRequirement("election_notice_reference"),
        ),
        outcome=AlternativeObligationOutcome(
            resulting_method=SettlementMethod.OPTIONAL,
            allows_cash_obligations=True,
            allows_physical_obligations=True,
            extinguishes_original_obligation=True,
            description="Discharge obligations governed by the contractually elected settlement method",
        ),
        calendar_id=calendar_id,
        effective_period=effective_period,
        metadata=metadata,
        parameters=params,
    )


def validate_alternative_eligibility(
    convention: AlternativeSettlementConvention,
    request: AlternativeSettlementRequest,
) -> None:
    """Enforce all eligibility, venue, consent, deadline, and reference requirements."""
    if not isinstance(convention, AlternativeSettlementConvention):
        raise TypeError("convention must be an AlternativeSettlementConvention")
    if not isinstance(request, AlternativeSettlementRequest):
        raise TypeError("request must be an AlternativeSettlementRequest")

    if request.mechanism is not convention.mechanism:
        raise ValueError(
            f"Mechanism mismatch: request specifies {request.mechanism.value!r} but convention "
            f"governs {convention.mechanism.value!r}; alternative mechanisms are not interchangeable"
        )

    rule = convention.eligibility
    allowed_base = cast(frozenset[SettlementMethod], rule.allowed_base_methods)
    if allowed_base and request.base_method not in allowed_base:
        permitted = ", ".join(sorted(m.value for m in allowed_base))
        raise ValueError(
            f"Base settlement method {request.base_method.value!r} is not eligible for "
            f"{convention.mechanism.value!r}; allowed base methods: [{permitted}]"
        )

    if rule.requires_venue_rule_authorisation:
        if request.venue_id is None:
            raise ValueError(
                f"{convention.mechanism.value!r} requires a venue_id authorised under venue rules"
            )
    if convention.venue_id is not None and request.venue_id != convention.venue_id:
        raise ValueError(
            f"Request venue_id {request.venue_id!r} does not match convention venue {convention.venue_id!r}"
        )
    allowed_venues = cast(frozenset[str], rule.allowed_venues)
    if allowed_venues and request.venue_id not in allowed_venues:
        permitted_venues = ", ".join(sorted(allowed_venues))
        raise ValueError(
            f"Venue {request.venue_id!r} is not permitted for {convention.mechanism.value!r}; "
            f"allowed venues: [{permitted_venues}]"
        )

    if rule.requires_mutual_consent and not request.mutual_consent_obtained:
        raise ValueError(
            f"{convention.mechanism.value!r} requires mutual counterparty consent"
        )

    if rule.requires_related_position and request.related_position_id is None:
        raise ValueError(
            f"{convention.mechanism.value!r} requires a related_position_id"
        )

    if rule.requires_clearing_house_release and not request.clearing_house_released:
        raise ValueError(
            f"{convention.mechanism.value!r} requires clearing house release confirmation"
        )

    allowed_parties = cast(frozenset[str], rule.allowed_electing_parties)
    if allowed_parties and request.initiating_party_id not in allowed_parties:
        raise ValueError(
            f"Party {request.initiating_party_id!r} is not authorised to initiate "
            f"{convention.mechanism.value!r}"
        )

    if rule.election_deadline is not None and request.request_date > rule.election_deadline:
        raise ValueError(
            f"Request date {request.request_date.isoformat()} exceeds contractual deadline "
            f"{rule.election_deadline.isoformat()}"
        )

    if convention.outcome.resulting_method is SettlementMethod.OPTIONAL and request.election is None:
        raise ValueError(
            f"{convention.mechanism.value!r} requires a SettlementElection specifying the elected method"
        )

    missing_refs = sorted(
        ref_name
        for ref_name in convention.mandatory_reference_names
        if ref_name not in request.references
    )
    if missing_refs:
        raise ValueError(
            f"Missing mandatory contractual references for {convention.mechanism.value!r}: "
            f"{', '.join(missing_refs)}"
        )


def evaluate_alternative_settlement(
    convention: AlternativeSettlementConvention,
    *,
    request: AlternativeSettlementRequest,
    settlement_date: date,
    obligations: Iterable[SettlementObligation] = (),
    instructions: Iterable[SettlementInstruction] = (),
    adjustments: Iterable[SettlementAdjustment] = (),
    context: SettlementContext | None = None,
    metadata: Mapping[str, object] | None = None,
) -> SettlementResult:
    """Validate eligibility and resulting obligations, returning a :class:`SettlementResult`."""
    validate_alternative_eligibility(convention, request)
    if context is not None and not isinstance(context, SettlementContext):
        raise TypeError("context must be a SettlementContext")
    due = _exact_date(settlement_date, "settlement_date")

    ob_tuple = tuple(obligations)
    if not all(isinstance(ob, SettlementObligation) for ob in ob_tuple):
        raise TypeError("obligations must contain SettlementObligation instances")

    has_cash = any(isinstance(ob, CashObligation) for ob in ob_tuple)
    has_physical = any(isinstance(ob, PhysicalObligation) for ob in ob_tuple)
    outcome = convention.outcome

    if has_cash and not outcome.allows_cash_obligations:
        raise ValueError(
            f"CashObligation is not permitted for alternative mechanism {convention.mechanism.value!r}"
        )
    if has_physical and not outcome.allows_physical_obligations:
        raise ValueError(
            f"PhysicalObligation is not permitted for alternative mechanism {convention.mechanism.value!r}"
        )
    if outcome.requires_cash_obligation and not has_cash:
        raise ValueError(
            f"Alternative mechanism {convention.mechanism.value!r} requires at least one CashObligation"
        )
    if outcome.requires_physical_obligation and not has_physical:
        raise ValueError(
            f"Alternative mechanism {convention.mechanism.value!r} requires at least one PhysicalObligation"
        )

    resolved_method = (
        request.election.elected_method
        if request.election is not None
        else outcome.resulting_method
    )
    if resolved_method in _CASH_METHODS and has_physical:
        raise ValueError(
            f"Elected method {resolved_method.value!r} cannot include PhysicalObligation records"
        )
    if resolved_method in _PHYSICAL_METHODS and has_cash and not outcome.allows_cash_obligations:
        raise ValueError(
            f"Elected method {resolved_method.value!r} cannot include CashObligation records"
        )

    meta: dict[str, object] = {} if metadata is None else dict(metadata)
    meta.update(
        {
            "alternative_mechanism": cast(AlternativeSettlementMechanism, convention.mechanism).value,
            "request_id": request.request_id,
            "extinguishes_original_obligation": outcome.extinguishes_original_obligation,
            "supplied_references": dict(request.references),
        }
    )
    if request.venue_id is not None:
        meta["venue_id"] = request.venue_id
    if request.related_position_id is not None:
        meta["related_position_id"] = request.related_position_id

    return SettlementResult(
        convention_id=convention.convention_id,
        reference_version=convention.version,
        event=convention.event,
        method=resolved_method,
        settlement_date=due,
        obligations=ob_tuple,
        adjustments=tuple(adjustments),
        instructions=tuple(instructions),
        election=request.election,
        is_provisional=False,
        settlement_period=context.settlement_period if context is not None else None,
        metadata=meta,
    )
