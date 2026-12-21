"""Fees, commissions, clearing/exchange/brokerage charges, configurable taxes/duties, penalties, discounts, rebates, and gross-up."""

from __future__ import annotations

from .brokerage import (
    BrokerageRole,
    BrokerageSpec,
    BrokerSplitAllocation,
    build_brokerage_cashflow,
    build_split_brokerage_cashflows,
)
from .clearing_fees import (
    ClearingFeeKind,
    ClearingFeeSpec,
    build_clearing_fee_cashflow,
)
from .commissions import (
    CommissionPricingKind,
    CommissionSpec,
    build_commission_cashflow,
)
from .discounts import (
    DiscountKind,
    DiscountOutcome,
    DiscountSpec,
    DiscountTreatment,
    build_discount,
)
from .duties import (
    DutyCalculationOutcome,
    DutyKind,
    DutyRuleReference,
    DutySpec,
    DutyValuationBasis,
    build_duty_cashflow,
)
from .exchange_fees import (
    ExchangeFeeKind,
    ExchangeFeeSpec,
    VenueFeeSchedule,
    build_exchange_fee_cashflow,
)
from .fees import (
    ChargeCalculationBasis,
    ChargeCalculationRule,
    ChargeEvaluation,
    ChargeRateKind,
    FeeOutcome,
    FeeSpec,
    FeeTier,
    TierAllocation,
    build_fee_cashflow,
    evaluate_charge_rule,
)
from .gross_up import (
    GrossUpMode,
    GrossUpOutcome,
    GrossUpSpec,
    build_gross_up_cashflows,
)
from .late_payment import (
    LatePaymentChargeMode,
    LatePaymentOutcome,
    LatePaymentSpec,
    build_late_payment_cashflow,
)
from .penalties import (
    PenaltyKind,
    PenaltySpec,
    build_penalty_cashflow,
)
from .rebates import (
    RebateConditionStatus,
    RebateKind,
    RebateOutcome,
    RebateSpec,
    build_rebate_cashflow,
)
from .taxes import (
    TaxCalculationOutcome,
    TaxInclusionMode,
    TaxKind,
    TaxRuleReference,
    TaxSpec,
    build_tax_cashflow,
)

__all__ = (
    # fees & shared charge engine
    "ChargeCalculationBasis",
    "ChargeRateKind",
    "FeeTier",
    "TierAllocation",
    "ChargeCalculationRule",
    "ChargeEvaluation",
    "FeeSpec",
    "FeeOutcome",
    "evaluate_charge_rule",
    "build_fee_cashflow",
    # commissions
    "CommissionPricingKind",
    "CommissionSpec",
    "build_commission_cashflow",
    # clearing fees
    "ClearingFeeKind",
    "ClearingFeeSpec",
    "build_clearing_fee_cashflow",
    # exchange fees
    "ExchangeFeeKind",
    "VenueFeeSchedule",
    "ExchangeFeeSpec",
    "build_exchange_fee_cashflow",
    # brokerage
    "BrokerageRole",
    "BrokerSplitAllocation",
    "BrokerageSpec",
    "build_brokerage_cashflow",
    "build_split_brokerage_cashflows",
    # taxes
    "TaxKind",
    "TaxInclusionMode",
    "TaxRuleReference",
    "TaxSpec",
    "TaxCalculationOutcome",
    "build_tax_cashflow",
    # duties
    "DutyKind",
    "DutyValuationBasis",
    "DutyRuleReference",
    "DutySpec",
    "DutyCalculationOutcome",
    "build_duty_cashflow",
    # penalties
    "PenaltyKind",
    "PenaltySpec",
    "build_penalty_cashflow",
    # late payment
    "LatePaymentChargeMode",
    "LatePaymentSpec",
    "LatePaymentOutcome",
    "build_late_payment_cashflow",
    # discounts
    "DiscountKind",
    "DiscountTreatment",
    "DiscountSpec",
    "DiscountOutcome",
    "build_discount",
    # rebates
    "RebateKind",
    "RebateConditionStatus",
    "RebateSpec",
    "RebateOutcome",
    "build_rebate_cashflow",
    # gross-up
    "GrossUpMode",
    "GrossUpSpec",
    "GrossUpOutcome",
    "build_gross_up_cashflows",
)
