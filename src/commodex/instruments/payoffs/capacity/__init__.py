"""Capacity payoffs — reservation, availability, utilisation, reliability options, and penalties (Section 22.1)."""

from .availability_payment import AvailabilityPaymentPayoff
from .base import BaseCapacityPayoff, CapacityRateSpec, CapacityRateTimeBasis
from .capacity_option import CapacityOptionPayoff
from .capacity_release import CapacityReleasePayoff
from .derating import DeratedCapacityPayoff
from .firm import FirmCapacityPayoff
from .interruptible import InterruptibleCapacityPayoff
from .performance_penalty import CapacityPerformancePenaltyPayoff
from .reliability_option import ReliabilityOptionPayoff
from .reservation_fee import ReservationFeePayoff, compute_reservation_fee
from .shortfall import CapacityShortfallPayoff
from .unused_capacity import UnusedCapacityPayoff
from .utilisation_fee import UtilisationFeePayoff
from .validation import (
    CapacityValidationIssue,
    CapacityValidationReport,
    validate_capacity_payoff,
)

__all__ = (
    "CapacityRateTimeBasis",
    "CapacityRateSpec",
    "BaseCapacityPayoff",
    "compute_reservation_fee",
    "ReservationFeePayoff",
    "AvailabilityPaymentPayoff",
    "UtilisationFeePayoff",
    "CapacityOptionPayoff",
    "InterruptibleCapacityPayoff",
    "FirmCapacityPayoff",
    "UnusedCapacityPayoff",
    "CapacityReleasePayoff",
    "DeratedCapacityPayoff",
    "CapacityShortfallPayoff",
    "CapacityPerformancePenaltyPayoff",
    "ReliabilityOptionPayoff",
    "CapacityValidationIssue",
    "CapacityValidationReport",
    "validate_capacity_payoff",
)
