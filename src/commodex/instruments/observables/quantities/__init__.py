"""Physical and contractual commodity quantity observables package (Section 16).

Distinguishes contracted, nominal, nominated, confirmed, scheduled, metered, allocated,
delivered, accepted, rejected, settled, and outstanding quantities while delegating unit
conversions to Core Units and preserving reference temperature, pressure, moisture basis,
calorific basis, and measurement uncertainty.
"""

from __future__ import annotations

from .accepted import create_accepted_quantity
from .allocated import create_allocated_quantity
from .base import (
    BaseQuantityObservable,
    QuantityObservationRegistry,
    QuantityProviderProtocol,
    QuantityVarianceReport,
    compute_outstanding_quantity,
    reconcile_scheduled_vs_metered,
)
from .confirmed import create_confirmed_quantity
from .delivered import create_delivered_quantity
from .dry import create_dry_quantity, wet_to_dry_quantity
from .energy_equivalent import (
    convert_quantity_to_energy_equivalent,
    create_energy_equivalent_quantity,
)
from .gross import create_gross_quantity, gross_to_net_quantity
from .metered import create_metered_quantity
from .net import create_net_quantity, net_to_gross_quantity
from .nominal import create_contracted_quantity, create_nominal_quantity
from .nominated import create_nominated_quantity
from .quantity_corrections import apply_quantity_correction
from .rejected import create_rejected_quantity
from .scheduled import create_scheduled_quantity
from .settled import create_settled_quantity
from .standard_conditions import (
    convert_volume_to_standard_conditions,
    create_standard_conditions_quantity,
)
from .types import (
    CalorificBasis,
    MeasurementBasis,
    MeasurementMethod,
    MeasurementUncertainty,
    QuantityCorrectionRecord,
    QuantityObservation,
    QuantityProvenanceKind,
    QuantityReferenceConditions,
    QuantityStage,
)
from .validation import (
    QuantityValidationIssue,
    QuantityValidationResult,
    validate_quantity_observation,
)
from .wet import create_wet_quantity, dry_to_wet_quantity

__all__ = (
    # Core types & enums
    "QuantityStage",
    "QuantityProvenanceKind",
    "MeasurementBasis",
    "MeasurementMethod",
    "CalorificBasis",
    "MeasurementUncertainty",
    "QuantityReferenceConditions",
    "QuantityObservation",
    "QuantityCorrectionRecord",
    "QuantityVarianceReport",
    "QuantityValidationIssue",
    "QuantityValidationResult",
    # External provider socket, registry & reconciliation
    "BaseQuantityObservable",
    "QuantityProviderProtocol",
    "QuantityObservationRegistry",
    "reconcile_scheduled_vs_metered",
    "compute_outstanding_quantity",
    # Stage constructors (Section 16.1)
    "create_contracted_quantity",
    "create_nominal_quantity",
    "create_nominated_quantity",
    "create_scheduled_quantity",
    "create_confirmed_quantity",
    "create_metered_quantity",
    "create_allocated_quantity",
    "create_delivered_quantity",
    "create_accepted_quantity",
    "create_rejected_quantity",
    "create_settled_quantity",
    # Physical basis & Core Units conversions
    "create_gross_quantity",
    "gross_to_net_quantity",
    "create_net_quantity",
    "net_to_gross_quantity",
    "create_dry_quantity",
    "wet_to_dry_quantity",
    "create_wet_quantity",
    "dry_to_wet_quantity",
    "create_standard_conditions_quantity",
    "convert_volume_to_standard_conditions",
    "create_energy_equivalent_quantity",
    "convert_quantity_to_energy_equivalent",
    # Corrections & validation
    "apply_quantity_correction",
    "validate_quantity_observation",
)
