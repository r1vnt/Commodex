"""Reusable generic contractual cashflow building blocks delegating pricing formulas to ``payoffs/``."""

from __future__ import annotations

from .conditional import ConditionTruth, ConditionalCashFlowSpec, build_conditional_cashflow
from .contingent import ContingentCashFlowSpec, ContingentEventStatus, build_contingent_cashflow
from .coupons import CouponKind, CouponSpec, build_coupon_cashflows
from .deferred import DeferredCashFlowSpec, build_deferred_cashflow
from .deferred_pricing import DeferredPricingSpec, DeferredPricingStage, build_deferred_pricing_cashflows
from .fixed import FixedCashFlowSpec, build_fixed_cashflow
from .floating import FloatingCashFlowSpec, build_floating_cashflow
from .indexed import IndexedCashFlowSpec, build_indexed_cashflow
from .premiums import PremiumCashFlowSpec, PremiumScheduleKind, build_premium_cashflows
from .principal import (
    PrincipalCashFlowSpec,
    PrincipalTransferKind,
    build_principal_cashflow,
    build_principal_repayment_schedule,
)
from .termination import TerminationCashFlowSpec, TerminationClauseKind, build_termination_cashflow
from .upfront import UpfrontCashFlowSpec, build_upfront_cashflow
from .volume_linked import VolumeBasis, VolumeLinkedCashFlowSpec, build_volume_linked_cashflow

__all__ = (
    "FixedCashFlowSpec",
    "build_fixed_cashflow",
    "FloatingCashFlowSpec",
    "build_floating_cashflow",
    "IndexedCashFlowSpec",
    "build_indexed_cashflow",
    "PremiumScheduleKind",
    "PremiumCashFlowSpec",
    "build_premium_cashflows",
    "PrincipalTransferKind",
    "PrincipalCashFlowSpec",
    "build_principal_cashflow",
    "build_principal_repayment_schedule",
    "CouponKind",
    "CouponSpec",
    "build_coupon_cashflows",
    "UpfrontCashFlowSpec",
    "build_upfront_cashflow",
    "DeferredCashFlowSpec",
    "build_deferred_cashflow",
    "ContingentEventStatus",
    "ContingentCashFlowSpec",
    "build_contingent_cashflow",
    "ConditionTruth",
    "ConditionalCashFlowSpec",
    "build_conditional_cashflow",
    "DeferredPricingStage",
    "DeferredPricingSpec",
    "build_deferred_pricing_cashflows",
    "VolumeBasis",
    "VolumeLinkedCashFlowSpec",
    "build_volume_linked_cashflow",
    "TerminationClauseKind",
    "TerminationCashFlowSpec",
    "build_termination_cashflow",
)
