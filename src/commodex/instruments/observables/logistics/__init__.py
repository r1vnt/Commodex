"""Logistics observables package (Section 22).

Provides immutable, externally supplied logistical events and measurements for
physical cargo contracts, transportation agreements, and freight instruments.
Live vessel tracking, routing, and voyage optimisation are intentionally excluded.
"""

from __future__ import annotations

from .arrival import ArrivalObservation, compute_arrival_delay_hours, record_arrival
from .bill_of_lading import BillOfLadingObservation, create_bill_of_lading_observation
from .bunker_consumption import (
    BunkerConsumptionObservation,
    compute_bunker_consumption_variance,
    compute_fuel_intensity_per_distance,
    create_bunker_consumption_observation,
)
from .cargo import (
    CargoObservation,
    CargoOutturnReconciliation,
    create_cargo_observation,
    reconcile_cargo_outturn,
)
from .custody_transfer import CustodyTransferObservation, create_custody_transfer_observation
from .departure import DepartureObservation, compute_port_turnaround_hours, record_departure
from .discharge import (
    DischargeObservation,
    compute_discharge_duration_hours,
    record_discharge_commencement,
    record_discharge_completion,
)
from .distance import (
    DistanceUnit,
    VoyageDistanceObservation,
    convert_voyage_distance,
    create_voyage_distance_observation,
)
from .laytime import (
    LaytimeExceptionPeriod,
    LaytimeObservation,
    LaytimeOutcome,
    compute_laytime_outcome,
    compute_net_laytime_used_hours,
    create_laytime_observation,
)
from .loading import (
    LoadingObservation,
    compute_loading_duration_hours,
    record_loading_commencement,
    record_loading_completion,
)
from .port import PortCallObservation, create_port_call_observation
from .route import RouteObservation, create_route_observation
from .shipment import ShipmentObservation, ShipmentStatus, create_shipment_observation
from .terminal import TerminalEventObservation, create_terminal_event
from .transport_cost import (
    TransportCostObservation,
    aggregate_transport_costs,
    create_transport_cost_observation,
)
from .types import (
    BillOfLadingStatus,
    BunkerConsumptionPhase,
    BunkerFuelGrade,
    CargoMeasurementBasis,
    CustodyTransferBasis,
    DistanceBasis,
    LaytimeBasis,
    LogisticsEventKind,
    LogisticsObservation,
    PortCallPhase,
    TransportCostCategory,
    TransportMode,
    VoyageDurationBasis,
    WaitingReason,
)
from .validation import (
    LogisticsValidationIssue,
    LogisticsValidationResult,
    validate_bill_of_lading_vs_cargo,
    validate_laytime_consistency,
    validate_shipment_chronology,
)
from .vessel import VesselClass, VesselObservation, create_vessel_observation
from .voyage_duration import (
    VoyageDurationObservation,
    compute_voyage_duration,
    create_voyage_duration_observation,
)
from .waiting_time import (
    WaitingTimeObservation,
    compute_waiting_time_hours,
    create_waiting_time_observation,
)

__all__ = (
    # types
    "TransportMode",
    "LogisticsEventKind",
    "CargoMeasurementBasis",
    "PortCallPhase",
    "LaytimeBasis",
    "WaitingReason",
    "VoyageDurationBasis",
    "DistanceBasis",
    "TransportCostCategory",
    "BunkerFuelGrade",
    "BunkerConsumptionPhase",
    "BillOfLadingStatus",
    "CustodyTransferBasis",
    "LogisticsObservation",
    # shipment, vessel, route, port, terminal
    "ShipmentStatus",
    "ShipmentObservation",
    "create_shipment_observation",
    "VesselClass",
    "VesselObservation",
    "create_vessel_observation",
    "RouteObservation",
    "create_route_observation",
    "PortCallObservation",
    "create_port_call_observation",
    "TerminalEventObservation",
    "create_terminal_event",
    # cargo, loading, discharge, arrival, departure
    "CargoObservation",
    "CargoOutturnReconciliation",
    "create_cargo_observation",
    "reconcile_cargo_outturn",
    "LoadingObservation",
    "record_loading_commencement",
    "record_loading_completion",
    "compute_loading_duration_hours",
    "DischargeObservation",
    "record_discharge_commencement",
    "record_discharge_completion",
    "compute_discharge_duration_hours",
    "ArrivalObservation",
    "record_arrival",
    "compute_arrival_delay_hours",
    "DepartureObservation",
    "record_departure",
    "compute_port_turnaround_hours",
    # laytime, waiting time, voyage duration, distance
    "LaytimeExceptionPeriod",
    "LaytimeObservation",
    "LaytimeOutcome",
    "create_laytime_observation",
    "compute_net_laytime_used_hours",
    "compute_laytime_outcome",
    "WaitingTimeObservation",
    "create_waiting_time_observation",
    "compute_waiting_time_hours",
    "VoyageDurationObservation",
    "create_voyage_duration_observation",
    "compute_voyage_duration",
    "DistanceUnit",
    "VoyageDistanceObservation",
    "create_voyage_distance_observation",
    "convert_voyage_distance",
    # costs, bunker, documents, custody
    "TransportCostObservation",
    "create_transport_cost_observation",
    "aggregate_transport_costs",
    "BunkerConsumptionObservation",
    "create_bunker_consumption_observation",
    "compute_bunker_consumption_variance",
    "compute_fuel_intensity_per_distance",
    "BillOfLadingObservation",
    "create_bill_of_lading_observation",
    "CustodyTransferObservation",
    "create_custody_transfer_observation",
    # validation
    "LogisticsValidationIssue",
    "LogisticsValidationResult",
    "validate_shipment_chronology",
    "validate_laytime_consistency",
    "validate_bill_of_lading_vs_cargo",
)
