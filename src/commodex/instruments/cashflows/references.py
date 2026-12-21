"""Typed immutable references for cashflows reusing Base, Lifecycle, and Specifications references."""

from __future__ import annotations

from dataclasses import dataclass

from ..base.types import (
    CalendarReference,
    CashFlowReference,
    ConventionReference,
    InstrumentReference,
    LifecycleReference,
    ObservationReference,
    PartyReference,
    PayoffReference,
    SpecificationReference,
)
from ..specifications.identifiers import _text
from .identifiers import AgreementId, ClearingHouseId, InvoiceId, SettlementId, VenueId

__all__ = (
    # Reused references
    "CashFlowReference",
    "PartyReference",
    "PayoffReference",
    "InstrumentReference",
    "SpecificationReference",
    "ObservationReference",
    "LifecycleReference",
    "CalendarReference",
    "ConventionReference",
    # Cashflow-specific references
    "SettlementReference",
    "InvoiceReference",
    "AgreementReference",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementReference:
    """Reference linking a cashflow to a settlement instruction, clearing house, or settlement event."""

    settlement_id: SettlementId
    settlement_system: str | None = None
    clearing_house_id: ClearingHouseId | None = None
    venue_id: VenueId | None = None
    external_reference: str | None = None

    def __post_init__(self) -> None:
        sid = self.settlement_id if isinstance(self.settlement_id, SettlementId) else SettlementId(str(self.settlement_id))
        object.__setattr__(self, "settlement_id", sid)
        if self.settlement_system is not None:
            object.__setattr__(self, "settlement_system", _text(self.settlement_system, "settlement_system"))
        if self.clearing_house_id is not None and not isinstance(self.clearing_house_id, ClearingHouseId):
            object.__setattr__(self, "clearing_house_id", ClearingHouseId(str(self.clearing_house_id)))
        if self.venue_id is not None and not isinstance(self.venue_id, VenueId):
            object.__setattr__(self, "venue_id", VenueId(str(self.venue_id)))
        if self.external_reference is not None:
            object.__setattr__(self, "external_reference", _text(self.external_reference, "external_reference"))


@dataclass(frozen=True, slots=True, kw_only=True)
class InvoiceReference:
    """Reference linking a cashflow to a commercial provisional/final invoice or credit/debit note."""

    invoice_id: InvoiceId
    invoice_kind: str = "commercial"
    line_item_id: str | None = None
    external_invoice_number: str | None = None

    def __post_init__(self) -> None:
        iid = self.invoice_id if isinstance(self.invoice_id, InvoiceId) else InvoiceId(str(self.invoice_id))
        object.__setattr__(self, "invoice_id", iid)
        object.__setattr__(self, "invoice_kind", _text(self.invoice_kind, "invoice_kind"))
        if self.line_item_id is not None:
            object.__setattr__(self, "line_item_id", _text(self.line_item_id, "line_item_id"))
        if self.external_invoice_number is not None:
            object.__setattr__(
                self, "external_invoice_number", _text(self.external_invoice_number, "external_invoice_number")
            )


@dataclass(frozen=True, slots=True, kw_only=True)
class AgreementReference:
    """Reference to the governing contractual master agreement (e.g. ISDA, EFET, NAESB, MSA, GSA)."""

    agreement_id: AgreementId
    agreement_type: str | None = None
    version: str | None = None

    def __post_init__(self) -> None:
        aid = self.agreement_id if isinstance(self.agreement_id, AgreementId) else AgreementId(str(self.agreement_id))
        object.__setattr__(self, "agreement_id", aid)
        if self.agreement_type is not None:
            object.__setattr__(self, "agreement_type", _text(self.agreement_type, "agreement_type"))
        if self.version is not None:
            object.__setattr__(self, "version", _text(self.version, "version"))
