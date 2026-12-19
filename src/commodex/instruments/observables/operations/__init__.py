"""Operational observables package (Section 23).

Provides immutable, externally supplied operational observations for power plants,
renewables, storage, tolling, terminals, and pipelines while strictly separating
operational outage facts from legally established force majeure determinations.
"""

from __future__ import annotations

from .availability import (
    AvailabilityObservation,
    compute_availability_factor,
    create_availability_observation,
)
from .balancing import BalancingActionObservation, create_balancing_action
from .curtailment import (
    CurtailmentObservation,
    compute_curtailed_quantity,
    create_curtailment_observation,
)
from .dispatch import (
    ActualDispatchObservation,
    DispatchComplianceSummary,
    DispatchInstructionObservation,
    create_actual_dispatch,
    create_dispatch_instruction,
    reconcile_dispatch_compliance,
)
from .downtime import (
    DowntimeObservation,
    compute_downtime_hours,
    create_downtime_observation,
)
from .efficiency import (
    OperationalEfficiencyObservation,
    compute_efficiency_from_io,
    create_efficiency_observation,
)
from .interruption import (
    InterruptionObservation,
    compute_interruption_duration_hours,
    create_interruption_observation,
)
from .maintenance import (
    MaintenanceObservation,
    compute_maintenance_duration_hours,
    create_maintenance_observation,
)
from .operating_hours import (
    OperatingHoursObservation,
    compute_equivalent_operating_hours,
    create_operating_hours_observation,
)
from .operating_status import (
    OperatingStatusObservation,
    create_operating_status_observation,
)
from .operational_constraints import (
    OperationalConstraintObservation,
    create_operational_constraint,
)
from .outage import (
    OperationalOutageObservation,
    compute_outage_duration_hours,
    create_operational_outage,
    is_contractually_established_force_majeure,
)
from .ramp_rate import (
    RampRateObservation,
    compute_ramp_duration_minutes,
    create_ramp_rate_observation,
)
from .service_performance import (
    ServiceLevelEvaluation,
    ServicePerformanceObservation,
    create_service_performance_observation,
    evaluate_service_level,
)
from .types import (
    BalancingDirection,
    CurtailmentReason,
    DispatchDirection,
    FacilityKind,
    ForceMajeureClaimStatus,
    InterruptionKind,
    MaintenanceKind,
    OperatingState,
    OperationalConstraintKind,
    OperationalObservation,
    OperationalOutageKind,
    RampDirection,
    ServiceMetricKind,
)
from .validation import (
    OperationsValidationIssue,
    OperationsValidationResult,
    validate_availability_consistency,
    validate_curtailment_consistency,
    validate_dispatch_against_constraints,
    validate_force_majeure_separation,
)

__all__ = (
    # types
    "FacilityKind",
    "OperatingState",
    "MaintenanceKind",
    "OperationalOutageKind",
    "InterruptionKind",
    "ForceMajeureClaimStatus",
    "DispatchDirection",
    "RampDirection",
    "CurtailmentReason",
    "BalancingDirection",
    "OperationalConstraintKind",
    "ServiceMetricKind",
    "OperationalObservation",
    # availability, status, operating hours
    "AvailabilityObservation",
    "create_availability_observation",
    "compute_availability_factor",
    "OperatingStatusObservation",
    "create_operating_status_observation",
    "OperatingHoursObservation",
    "create_operating_hours_observation",
    "compute_equivalent_operating_hours",
    # outage, downtime, maintenance, interruption, efficiency
    "OperationalOutageObservation",
    "create_operational_outage",
    "compute_outage_duration_hours",
    "is_contractually_established_force_majeure",
    "DowntimeObservation",
    "create_downtime_observation",
    "compute_downtime_hours",
    "MaintenanceObservation",
    "create_maintenance_observation",
    "compute_maintenance_duration_hours",
    "InterruptionObservation",
    "create_interruption_observation",
    "compute_interruption_duration_hours",
    "OperationalEfficiencyObservation",
    "create_efficiency_observation",
    "compute_efficiency_from_io",
    # dispatch, ramp rate, constraints, balancing, curtailment, service performance
    "DispatchInstructionObservation",
    "ActualDispatchObservation",
    "DispatchComplianceSummary",
    "create_dispatch_instruction",
    "create_actual_dispatch",
    "reconcile_dispatch_compliance",
    "RampRateObservation",
    "create_ramp_rate_observation",
    "compute_ramp_duration_minutes",
    "OperationalConstraintObservation",
    "create_operational_constraint",
    "BalancingActionObservation",
    "create_balancing_action",
    "CurtailmentObservation",
    "create_curtailment_observation",
    "compute_curtailed_quantity",
    "ServicePerformanceObservation",
    "ServiceLevelEvaluation",
    "create_service_performance_observation",
    "evaluate_service_level",
    # validation
    "OperationsValidationIssue",
    "OperationsValidationResult",
    "validate_force_majeure_separation",
    "validate_availability_consistency",
    "validate_dispatch_against_constraints",
    "validate_curtailment_consistency",
)
