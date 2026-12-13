"""Unified immutable contractual commercial-terms specification for physical and OTC contracts."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import cast

from ....core.calendar.provenance import freeze_audit_value
from ..identifiers import _text
from .capacity_rights import CapacityRightsSpecification
from .delivery_terms import ContractualDeliveryTerms
from .disruption import DisruptionPolicySpecification
from .documentation import DocumentaryRequirementsSpecification
from .location_optionality import LocationOptionalitySpecification
from .make_up_rights import MakeUpRightsSpecification
from .payment_terms import ContractualPaymentTerms
from .quality_optionality import QualityOptionalitySpecification
from .quantity_optionality import QuantityOptionalitySpecification
from .storage_rights import StorageRightsSpecification
from .swing import SwingRightsSpecification
from .take_or_pay import TakeOrPaySpecification
from .termination import TerminationSpecification
from .validation import validate_contractual_specification

__all__ = [
    "ContractualSpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


@dataclass(frozen=True, slots=True, kw_only=True)
class ContractualSpecification:
    """Declarative commercial terms for physical and OTC commodity contracts.

    Composes delivery, payment, optionality (quantity/quality/location), take-or-pay,
    make-up, swing, storage, capacity, termination, disruption, and documentary terms
    referencing Core conventions. Does not perform contract optimisation, legal
    interpretation, or operational nominations.
    """

    delivery_terms: ContractualDeliveryTerms | None = None
    payment_terms: ContractualPaymentTerms | None = None
    quantity_optionality: QuantityOptionalitySpecification | None = None
    quality_optionality: QualityOptionalitySpecification | None = None
    location_optionality: LocationOptionalitySpecification | None = None
    take_or_pay: TakeOrPaySpecification | None = None
    make_up_rights: MakeUpRightsSpecification | None = None
    swing: SwingRightsSpecification | None = None
    storage_rights: StorageRightsSpecification | None = None
    capacity_rights: CapacityRightsSpecification | None = None
    termination: TerminationSpecification | None = None
    disruption: DisruptionPolicySpecification | None = None
    documentation: DocumentaryRequirementsSpecification | None = None
    governing_law_jurisdiction: str | None = None
    master_agreement_reference: str | None = None
    convention_references: tuple[str, ...] = ()
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "governing_law_jurisdiction",
            _opt_text(self.governing_law_jurisdiction, "governing_law_jurisdiction"),
        )
        object.__setattr__(
            self,
            "master_agreement_reference",
            _opt_text(self.master_agreement_reference, "master_agreement_reference"),
        )
        refs = tuple(dict.fromkeys(_text(r, "convention_references[]") for r in self.convention_references))
        object.__setattr__(self, "convention_references", refs)
        if not isinstance(self.metadata, Mapping):
            raise TypeError("metadata must be a Mapping")
        object.__setattr__(self, "metadata", cast(Mapping[str, object], freeze_audit_value(self.metadata)))
        self.validate()

    def validate(self) -> None:
        validate_contractual_specification(self)

    @property
    def has_optionality(self) -> bool:
        return any(
            x is not None
            for x in (
                self.quantity_optionality,
                self.quality_optionality,
                self.location_optionality,
                self.swing,
                self.make_up_rights,
                self.storage_rights,
            )
        )

    @property
    def referenced_conventions(self) -> tuple[str, ...]:
        refs: list[str] = list(self.convention_references)
        for comp in (
            self.delivery_terms,
            self.payment_terms,
            self.quantity_optionality,
            self.quality_optionality,
            self.location_optionality,
            self.take_or_pay,
            self.make_up_rights,
            self.swing,
            self.storage_rights,
            self.capacity_rights,
            self.termination,
            self.disruption,
            self.documentation,
        ):
            if comp is not None and comp.convention_id is not None:
                refs.append(comp.convention_id)
        if self.quantity_optionality and self.quantity_optionality.carry_forward:
            cid = self.quantity_optionality.carry_forward.convention_id
            if cid is not None:
                refs.append(cid)
        if self.storage_rights and self.storage_rights.ratchet_curve_convention_id:
            refs.append(self.storage_rights.ratchet_curve_convention_id)
        if self.capacity_rights and self.capacity_rights.tariff_convention_id:
            refs.append(self.capacity_rights.tariff_convention_id)
        if self.termination and self.termination.close_out_valuation_convention_id:
            refs.append(self.termination.close_out_valuation_convention_id)
        return tuple(dict.fromkeys(refs))

    @property
    def referenced_calendars(self) -> tuple[str, ...]:
        cals: list[str] = []
        if self.delivery_terms and self.delivery_terms.delivery_calendar_id:
            cals.append(self.delivery_terms.delivery_calendar_id)
        if self.payment_terms and self.payment_terms.payment_calendar_id:
            cals.append(self.payment_terms.payment_calendar_id)
        if self.swing and self.swing.nomination_calendar_id:
            cals.append(self.swing.nomination_calendar_id)
        if self.storage_rights and self.storage_rights.storage_calendar_id:
            cals.append(self.storage_rights.storage_calendar_id)
        if self.capacity_rights and self.capacity_rights.operational_calendar_id:
            cals.append(self.capacity_rights.operational_calendar_id)
        return tuple(dict.fromkeys(cals))

    @property
    def referenced_locations(self) -> tuple[str, ...]:
        locs: list[str] = []
        if self.delivery_terms is not None:
            locs.append(self.delivery_terms.location_id)
        if self.location_optionality is not None:
            locs.append(self.location_optionality.primary_location_id)
            locs.extend(opt.location_id for opt in self.location_optionality.alternative_locations)
        if self.storage_rights is not None:
            locs.append(self.storage_rights.facility_id)
        if self.capacity_rights is not None:
            if self.capacity_rights.entry_point_id is not None:
                locs.append(self.capacity_rights.entry_point_id)
            if self.capacity_rights.exit_point_id is not None:
                locs.append(self.capacity_rights.exit_point_id)
        return tuple(dict.fromkeys(locs))
