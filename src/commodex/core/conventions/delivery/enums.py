"""Enumerated vocabularies for contractual physical commodity delivery conventions."""

from __future__ import annotations

from enum import StrEnum

__all__ = [
    "BilateralDeliveryTermType",
    "DocumentCategory",
    "ImbalanceTreatment",
    "Incoterm2020",
    "IncotermTransportMode",
    "LocationType",
    "PartyRole",
    "RiskTransferTrigger",
    "SubstitutionScope",
    "TitleTransferTrigger",
    "ToleranceOptionHolder",
]


class Incoterm2020(StrEnum):
    """Standard Incoterms 2020 trade term identifiers."""

    EXW = "EXW"
    """Ex Works."""

    FCA = "FCA"
    """Free Carrier."""

    CPT = "CPT"
    """Carriage Paid To."""

    CIP = "CIP"
    """Carriage and Insurance Paid To."""

    DAP = "DAP"
    """Delivered at Place."""

    DPU = "DPU"
    """Delivered at Place Unloaded."""

    DDP = "DDP"
    """Delivered Duty Paid."""

    FAS = "FAS"
    """Free Alongside Ship."""

    FOB = "FOB"
    """Free on Board."""

    CFR = "CFR"
    """Cost and Freight."""

    CIF = "CIF"
    """Cost, Insurance and Freight."""


class IncotermTransportMode(StrEnum):
    """Transport scope applicable to an Incoterm."""

    ANY_MODE = "any_mode"
    SEA_AND_INLAND_WATERWAY = "sea_and_inland_waterway"


class PartyRole(StrEnum):
    """Contractual party responsible for a delivery obligation or option."""

    SELLER = "seller"
    BUYER = "buyer"
    MUTUAL = "mutual"
    OPERATOR = "operator"
    CUSTODIAN = "custodian"
    THIRD_PARTY = "third_party"


class BilateralDeliveryTermType(StrEnum):
    """Commodity-specific bilateral delivery terms independent of Incoterms."""

    IN_TANK = "in_tank"
    """In-tank transfer (ITT) at a storage terminal."""

    EX_SHIP = "ex_ship"
    """Delivered ex-ship (DES) at discharge port."""

    FREE_IN_PIPE = "free_in_pipe"
    """Free in pipe (FIP) into a designated pipeline system."""

    FREE_ON_TRUCK = "free_on_truck"
    """Free on truck (FOT) at loading rack or facility."""

    FREE_ON_RAIL = "free_on_rail"
    """Free on rail (FOR) into railcars."""

    IN_WAREHOUSE = "in_warehouse"
    """In-warehouse transfer (e.g., metals warrant or agricultural receipt)."""

    IN_VAULT = "in_vault"
    """Bullion vault or unallocated/allocated metal account transfer."""

    AT_FLANGE = "at_flange"
    """Transfer at permanent hose connection or manifold flange."""

    AT_HUB = "at_hub"
    """Virtual hub or balancing-zone transfer (e.g., gas or electricity hub)."""

    AT_REGISTRY = "at_registry"
    """Electronic registry account transfer (e.g., environmental allowances)."""

    CUSTOM = "custom"
    """User-defined bilateral delivery term."""


class LocationType(StrEnum):
    """Classification of a contractual physical delivery location."""

    HUB = "hub"
    PORT = "port"
    TERMINAL = "terminal"
    WAREHOUSE = "warehouse"
    VAULT = "vault"
    PIPELINE_POINT = "pipeline_point"
    GRID_ZONE = "grid_zone"
    REGISTRY = "registry"
    FACILITY = "facility"
    CUSTOM = "custom"


class TitleTransferTrigger(StrEnum):
    """Contractually defined event triggering transfer of legal ownership/title."""

    DELIVERY = "delivery"
    PAYMENT = "payment"
    DOCUMENT_TENDER = "document_tender"
    WARRANT_TRANSFER = "warrant_transfer"
    REGISTRY_TRANSFER = "registry_transfer"
    FLANGE_PASSAGE = "flange_passage"
    VESSEL_LOADING = "vessel_loading"
    VESSEL_DISCHARGE = "vessel_discharge"
    CONTRACTUAL_EVENT = "contractual_event"


class RiskTransferTrigger(StrEnum):
    """Contractually defined event triggering transfer of risk of loss or damage."""

    DELIVERY = "delivery"
    FLANGE_PASSAGE = "flange_passage"
    VESSEL_LOADING = "vessel_loading"
    VESSEL_DISCHARGE = "vessel_discharge"
    WARRANT_TRANSFER = "warrant_transfer"
    REGISTRY_TRANSFER = "registry_transfer"
    CARRIER_HANDOVER = "carrier_handover"
    UNLOADING = "unloading"
    CONTRACTUAL_EVENT = "contractual_event"


class DocumentCategory(StrEnum):
    """Contractual categories of physical delivery documentation."""

    BILL_OF_LADING = "bill_of_lading"
    WAREHOUSE_WARRANT = "warehouse_warrant"
    WAREHOUSE_RECEIPT = "warehouse_receipt"
    SHIPPING_CERTIFICATE = "shipping_certificate"
    QUALITY_CERTIFICATE = "quality_certificate"
    QUANTITY_CERTIFICATE = "quantity_certificate"
    NOTICE_OF_READINESS = "notice_of_readiness"
    COMMERCIAL_INVOICE = "commercial_invoice"
    INSURANCE_CERTIFICATE = "insurance_certificate"
    ORIGIN_CERTIFICATE = "origin_certificate"
    REGISTRY_CONFIRMATION = "registry_confirmation"
    CUSTOMS_DOCUMENT = "customs_document"
    CUSTOM = "custom"


class ToleranceOptionHolder(StrEnum):
    """Party holding the contractual option to deliver within a quantity tolerance band."""

    SELLER = "seller"
    BUYER = "buyer"
    MUTUAL = "mutual"
    OPERATIONAL = "operational"


class ImbalanceTreatment(StrEnum):
    """Contractual treatment of variance between scheduled and delivered quantity."""

    CASH_OUT = "cash_out"
    CARRY_FORWARD = "carry_forward"
    MAKE_UP_DELIVERY = "make_up_delivery"
    TOLERANCE_WAIVER = "tolerance_waiver"
    PENALTY = "penalty"
    MANUAL_RESOLUTION = "manual_resolution"


class SubstitutionScope(StrEnum):
    """Whether alternative grades and/or delivery locations may be substituted."""

    PROHIBITED = "prohibited"
    GRADE_ONLY = "grade_only"
    LOCATION_ONLY = "location_only"
    GRADE_AND_LOCATION = "grade_and_location"
