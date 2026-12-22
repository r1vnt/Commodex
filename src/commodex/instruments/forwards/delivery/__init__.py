"""Forward physical fulfilment.

Future delivery commitments built on the shared delivery infrastructure:
commercial terms and locations from :mod:`commodex.instruments.base.delivery`,
and outcome recording, title, risk, inspection and acceptance from
:mod:`commodex.instruments.lifecycle.delivery`. Nothing here depends on Spot
instrument classes.

A forward keeps its original delivery requirements separate from the
physical outcomes reported later by terminals, operators and registries,
and each obligation's status is derived from those lifecycle records
rather than kept in a separate state machine.
"""

from __future__ import annotations

from .acceptance import (
    accept,
    reject,
)
from .cargo import (
    CargoNomination,
    CargoSchedule,
    CargoTerms,
    DestinationElection,
    DestinationRestriction,
    DestinationRight,
    NoticeAnchor,
    NoticeRequirement,
    cargo_obligation,
    check_destination,
    check_notice,
    elect_destination,
    notice_deadline,
    resolve_cargo_nominations,
)
from .documentation import (
    missing_documents,
    presented_documents,
    record_document,
)
from .failures import (
    cancel,
    dispute,
    extinguish,
    fail,
    resolve_dispute,
)
from .grid import (
    by_delivery_day,
    grid_ledger,
    settlement_period_positions,
)
from .inspection import (
    AssayRecord,
    InspectionRecord,
    record_assay,
    record_inspection,
)
from .locations import (
    AdditionalLocationType,
    DeliveryLocations,
    DeliveryPointType,
    LocationReference,
)
from .nominations import (
    DeliveryNomination,
    NominationDecision,
    NominationRequirement,
    NominationView,
    resolve_delivery_nomination,
)
from .partial_delivery import (
    OutstandingCommitment,
    outstanding,
    outstanding_total,
)
from .physical import (
    ForwardDelivery,
    ForwardDeliveryObligation,
)
from .pipeline import (
    CapacityRestriction,
    Curtailment,
    FlowDeliveryLedger,
    FlowObservation,
    ImbalanceReference,
    IntervalPosition,
    IntervalRequirement,
    LocationSubstitution,
    requirements_from,
)
from .registry import (
    RegistryTerms,
    RegistryUnits,
    record_registry_transfer,
    registry_obligation,
)
from .risk_transfer import (
    record_risk,
)
from .schedules import (
    DeliveryScheduleHistory,
    DeliveryScheduleRevision,
    obligations_from_schedule,
)
from .status import (
    ForwardDeliveryStatus,
    ObligationStatusChange,
    derive_status,
    instrument_delivery_state,
)
from .substitutions import (
    SubstitutionRequest,
    SubstitutionResult,
    apply_substitution,
)
from .title_transfer import (
    record_title,
)
from .warehouse import (
    WarehouseTerms,
    record_warehouse_transfer,
    warehouse_obligation,
)
from .windows import (
    DeliveryWindow,
    WindowKind,
    delivery_month,
)

__all__ = [
    "AdditionalLocationType",
    "AssayRecord",
    "CapacityRestriction",
    "CargoNomination",
    "CargoSchedule",
    "CargoTerms",
    "Curtailment",
    "DeliveryLocations",
    "DeliveryNomination",
    "DeliveryPointType",
    "DeliveryScheduleHistory",
    "DeliveryScheduleRevision",
    "DeliveryWindow",
    "DestinationElection",
    "DestinationRestriction",
    "DestinationRight",
    "FlowDeliveryLedger",
    "FlowObservation",
    "ForwardDelivery",
    "ForwardDeliveryObligation",
    "ForwardDeliveryStatus",
    "ImbalanceReference",
    "InspectionRecord",
    "IntervalPosition",
    "IntervalRequirement",
    "LocationReference",
    "LocationSubstitution",
    "NominationDecision",
    "NominationRequirement",
    "NominationView",
    "NoticeAnchor",
    "NoticeRequirement",
    "ObligationStatusChange",
    "OutstandingCommitment",
    "RegistryTerms",
    "RegistryUnits",
    "SubstitutionRequest",
    "SubstitutionResult",
    "WarehouseTerms",
    "WindowKind",
    "accept",
    "apply_substitution",
    "by_delivery_day",
    "cancel",
    "cargo_obligation",
    "check_destination",
    "check_notice",
    "delivery_month",
    "derive_status",
    "dispute",
    "elect_destination",
    "extinguish",
    "fail",
    "grid_ledger",
    "instrument_delivery_state",
    "missing_documents",
    "notice_deadline",
    "obligations_from_schedule",
    "outstanding",
    "outstanding_total",
    "presented_documents",
    "record_assay",
    "record_document",
    "record_inspection",
    "record_registry_transfer",
    "record_risk",
    "record_title",
    "record_warehouse_transfer",
    "registry_obligation",
    "reject",
    "requirements_from",
    "resolve_cargo_nominations",
    "resolve_delivery_nomination",
    "resolve_dispute",
    "settlement_period_positions",
    "warehouse_obligation",
]
