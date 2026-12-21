"""Commodity financing cashflows: interest, prepayments, advances, repayments, repo, fees, defaults, and waterfalls."""

from __future__ import annotations

from .advances import AdvanceDrawdownSpec, build_advance_cashflow
from .collateral_interest import CollateralInterestSpec, build_collateral_interest
from .commitment_fees import CommitmentFeeResult, CommitmentFeeSpec, build_commitment_fee_cashflow
from .defaults import DefaultPaymentKind, DefaultPaymentSpec, build_default_payment_cashflow
from .discount_charges import DiscountChargeResult, DiscountChargeSpec, build_discount_charge
from .financing_fees import FinancingFeeKind, FinancingFeeSpec, build_financing_fee_cashflow
from .interest import (
    BalanceAdjustmentRecord,
    CompoundingSubPeriod,
    FinancingArrangementKind,
    InterestCalculationMethod,
    InterestCalculationResult,
    InterestCalculationSpec,
    InterestRateTier,
    InterestSettlementMode,
    build_interest_cashflow,
)
from .prepayments import PrepaymentSpec, apply_prepayment_delivery_offset, build_prepayment_cashflow
from .repayments import (
    LoanScheduleResult,
    RepaymentKind,
    SingleRepaymentSpec,
    build_loan_repayment_and_interest_schedule,
    build_repayment_cashflow,
)
from .repo import CommodityRepoResult, CommodityRepoSpec, build_commodity_repo_cashflows
from .waterfall import WaterfallAllocationEntry, WaterfallResult, WaterfallTranche, allocate_payment_waterfall

__all__ = (
    "FinancingArrangementKind",
    "InterestCalculationMethod",
    "InterestSettlementMode",
    "InterestRateTier",
    "CompoundingSubPeriod",
    "BalanceAdjustmentRecord",
    "InterestCalculationSpec",
    "InterestCalculationResult",
    "build_interest_cashflow",
    "PrepaymentSpec",
    "build_prepayment_cashflow",
    "apply_prepayment_delivery_offset",
    "AdvanceDrawdownSpec",
    "build_advance_cashflow",
    "RepaymentKind",
    "SingleRepaymentSpec",
    "LoanScheduleResult",
    "build_repayment_cashflow",
    "build_loan_repayment_and_interest_schedule",
    "DiscountChargeSpec",
    "DiscountChargeResult",
    "build_discount_charge",
    "CommitmentFeeSpec",
    "CommitmentFeeResult",
    "build_commitment_fee_cashflow",
    "FinancingFeeKind",
    "FinancingFeeSpec",
    "build_financing_fee_cashflow",
    "CollateralInterestSpec",
    "build_collateral_interest",
    "CommodityRepoSpec",
    "CommodityRepoResult",
    "build_commodity_repo_cashflows",
    "DefaultPaymentKind",
    "DefaultPaymentSpec",
    "build_default_payment_cashflow",
    "WaterfallTranche",
    "WaterfallAllocationEntry",
    "WaterfallResult",
    "allocate_payment_waterfall",
)
