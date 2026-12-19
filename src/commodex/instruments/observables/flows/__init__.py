"""Continuous commodity flow observables package (Section 17).

Separates flow rates from interval quantities, integrates interval-average rates via
Core Calendar DST-aware elapsed durations (23/24/25-hour days) and Core Units, tracks
cumulative meter totalisers with counter rollovers and manual resets, and detects
incomplete, duplicate, overlapping, and missing-gap intervals without ever assuming
measurement gaps represent zero flow.
"""

from __future__ import annotations

from .allocations import create_flow_allocation
from .base import BaseFlowObservable, FlowObservationRegistry, FlowProviderProtocol
from .cumulative_meter import (
    create_cumulative_meter_reading,
    derive_interval_flows_from_meter_readings,
)
from .export_flow import create_export_flow
from .flow_rate import (
    create_instantaneous_flow_rate,
    create_interval_average_flow_rate,
    integrate_interval_rates,
)
from .flow_reconciliation import reconcile_flow_stages
from .gas_flow import create_gas_day_quantity, create_gas_flow
from .imbalance import compute_flow_imbalance, create_flow_imbalance
from .import_flow import create_import_flow
from .injection import create_injection_flow
from .interval_energy import (
    aggregate_interval_quantities,
    create_interval_quantity,
    power_rate_to_interval_energy,
)
from .meter_resets import compute_reading_delta_with_reset, record_meter_reset
from .nominations import create_confirmed_flow, create_flow_nomination
from .oil_flow import create_oil_flow
from .pipeline_flow import create_pipeline_flow
from .power_flow import create_power_flow
from .terminal_flow import create_terminal_flow
from .types import (
    CumulativeMeterReading,
    FlowCommodityKind,
    FlowDirection,
    FlowMeasurementType,
    FlowObservation,
    FlowReconciliationReport,
    GapTreatmentPolicy,
    ImbalanceConvention,
    IntervalAnomalyReport,
    MeterResetEvent,
)
from .validation import (
    FlowValidationIssue,
    FlowValidationResult,
    detect_interval_anomalies,
    validate_flow_observation,
    validate_flow_series,
)
from .withdrawal import create_withdrawal_flow

__all__ = (
    # Core types & enums
    "FlowMeasurementType",
    "FlowCommodityKind",
    "FlowDirection",
    "GapTreatmentPolicy",
    "ImbalanceConvention",
    "FlowObservation",
    "CumulativeMeterReading",
    "MeterResetEvent",
    "IntervalAnomalyReport",
    "FlowReconciliationReport",
    "FlowValidationIssue",
    "FlowValidationResult",
    # External provider socket & registry
    "BaseFlowObservable",
    "FlowProviderProtocol",
    "FlowObservationRegistry",
    # Rate integration & DST interval energy
    "create_instantaneous_flow_rate",
    "create_interval_average_flow_rate",
    "integrate_interval_rates",
    "create_interval_quantity",
    "power_rate_to_interval_energy",
    "aggregate_interval_quantities",
    # Commodity & operational flow constructors
    "create_gas_flow",
    "create_gas_day_quantity",
    "create_oil_flow",
    "create_power_flow",
    "create_pipeline_flow",
    "create_terminal_flow",
    "create_import_flow",
    "create_export_flow",
    "create_injection_flow",
    "create_withdrawal_flow",
    "create_flow_nomination",
    "create_confirmed_flow",
    "create_flow_allocation",
    "create_flow_imbalance",
    "compute_flow_imbalance",
    # Cumulative meters, resets & reconciliation
    "create_cumulative_meter_reading",
    "derive_interval_flows_from_meter_readings",
    "record_meter_reset",
    "compute_reading_delta_with_reset",
    "reconcile_flow_stages",
    # Anomaly detection & validation
    "detect_interval_anomalies",
    "validate_flow_observation",
    "validate_flow_series",
)
