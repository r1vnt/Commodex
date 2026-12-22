"""Forward quantity and delivery profiles.

Commodity forwards rarely have a single fixed notional. This package keeps
two kinds of quantity apart:

* **absolute amounts** (:class:`QuantityAmount`: 100,000 bbl, 87,600 MWh), and
* **delivery rates** (:class:`FlowRate`: 5,000 MMBtu/day, 10 MW), which only
  become amounts when integrated over qualifying delivery time from the
  calendar layer (``Q = q * dt`` or ``sum(q_i * dt_i)``).

On top of these it supports lots, monthly and seasonal schedules, shaped
power and gas delivery (peak and off-peak always from a market-specific
load product), nominations, meter readings, minimum commitments, variable
quantities and elections, cargo tolerances, exact allocation of a parent
quantity, and an append-only amendment ledger that never replaces the
original contracted quantity with later figures.
"""

from __future__ import annotations

from .adjustments import (
    PeriodPosition,
    QuantityAmendment,
    QuantityAmendmentKind,
    QuantityLedger,
)
from .allocation import (
    AllocatedShare,
    AllocationDimension,
    QuantityAllocation,
    QuantityConversion,
    allocate,
    allocate_explicit,
    allocate_over_schedule,
)
from .elections import (
    ElectionStatus,
    QuantityElection,
    QuantityElectionOutcome,
    QuantityElectionResult,
    QuantityElectionRight,
    resolve_quantity_election,
)
from .fixed import (
    ContractLots,
    FlowRate,
    LegQuantity,
    MultiCommodityQuantity,
    QuantityAmount,
    contracted_total,
    fixed_total,
)
from .flow_based import (
    FlowSegment,
    IntervalQuantity,
    constant_flow_total,
    delivery_duration,
    interval_deliveries,
    irregular_flow_total,
    qualifying_hours,
)
from .metered import (
    MeteredQuantity,
    MeterReading,
    metered_quantity,
)
from .minimum_commitments import (
    CommitmentResult,
    MinimumCommitment,
    evaluate_commitment,
    evaluate_commitments,
    monthly_commitments,
)
from .nominated import (
    NominatedQuantity,
    Nomination,
    NominationOutcome,
    NominationTerms,
    resolve_nominations,
)
from .scheduled import (
    QuantitySchedule,
    ScheduleEntry,
    monthly_schedule,
    seasonal_schedule,
)
from .shaped import (
    DeliveryShape,
    Interruption,
    RateSegment,
    ShapedDelivery,
    hour_of_day_shape,
    monthly_rate_segments,
    seasonal_rate_segments,
    shape_convention,
    shaped_delivery,
    shaped_schedule,
)
from .tolerances import (
    CargoCheck,
    CargoProgramme,
    CargoQuantity,
    ToleranceBand,
    ToleranceCheck,
    check_tolerance,
    tolerance_band,
)
from .variable import (
    QuantityRange,
    VariableQuantity,
    VariableQuantityStatus,
    determine_quantity,
)

__all__ = [
    "AllocatedShare",
    "AllocationDimension",
    "CargoCheck",
    "CargoProgramme",
    "CargoQuantity",
    "CommitmentResult",
    "ContractLots",
    "DeliveryShape",
    "ElectionStatus",
    "FlowRate",
    "FlowSegment",
    "Interruption",
    "IntervalQuantity",
    "LegQuantity",
    "MeterReading",
    "MeteredQuantity",
    "MinimumCommitment",
    "MultiCommodityQuantity",
    "NominatedQuantity",
    "Nomination",
    "NominationOutcome",
    "NominationTerms",
    "PeriodPosition",
    "QuantityAllocation",
    "QuantityAmendment",
    "QuantityAmendmentKind",
    "QuantityAmount",
    "QuantityConversion",
    "QuantityElection",
    "QuantityElectionOutcome",
    "QuantityElectionResult",
    "QuantityElectionRight",
    "QuantityLedger",
    "QuantityRange",
    "QuantitySchedule",
    "RateSegment",
    "ScheduleEntry",
    "ShapedDelivery",
    "ToleranceBand",
    "ToleranceCheck",
    "VariableQuantity",
    "VariableQuantityStatus",
    "allocate",
    "allocate_explicit",
    "allocate_over_schedule",
    "check_tolerance",
    "constant_flow_total",
    "contracted_total",
    "delivery_duration",
    "determine_quantity",
    "evaluate_commitment",
    "evaluate_commitments",
    "fixed_total",
    "hour_of_day_shape",
    "interval_deliveries",
    "irregular_flow_total",
    "metered_quantity",
    "monthly_commitments",
    "monthly_rate_segments",
    "monthly_schedule",
    "qualifying_hours",
    "resolve_nominations",
    "resolve_quantity_election",
    "seasonal_rate_segments",
    "seasonal_schedule",
    "shape_convention",
    "shaped_delivery",
    "shaped_schedule",
    "tolerance_band",
]
