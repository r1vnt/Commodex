"""Structured payoffs — caps/floors/collars, accumulators, TARF, autocallables, coupons, notes, ratchets (Section 28)."""

from .accumulator import AccumulatorFixingSpec, AccumulatorPayoff
from .autocallable import AutocallablePayoff, AutocallCouponPolicy, AutocallObservationSpec
from .base import BaseStructuredPayoff, resolve_structured_value
from .callable import CallableStructuredPayoff
from .cancellable import CancellableStructuredPayoff
from .capped import CappedStructuredPayoff
from .collared import CollaredStructuredPayoff
from .commodity_linked_note import CommodityLinkedNotePayoff
from .components import StructuredComponent, StructuredCompositePayoff
from .contingent_coupon import ContingentCouponPayoff, ContingentCouponPeriod
from .decumulator import DecumulatorPayoff
from .dual_currency import DualCurrencyPayoff
from .extendible import ExtendibleStructuredPayoff
from .floored import FlooredStructuredPayoff
from .leveraged import LeveragedStructuredPayoff
from .memory_coupon import MemoryCouponPayoff
from .multi_asset import MultiAssetLegSpec, MultiAssetSelectionMode, MultiAssetStructuredPayoff
from .participating import ParticipatingStructuredPayoff
from .principal_at_risk import PrincipalAtRiskPayoff
from .principal_protected import PrincipalProtectedPayoff
from .puttable import PuttableStructuredPayoff
from .range_accrual import StructuredRangeAccrualPayoff
from .ratchet import RatchetPayoff
from .reverse_convertible import ReverseConvertiblePayoff
from .step_down import StepDownPayoff
from .step_up import StepPeriodSpec, StepUpPayoff
from .structured_supply import StructuredSupplyPayoff
from .target_redemption import (
    TargetFinalObservationTreatment,
    TargetPeriodSpec,
    TargetRedemptionPayoff,
    TargetRedemptionState,
)
from .termination import TerminationPolicy, TerminationReason, TerminationState
from .validation import (
    StructuredValidationIssue,
    StructuredValidationReport,
    validate_structured_payoff,
)

__all__ = (
    "resolve_structured_value",
    "BaseStructuredPayoff",
    "TerminationReason",
    "TerminationPolicy",
    "TerminationState",
    "StructuredComponent",
    "StructuredCompositePayoff",
    "CappedStructuredPayoff",
    "FlooredStructuredPayoff",
    "CollaredStructuredPayoff",
    "LeveragedStructuredPayoff",
    "ParticipatingStructuredPayoff",
    "CallableStructuredPayoff",
    "PuttableStructuredPayoff",
    "CancellableStructuredPayoff",
    "ExtendibleStructuredPayoff",
    "AccumulatorFixingSpec",
    "AccumulatorPayoff",
    "DecumulatorPayoff",
    "TargetFinalObservationTreatment",
    "TargetPeriodSpec",
    "TargetRedemptionState",
    "TargetRedemptionPayoff",
    "AutocallCouponPolicy",
    "AutocallObservationSpec",
    "AutocallablePayoff",
    "StructuredRangeAccrualPayoff",
    "ContingentCouponPeriod",
    "ContingentCouponPayoff",
    "MemoryCouponPayoff",
    "PrincipalProtectedPayoff",
    "PrincipalAtRiskPayoff",
    "CommodityLinkedNotePayoff",
    "DualCurrencyPayoff",
    "MultiAssetSelectionMode",
    "MultiAssetLegSpec",
    "MultiAssetStructuredPayoff",
    "ReverseConvertiblePayoff",
    "StepPeriodSpec",
    "StepUpPayoff",
    "StepDownPayoff",
    "RatchetPayoff",
    "StructuredSupplyPayoff",
    "StructuredValidationIssue",
    "StructuredValidationReport",
    "validate_structured_payoff",
)
