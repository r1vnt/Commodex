"""Incoterms 2020 identifiers and independent bilateral commodity delivery terms.

Provides structured convention definitions for the 11 Incoterms 2020 trade
terms alongside commodity-specific bilateral delivery terminology (such as
in-tank transfer, free in pipe, at-hub, in-warehouse, or in-vault).

Incoterms allocate delivery, carriage, customs, and risk responsibilities; they
do NOT govern transfer of ownership/title or payment terms, which must be
specified separately via :class:`TitleTransferConvention` and payment rules.
No proprietary ICC rulebook text is redistributed by this module.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import cast

from ...calendar.provenance import freeze_audit_value
from .enums import BilateralDeliveryTermType, Incoterm2020, IncotermTransportMode, PartyRole

__all__ = [
    "BilateralDeliveryTerms",
    "Incoterm2020",
    "IncotermConvention",
    "IncotermResponsibilities",
    "IncotermTransportMode",
    "default_incoterm_2020",
]

_SEA_ONLY_INCOTERMS = frozenset(
    {
        Incoterm2020.FAS,
        Incoterm2020.FOB,
        Incoterm2020.CFR,
        Incoterm2020.CIF,
    }
)

_INCOTERM_NAMES: dict[Incoterm2020, str] = {
    Incoterm2020.EXW: "Ex Works",
    Incoterm2020.FCA: "Free Carrier",
    Incoterm2020.CPT: "Carriage Paid To",
    Incoterm2020.CIP: "Carriage and Insurance Paid To",
    Incoterm2020.DAP: "Delivered at Place",
    Incoterm2020.DPU: "Delivered at Place Unloaded",
    Incoterm2020.DDP: "Delivered Duty Paid",
    Incoterm2020.FAS: "Free Alongside Ship",
    Incoterm2020.FOB: "Free on Board",
    Incoterm2020.CFR: "Cost and Freight",
    Incoterm2020.CIF: "Cost, Insurance and Freight",
}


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


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class IncotermResponsibilities:
    """High-level allocation of delivery, carriage, customs, and insurance responsibilities."""

    export_clearance: PartyRole
    import_clearance: PartyRole
    main_carriage: PartyRole
    carriage_insurance: PartyRole | None
    unloading_at_destination: PartyRole
    risk_transfer_point: str


_DEFAULT_RESPONSIBILITIES: dict[Incoterm2020, IncotermResponsibilities] = {
    Incoterm2020.EXW: IncotermResponsibilities(
        export_clearance=PartyRole.BUYER,
        import_clearance=PartyRole.BUYER,
        main_carriage=PartyRole.BUYER,
        carriage_insurance=None,
        unloading_at_destination=PartyRole.BUYER,
        risk_transfer_point="seller_premises",
    ),
    Incoterm2020.FCA: IncotermResponsibilities(
        export_clearance=PartyRole.SELLER,
        import_clearance=PartyRole.BUYER,
        main_carriage=PartyRole.BUYER,
        carriage_insurance=None,
        unloading_at_destination=PartyRole.BUYER,
        risk_transfer_point="handover_to_first_carrier",
    ),
    Incoterm2020.CPT: IncotermResponsibilities(
        export_clearance=PartyRole.SELLER,
        import_clearance=PartyRole.BUYER,
        main_carriage=PartyRole.SELLER,
        carriage_insurance=None,
        unloading_at_destination=PartyRole.BUYER,
        risk_transfer_point="handover_to_first_carrier",
    ),
    Incoterm2020.CIP: IncotermResponsibilities(
        export_clearance=PartyRole.SELLER,
        import_clearance=PartyRole.BUYER,
        main_carriage=PartyRole.SELLER,
        carriage_insurance=PartyRole.SELLER,
        unloading_at_destination=PartyRole.BUYER,
        risk_transfer_point="handover_to_first_carrier",
    ),
    Incoterm2020.DAP: IncotermResponsibilities(
        export_clearance=PartyRole.SELLER,
        import_clearance=PartyRole.BUYER,
        main_carriage=PartyRole.SELLER,
        carriage_insurance=None,
        unloading_at_destination=PartyRole.BUYER,
        risk_transfer_point="arrival_at_named_place_ready_for_unloading",
    ),
    Incoterm2020.DPU: IncotermResponsibilities(
        export_clearance=PartyRole.SELLER,
        import_clearance=PartyRole.BUYER,
        main_carriage=PartyRole.SELLER,
        carriage_insurance=None,
        unloading_at_destination=PartyRole.SELLER,
        risk_transfer_point="unloaded_at_named_place",
    ),
    Incoterm2020.DDP: IncotermResponsibilities(
        export_clearance=PartyRole.SELLER,
        import_clearance=PartyRole.SELLER,
        main_carriage=PartyRole.SELLER,
        carriage_insurance=None,
        unloading_at_destination=PartyRole.BUYER,
        risk_transfer_point="arrival_at_named_place_cleared_for_import",
    ),
    Incoterm2020.FAS: IncotermResponsibilities(
        export_clearance=PartyRole.SELLER,
        import_clearance=PartyRole.BUYER,
        main_carriage=PartyRole.BUYER,
        carriage_insurance=None,
        unloading_at_destination=PartyRole.BUYER,
        risk_transfer_point="alongside_vessel_at_port_of_shipment",
    ),
    Incoterm2020.FOB: IncotermResponsibilities(
        export_clearance=PartyRole.SELLER,
        import_clearance=PartyRole.BUYER,
        main_carriage=PartyRole.BUYER,
        carriage_insurance=None,
        unloading_at_destination=PartyRole.BUYER,
        risk_transfer_point="on_board_vessel_at_port_of_shipment",
    ),
    Incoterm2020.CFR: IncotermResponsibilities(
        export_clearance=PartyRole.SELLER,
        import_clearance=PartyRole.BUYER,
        main_carriage=PartyRole.SELLER,
        carriage_insurance=None,
        unloading_at_destination=PartyRole.BUYER,
        risk_transfer_point="on_board_vessel_at_port_of_shipment",
    ),
    Incoterm2020.CIF: IncotermResponsibilities(
        export_clearance=PartyRole.SELLER,
        import_clearance=PartyRole.BUYER,
        main_carriage=PartyRole.SELLER,
        carriage_insurance=PartyRole.SELLER,
        unloading_at_destination=PartyRole.BUYER,
        risk_transfer_point="on_board_vessel_at_port_of_shipment",
    ),
}


@dataclass(frozen=True, slots=True)
class IncotermConvention:
    """Structured Incoterms 2020 delivery term with named place/port and version.

    Ownership/title transfer and payment terms are explicitly outside the scope
    of Incoterms and are never inferred from this record.
    """

    term: Incoterm2020 | str
    named_place: str
    version: str = "2020"
    responsibilities: IncotermResponsibilities | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        term = Incoterm2020(self.term)
        object.__setattr__(self, "term", term)
        object.__setattr__(self, "named_place", _text(self.named_place, "named_place"))
        object.__setattr__(self, "version", _text(self.version, "version"))
        resp = (
            _DEFAULT_RESPONSIBILITIES[term]
            if self.responsibilities is None
            else self.responsibilities
        )
        if not isinstance(resp, IncotermResponsibilities):
            raise TypeError("responsibilities must be an IncotermResponsibilities")
        object.__setattr__(self, "responsibilities", resp)
        object.__setattr__(self, "parameters", _freeze(self.parameters))

    @property
    def full_name(self) -> str:
        """Return the standard English name for this Incoterm."""
        return _INCOTERM_NAMES[cast(Incoterm2020, self.term)]

    @property
    def transport_mode(self) -> IncotermTransportMode:
        """Return whether this term applies to any transport mode or sea/inland waterway only."""
        return (
            IncotermTransportMode.SEA_AND_INLAND_WATERWAY
            if cast(Incoterm2020, self.term) in _SEA_ONLY_INCOTERMS
            else IncotermTransportMode.ANY_MODE
        )

    @property
    def defines_title_transfer(self) -> bool:
        """Incoterms never determine legal transfer of ownership/title."""
        return False

    @property
    def defines_payment_terms(self) -> bool:
        """Incoterms never determine commercial payment terms."""
        return False

    @property
    def formatted_label(self) -> str:
        return f"{cast(Incoterm2020, self.term).value} {self.named_place} (Incoterms {self.version})"


def default_incoterm_2020(
    term: Incoterm2020 | str,
    named_place: str,
    *,
    parameters: Mapping[str, object] | None = None,
) -> IncotermConvention:
    """Create a standard Incoterms 2020 :class:`IncotermConvention` for ``term`` and ``named_place``."""
    return IncotermConvention(
        term=Incoterm2020(term),
        named_place=named_place,
        version="2020",
        parameters={} if parameters is None else parameters,
    )


@dataclass(frozen=True, slots=True)
class BilateralDeliveryTerms:
    """Commodity-specific bilateral delivery terms defined independently of Incoterms."""

    term_type: BilateralDeliveryTermType | str
    named_location: str
    custom_term_name: str | None = None
    seller_responsibility: str = ""
    buyer_responsibility: str = ""
    description: str = ""
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        tt = BilateralDeliveryTermType(self.term_type)
        object.__setattr__(self, "term_type", tt)
        object.__setattr__(self, "named_location", _text(self.named_location, "named_location"))
        custom = _opt_text(self.custom_term_name, "custom_term_name")
        if tt is BilateralDeliveryTermType.CUSTOM and custom is None:
            raise ValueError("custom_term_name is required when term_type='custom'")
        if tt is not BilateralDeliveryTermType.CUSTOM and custom is not None:
            raise ValueError("custom_term_name is only permitted when term_type='custom'")
        object.__setattr__(self, "custom_term_name", custom)
        for attr in ("seller_responsibility", "buyer_responsibility", "description"):
            if not isinstance(getattr(self, attr), str):
                raise TypeError(f"{attr} must be a string")
        object.__setattr__(self, "parameters", _freeze(self.parameters))
