"""Core enumerations for cashflow classification, economic purpose, direction, and independent state dimensions."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ..specifications.identifiers import _text

__all__ = (
    "CashFlowCategory",
    "CashFlowType",
    "CustomCashFlowType",
    "EconomicPurpose",
    "CashFlowDirection",
    "CashFlowStatus",
    "CalculationStatus",
    "ObligationStatus",
    "InvoiceStatus",
    "PaymentStatus",
    "DueStatus",
    "RecordStatus",
    "AmountCertainty",
    "SettlementMethod",
    "NettingEligibility",
    "CashFlowComponentKind",
    "cashflow_category_for",
    "default_economic_purpose_for",
)


class CashFlowCategory(StrEnum):
    """High-level contractual category grouping cashflow types."""

    COMMODITY_PURCHASE = "commodity_purchase"
    DERIVATIVES = "derivatives"
    PREMIUMS = "premiums"
    SETTLEMENT = "settlement"
    FINANCING = "financing"
    MARGIN = "margin"
    LOGISTICS = "logistics"
    CAPACITY = "capacity"
    PHYSICAL_ADJUSTMENTS = "physical_adjustments"
    COMMERCIAL_CHARGES = "commercial_charges"
    TAXATION = "taxation"
    COMPENSATION = "compensation"
    ENVIRONMENTAL = "environmental"
    TERMINATION = "termination"
    CUSTOM = "custom"


class EconomicPurpose(StrEnum):
    """Economic purpose of a monetary transfer, preventing misattribution in P&L and revenue."""

    PURCHASE_CONSIDERATION = "purchase_consideration"
    REALISED_DERIVATIVE_SETTLEMENT = "realised_derivative_settlement"
    COLLATERAL_MOVEMENT = "collateral_movement"
    FINANCING_PRINCIPAL = "financing_principal"
    FINANCING_EXPENSE_OR_INCOME = "financing_expense_or_income"
    SERVICE_CHARGE = "service_charge"
    TAX = "tax"
    COMPENSATION = "compensation"
    REFUND_OR_CORRECTION = "refund_or_correction"
    OTHER = "other"

    @property
    def is_balance_sheet_transfer(self) -> bool:
        """True for collateral and financing principal movements that are NOT trading profit or revenue."""
        return self in {
            EconomicPurpose.COLLATERAL_MOVEMENT,
            EconomicPurpose.FINANCING_PRINCIPAL,
        }

    @property
    def is_trading_pnl_component(self) -> bool:
        """False for collateral movements, financing principal, and pass-through taxes."""
        return self not in {
            EconomicPurpose.COLLATERAL_MOVEMENT,
            EconomicPurpose.FINANCING_PRINCIPAL,
            EconomicPurpose.TAX,
        }

    @property
    def is_commodity_revenue_or_cost(self) -> bool:
        """True only for physical commodity purchase/sale consideration."""
        return self is EconomicPurpose.PURCHASE_CONSIDERATION


class CashFlowType(StrEnum):
    """Instrument-independent classification of contractual monetary obligations."""

    # Commodity purchase
    PURCHASE = "purchase"
    SALE = "sale"
    COMMODITY_PAYMENT = "commodity_payment"
    DELIVERY_PAYMENT = "delivery_payment"
    INVOICE_PAYMENT = "invoice_payment"

    # Derivatives
    FORWARD_SETTLEMENT = "forward_settlement"
    SWAP_SETTLEMENT = "swap_settlement"
    FUTURES_SETTLEMENT = "futures_settlement"
    OPTION_SETTLEMENT = "option_settlement"
    EXERCISE_SETTLEMENT = "exercise_settlement"

    # Premiums
    PREMIUM = "premium"
    UPFRONT_PREMIUM = "upfront_premium"
    DEFERRED_PREMIUM = "deferred_premium"
    PERIODIC_PREMIUM = "periodic_premium"

    # Settlement
    FINAL_SETTLEMENT = "final_settlement"
    PERIODIC_SETTLEMENT = "periodic_settlement"
    PROVISIONAL_SETTLEMENT = "provisional_settlement"
    PROVISIONAL_PAYMENT = "provisional_payment"
    ADJUSTMENT = "adjustment"
    TRUE_UP = "true_up"

    # Financing
    PRINCIPAL = "principal"
    ADVANCE = "advance"
    REPAYMENT = "repayment"
    COUPON = "coupon"
    INTEREST = "interest"
    PREPAYMENT = "prepayment"
    DISCOUNT_CHARGE = "discount_charge"
    COMMITMENT_FEE = "commitment_fee"
    FINANCING_FEE = "financing_fee"
    REPO = "repo"

    # Margin & collateral
    INITIAL_MARGIN = "initial_margin"
    VARIATION_MARGIN = "variation_margin"
    MAINTENANCE_MARGIN = "maintenance_margin"
    MARGIN_CALL = "margin_call"
    COLLATERAL_TRANSFER = "collateral_transfer"
    COLLATERAL_RETURN = "collateral_return"
    COLLATERAL_INTEREST = "collateral_interest"

    # Logistics
    FREIGHT = "freight"
    CHARTER_HIRE = "charter_hire"
    STORAGE_FEE = "storage_fee"
    TRANSPORT_FEE = "transport_fee"
    HANDLING_FEE = "handling_fee"
    PROCESSING_FEE = "processing_fee"
    DEMURRAGE = "demurrage"
    DESPATCH = "despatch"
    DEADFREIGHT = "deadfreight"
    BUNKER_ADJUSTMENT = "bunker_adjustment"
    PORT_CHARGE = "port_charge"

    # Capacity
    CAPACITY_RESERVATION = "capacity_reservation"
    CAPACITY_UTILISATION = "capacity_utilisation"
    CAPACITY_AVAILABILITY = "capacity_availability"
    CAPACITY_OVERRUN = "capacity_overrun"
    CAPACITY_FEE = "capacity_fee"
    TAKE_OR_PAY = "take_or_pay"
    SHIP_OR_PAY = "ship_or_pay"
    MAKE_UP = "make_up"
    IMBALANCE_CHARGE = "imbalance_charge"

    # Physical adjustments
    QUALITY_ADJUSTMENT = "quality_adjustment"
    QUANTITY_ADJUSTMENT = "quantity_adjustment"
    LOCATION_ADJUSTMENT = "location_adjustment"
    MOISTURE_ADJUSTMENT = "moisture_adjustment"
    HEAT_CONTENT_ADJUSTMENT = "heat_content_adjustment"
    BYPRODUCT_CREDIT = "byproduct_credit"

    # Commercial charges
    COMMISSION = "commission"
    FEE = "fee"
    ROYALTY = "royalty"
    INSPECTION_FEE = "inspection_fee"
    BROKERAGE = "brokerage"
    CLEARING_FEE = "clearing_fee"
    EXCHANGE_FEE = "exchange_fee"
    DISCOUNT = "discount"

    # Taxation
    TAX = "tax"
    DUTY = "duty"
    LEVY = "levy"
    WITHHOLDING = "withholding"
    GROSS_UP = "gross_up"

    # Compensation
    PENALTY = "penalty"
    DAMAGES = "damages"
    REBATE = "rebate"
    REFUND = "refund"
    INSURANCE_PAYOUT = "insurance_payout"
    LATE_PAYMENT = "late_payment"

    # Environmental
    ALLOWANCE_PAYMENT = "allowance_payment"
    CERTIFICATE_PAYMENT = "certificate_payment"
    ISSUANCE_PAYMENT = "issuance_payment"
    PERFORMANCE_PAYMENT = "performance_payment"
    COMPLIANCE_PAYMENT = "compliance_payment"
    COMPLIANCE_CHARGE = "compliance_charge"

    # Termination
    EARLY_TERMINATION = "early_termination"
    CANCELLATION_FEE = "cancellation_fee"
    CLOSEOUT = "closeout"
    BREAK_FEE = "break_fee"
    TERMINATION = "termination"

    # General contractual / extensible fallback
    FIXED = "fixed"
    FLOATING = "floating"
    INDEXED = "indexed"
    UPFRONT = "upfront"
    DEFERRED = "deferred"
    CONTINGENT = "contingent"
    CONDITIONAL = "conditional"
    CUSTOM = "custom"

    @property
    def category(self) -> CashFlowCategory:
        return _TYPE_TO_CATEGORY[self]

    @property
    def default_economic_purpose(self) -> EconomicPurpose:
        return _TYPE_TO_ECONOMIC_PURPOSE[self]


@dataclass(frozen=True, slots=True, kw_only=True)
class CustomCashFlowType:
    """User-extensible specialised cashflow type supplied without modifying Commodex."""

    code: str
    category: CashFlowCategory = CashFlowCategory.CUSTOM
    default_economic_purpose: EconomicPurpose = EconomicPurpose.OTHER
    description: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "code", _text(self.code, "CustomCashFlowType.code"))
        cat = self.category if isinstance(self.category, CashFlowCategory) else CashFlowCategory(str(self.category))
        ep = (
            self.default_economic_purpose
            if isinstance(self.default_economic_purpose, EconomicPurpose)
            else EconomicPurpose(str(self.default_economic_purpose))
        )
        object.__setattr__(self, "category", cat)
        object.__setattr__(self, "default_economic_purpose", ep)
        if self.description is not None:
            object.__setattr__(self, "description", _text(self.description, "CustomCashFlowType.description"))

    @property
    def value(self) -> str:
        return self.code

    def __str__(self) -> str:
        return self.code


_TYPE_TO_CATEGORY: dict[CashFlowType, CashFlowCategory] = {
    # Commodity purchase
    CashFlowType.PURCHASE: CashFlowCategory.COMMODITY_PURCHASE,
    CashFlowType.SALE: CashFlowCategory.COMMODITY_PURCHASE,
    CashFlowType.COMMODITY_PAYMENT: CashFlowCategory.COMMODITY_PURCHASE,
    CashFlowType.DELIVERY_PAYMENT: CashFlowCategory.COMMODITY_PURCHASE,
    CashFlowType.INVOICE_PAYMENT: CashFlowCategory.COMMODITY_PURCHASE,
    # Derivatives
    CashFlowType.FORWARD_SETTLEMENT: CashFlowCategory.DERIVATIVES,
    CashFlowType.SWAP_SETTLEMENT: CashFlowCategory.DERIVATIVES,
    CashFlowType.FUTURES_SETTLEMENT: CashFlowCategory.DERIVATIVES,
    CashFlowType.OPTION_SETTLEMENT: CashFlowCategory.DERIVATIVES,
    CashFlowType.EXERCISE_SETTLEMENT: CashFlowCategory.DERIVATIVES,
    # Premiums
    CashFlowType.PREMIUM: CashFlowCategory.PREMIUMS,
    CashFlowType.UPFRONT_PREMIUM: CashFlowCategory.PREMIUMS,
    CashFlowType.DEFERRED_PREMIUM: CashFlowCategory.PREMIUMS,
    CashFlowType.PERIODIC_PREMIUM: CashFlowCategory.PREMIUMS,
    # Settlement
    CashFlowType.FINAL_SETTLEMENT: CashFlowCategory.SETTLEMENT,
    CashFlowType.PERIODIC_SETTLEMENT: CashFlowCategory.SETTLEMENT,
    CashFlowType.PROVISIONAL_SETTLEMENT: CashFlowCategory.SETTLEMENT,
    CashFlowType.PROVISIONAL_PAYMENT: CashFlowCategory.SETTLEMENT,
    CashFlowType.ADJUSTMENT: CashFlowCategory.SETTLEMENT,
    CashFlowType.TRUE_UP: CashFlowCategory.SETTLEMENT,
    # Financing
    CashFlowType.PRINCIPAL: CashFlowCategory.FINANCING,
    CashFlowType.ADVANCE: CashFlowCategory.FINANCING,
    CashFlowType.REPAYMENT: CashFlowCategory.FINANCING,
    CashFlowType.COUPON: CashFlowCategory.FINANCING,
    CashFlowType.INTEREST: CashFlowCategory.FINANCING,
    CashFlowType.PREPAYMENT: CashFlowCategory.FINANCING,
    CashFlowType.DISCOUNT_CHARGE: CashFlowCategory.FINANCING,
    CashFlowType.COMMITMENT_FEE: CashFlowCategory.FINANCING,
    CashFlowType.FINANCING_FEE: CashFlowCategory.FINANCING,
    CashFlowType.REPO: CashFlowCategory.FINANCING,
    # Margin
    CashFlowType.INITIAL_MARGIN: CashFlowCategory.MARGIN,
    CashFlowType.VARIATION_MARGIN: CashFlowCategory.MARGIN,
    CashFlowType.MAINTENANCE_MARGIN: CashFlowCategory.MARGIN,
    CashFlowType.MARGIN_CALL: CashFlowCategory.MARGIN,
    CashFlowType.COLLATERAL_TRANSFER: CashFlowCategory.MARGIN,
    CashFlowType.COLLATERAL_RETURN: CashFlowCategory.MARGIN,
    CashFlowType.COLLATERAL_INTEREST: CashFlowCategory.MARGIN,
    # Logistics
    CashFlowType.FREIGHT: CashFlowCategory.LOGISTICS,
    CashFlowType.CHARTER_HIRE: CashFlowCategory.LOGISTICS,
    CashFlowType.STORAGE_FEE: CashFlowCategory.LOGISTICS,
    CashFlowType.TRANSPORT_FEE: CashFlowCategory.LOGISTICS,
    CashFlowType.HANDLING_FEE: CashFlowCategory.LOGISTICS,
    CashFlowType.PROCESSING_FEE: CashFlowCategory.LOGISTICS,
    CashFlowType.DEMURRAGE: CashFlowCategory.LOGISTICS,
    CashFlowType.DESPATCH: CashFlowCategory.LOGISTICS,
    CashFlowType.DEADFREIGHT: CashFlowCategory.LOGISTICS,
    CashFlowType.BUNKER_ADJUSTMENT: CashFlowCategory.LOGISTICS,
    CashFlowType.PORT_CHARGE: CashFlowCategory.LOGISTICS,
    # Capacity
    CashFlowType.CAPACITY_RESERVATION: CashFlowCategory.CAPACITY,
    CashFlowType.CAPACITY_UTILISATION: CashFlowCategory.CAPACITY,
    CashFlowType.CAPACITY_AVAILABILITY: CashFlowCategory.CAPACITY,
    CashFlowType.CAPACITY_OVERRUN: CashFlowCategory.CAPACITY,
    CashFlowType.CAPACITY_FEE: CashFlowCategory.CAPACITY,
    CashFlowType.TAKE_OR_PAY: CashFlowCategory.CAPACITY,
    CashFlowType.SHIP_OR_PAY: CashFlowCategory.CAPACITY,
    CashFlowType.MAKE_UP: CashFlowCategory.CAPACITY,
    CashFlowType.IMBALANCE_CHARGE: CashFlowCategory.CAPACITY,
    # Physical adjustments
    CashFlowType.QUALITY_ADJUSTMENT: CashFlowCategory.PHYSICAL_ADJUSTMENTS,
    CashFlowType.QUANTITY_ADJUSTMENT: CashFlowCategory.PHYSICAL_ADJUSTMENTS,
    CashFlowType.LOCATION_ADJUSTMENT: CashFlowCategory.PHYSICAL_ADJUSTMENTS,
    CashFlowType.MOISTURE_ADJUSTMENT: CashFlowCategory.PHYSICAL_ADJUSTMENTS,
    CashFlowType.HEAT_CONTENT_ADJUSTMENT: CashFlowCategory.PHYSICAL_ADJUSTMENTS,
    CashFlowType.BYPRODUCT_CREDIT: CashFlowCategory.PHYSICAL_ADJUSTMENTS,
    # Commercial charges
    CashFlowType.COMMISSION: CashFlowCategory.COMMERCIAL_CHARGES,
    CashFlowType.FEE: CashFlowCategory.COMMERCIAL_CHARGES,
    CashFlowType.ROYALTY: CashFlowCategory.COMMERCIAL_CHARGES,
    CashFlowType.INSPECTION_FEE: CashFlowCategory.COMMERCIAL_CHARGES,
    CashFlowType.BROKERAGE: CashFlowCategory.COMMERCIAL_CHARGES,
    CashFlowType.CLEARING_FEE: CashFlowCategory.COMMERCIAL_CHARGES,
    CashFlowType.EXCHANGE_FEE: CashFlowCategory.COMMERCIAL_CHARGES,
    CashFlowType.DISCOUNT: CashFlowCategory.COMMERCIAL_CHARGES,
    # Taxation
    CashFlowType.TAX: CashFlowCategory.TAXATION,
    CashFlowType.DUTY: CashFlowCategory.TAXATION,
    CashFlowType.LEVY: CashFlowCategory.TAXATION,
    CashFlowType.WITHHOLDING: CashFlowCategory.TAXATION,
    CashFlowType.GROSS_UP: CashFlowCategory.TAXATION,
    # Compensation
    CashFlowType.PENALTY: CashFlowCategory.COMPENSATION,
    CashFlowType.DAMAGES: CashFlowCategory.COMPENSATION,
    CashFlowType.REBATE: CashFlowCategory.COMPENSATION,
    CashFlowType.REFUND: CashFlowCategory.COMPENSATION,
    CashFlowType.INSURANCE_PAYOUT: CashFlowCategory.COMPENSATION,
    CashFlowType.LATE_PAYMENT: CashFlowCategory.COMPENSATION,
    # Environmental
    CashFlowType.ALLOWANCE_PAYMENT: CashFlowCategory.ENVIRONMENTAL,
    CashFlowType.CERTIFICATE_PAYMENT: CashFlowCategory.ENVIRONMENTAL,
    CashFlowType.ISSUANCE_PAYMENT: CashFlowCategory.ENVIRONMENTAL,
    CashFlowType.PERFORMANCE_PAYMENT: CashFlowCategory.ENVIRONMENTAL,
    CashFlowType.COMPLIANCE_PAYMENT: CashFlowCategory.ENVIRONMENTAL,
    CashFlowType.COMPLIANCE_CHARGE: CashFlowCategory.ENVIRONMENTAL,
    # Termination
    CashFlowType.EARLY_TERMINATION: CashFlowCategory.TERMINATION,
    CashFlowType.CANCELLATION_FEE: CashFlowCategory.TERMINATION,
    CashFlowType.CLOSEOUT: CashFlowCategory.TERMINATION,
    CashFlowType.BREAK_FEE: CashFlowCategory.TERMINATION,
    CashFlowType.TERMINATION: CashFlowCategory.TERMINATION,
    # General / custom
    CashFlowType.FIXED: CashFlowCategory.CUSTOM,
    CashFlowType.FLOATING: CashFlowCategory.CUSTOM,
    CashFlowType.INDEXED: CashFlowCategory.CUSTOM,
    CashFlowType.UPFRONT: CashFlowCategory.CUSTOM,
    CashFlowType.DEFERRED: CashFlowCategory.CUSTOM,
    CashFlowType.CONTINGENT: CashFlowCategory.CUSTOM,
    CashFlowType.CONDITIONAL: CashFlowCategory.CUSTOM,
    CashFlowType.CUSTOM: CashFlowCategory.CUSTOM,
}

_TYPE_TO_ECONOMIC_PURPOSE: dict[CashFlowType, EconomicPurpose] = {
    # Commodity purchase
    CashFlowType.PURCHASE: EconomicPurpose.PURCHASE_CONSIDERATION,
    CashFlowType.SALE: EconomicPurpose.PURCHASE_CONSIDERATION,
    CashFlowType.COMMODITY_PAYMENT: EconomicPurpose.PURCHASE_CONSIDERATION,
    CashFlowType.DELIVERY_PAYMENT: EconomicPurpose.PURCHASE_CONSIDERATION,
    CashFlowType.INVOICE_PAYMENT: EconomicPurpose.PURCHASE_CONSIDERATION,
    # Derivatives
    CashFlowType.FORWARD_SETTLEMENT: EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
    CashFlowType.SWAP_SETTLEMENT: EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
    CashFlowType.FUTURES_SETTLEMENT: EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
    CashFlowType.OPTION_SETTLEMENT: EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
    CashFlowType.EXERCISE_SETTLEMENT: EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
    # Premiums
    CashFlowType.PREMIUM: EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
    CashFlowType.UPFRONT_PREMIUM: EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
    CashFlowType.DEFERRED_PREMIUM: EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
    CashFlowType.PERIODIC_PREMIUM: EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
    # Settlement
    CashFlowType.FINAL_SETTLEMENT: EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
    CashFlowType.PERIODIC_SETTLEMENT: EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
    CashFlowType.PROVISIONAL_SETTLEMENT: EconomicPurpose.PURCHASE_CONSIDERATION,
    CashFlowType.PROVISIONAL_PAYMENT: EconomicPurpose.PURCHASE_CONSIDERATION,
    CashFlowType.ADJUSTMENT: EconomicPurpose.REFUND_OR_CORRECTION,
    CashFlowType.TRUE_UP: EconomicPurpose.REFUND_OR_CORRECTION,
    # Financing
    CashFlowType.PRINCIPAL: EconomicPurpose.FINANCING_PRINCIPAL,
    CashFlowType.ADVANCE: EconomicPurpose.FINANCING_PRINCIPAL,
    CashFlowType.REPAYMENT: EconomicPurpose.FINANCING_PRINCIPAL,
    CashFlowType.PREPAYMENT: EconomicPurpose.FINANCING_PRINCIPAL,
    CashFlowType.REPO: EconomicPurpose.FINANCING_PRINCIPAL,
    CashFlowType.COUPON: EconomicPurpose.FINANCING_EXPENSE_OR_INCOME,
    CashFlowType.INTEREST: EconomicPurpose.FINANCING_EXPENSE_OR_INCOME,
    CashFlowType.DISCOUNT_CHARGE: EconomicPurpose.FINANCING_EXPENSE_OR_INCOME,
    CashFlowType.COMMITMENT_FEE: EconomicPurpose.FINANCING_EXPENSE_OR_INCOME,
    CashFlowType.FINANCING_FEE: EconomicPurpose.FINANCING_EXPENSE_OR_INCOME,
    # Margin
    CashFlowType.INITIAL_MARGIN: EconomicPurpose.COLLATERAL_MOVEMENT,
    CashFlowType.VARIATION_MARGIN: EconomicPurpose.COLLATERAL_MOVEMENT,
    CashFlowType.MAINTENANCE_MARGIN: EconomicPurpose.COLLATERAL_MOVEMENT,
    CashFlowType.MARGIN_CALL: EconomicPurpose.COLLATERAL_MOVEMENT,
    CashFlowType.COLLATERAL_TRANSFER: EconomicPurpose.COLLATERAL_MOVEMENT,
    CashFlowType.COLLATERAL_RETURN: EconomicPurpose.COLLATERAL_MOVEMENT,
    CashFlowType.COLLATERAL_INTEREST: EconomicPurpose.FINANCING_EXPENSE_OR_INCOME,
    # Logistics
    CashFlowType.FREIGHT: EconomicPurpose.SERVICE_CHARGE,
    CashFlowType.CHARTER_HIRE: EconomicPurpose.SERVICE_CHARGE,
    CashFlowType.STORAGE_FEE: EconomicPurpose.SERVICE_CHARGE,
    CashFlowType.TRANSPORT_FEE: EconomicPurpose.SERVICE_CHARGE,
    CashFlowType.HANDLING_FEE: EconomicPurpose.SERVICE_CHARGE,
    CashFlowType.PROCESSING_FEE: EconomicPurpose.SERVICE_CHARGE,
    CashFlowType.DEMURRAGE: EconomicPurpose.COMPENSATION,
    CashFlowType.DESPATCH: EconomicPurpose.COMPENSATION,
    CashFlowType.DEADFREIGHT: EconomicPurpose.COMPENSATION,
    CashFlowType.BUNKER_ADJUSTMENT: EconomicPurpose.SERVICE_CHARGE,
    CashFlowType.PORT_CHARGE: EconomicPurpose.SERVICE_CHARGE,
    # Capacity
    CashFlowType.CAPACITY_RESERVATION: EconomicPurpose.SERVICE_CHARGE,
    CashFlowType.CAPACITY_UTILISATION: EconomicPurpose.SERVICE_CHARGE,
    CashFlowType.CAPACITY_AVAILABILITY: EconomicPurpose.SERVICE_CHARGE,
    CashFlowType.CAPACITY_OVERRUN: EconomicPurpose.COMPENSATION,
    CashFlowType.CAPACITY_FEE: EconomicPurpose.SERVICE_CHARGE,
    CashFlowType.TAKE_OR_PAY: EconomicPurpose.COMPENSATION,
    CashFlowType.SHIP_OR_PAY: EconomicPurpose.COMPENSATION,
    CashFlowType.MAKE_UP: EconomicPurpose.REFUND_OR_CORRECTION,
    CashFlowType.IMBALANCE_CHARGE: EconomicPurpose.COMPENSATION,
    # Physical adjustments
    CashFlowType.QUALITY_ADJUSTMENT: EconomicPurpose.PURCHASE_CONSIDERATION,
    CashFlowType.QUANTITY_ADJUSTMENT: EconomicPurpose.PURCHASE_CONSIDERATION,
    CashFlowType.LOCATION_ADJUSTMENT: EconomicPurpose.PURCHASE_CONSIDERATION,
    CashFlowType.MOISTURE_ADJUSTMENT: EconomicPurpose.PURCHASE_CONSIDERATION,
    CashFlowType.HEAT_CONTENT_ADJUSTMENT: EconomicPurpose.PURCHASE_CONSIDERATION,
    CashFlowType.BYPRODUCT_CREDIT: EconomicPurpose.PURCHASE_CONSIDERATION,
    # Commercial charges
    CashFlowType.COMMISSION: EconomicPurpose.SERVICE_CHARGE,
    CashFlowType.FEE: EconomicPurpose.SERVICE_CHARGE,
    CashFlowType.ROYALTY: EconomicPurpose.SERVICE_CHARGE,
    CashFlowType.INSPECTION_FEE: EconomicPurpose.SERVICE_CHARGE,
    CashFlowType.BROKERAGE: EconomicPurpose.SERVICE_CHARGE,
    CashFlowType.CLEARING_FEE: EconomicPurpose.SERVICE_CHARGE,
    CashFlowType.EXCHANGE_FEE: EconomicPurpose.SERVICE_CHARGE,
    CashFlowType.DISCOUNT: EconomicPurpose.REFUND_OR_CORRECTION,
    # Taxation
    CashFlowType.TAX: EconomicPurpose.TAX,
    CashFlowType.DUTY: EconomicPurpose.TAX,
    CashFlowType.LEVY: EconomicPurpose.TAX,
    CashFlowType.WITHHOLDING: EconomicPurpose.TAX,
    CashFlowType.GROSS_UP: EconomicPurpose.TAX,
    # Compensation
    CashFlowType.PENALTY: EconomicPurpose.COMPENSATION,
    CashFlowType.DAMAGES: EconomicPurpose.COMPENSATION,
    CashFlowType.REBATE: EconomicPurpose.REFUND_OR_CORRECTION,
    CashFlowType.REFUND: EconomicPurpose.REFUND_OR_CORRECTION,
    CashFlowType.INSURANCE_PAYOUT: EconomicPurpose.COMPENSATION,
    CashFlowType.LATE_PAYMENT: EconomicPurpose.COMPENSATION,
    # Environmental
    CashFlowType.ALLOWANCE_PAYMENT: EconomicPurpose.PURCHASE_CONSIDERATION,
    CashFlowType.CERTIFICATE_PAYMENT: EconomicPurpose.PURCHASE_CONSIDERATION,
    CashFlowType.ISSUANCE_PAYMENT: EconomicPurpose.SERVICE_CHARGE,
    CashFlowType.PERFORMANCE_PAYMENT: EconomicPurpose.COMPENSATION,
    CashFlowType.COMPLIANCE_PAYMENT: EconomicPurpose.COMPENSATION,
    CashFlowType.COMPLIANCE_CHARGE: EconomicPurpose.COMPENSATION,
    # Termination
    CashFlowType.EARLY_TERMINATION: EconomicPurpose.COMPENSATION,
    CashFlowType.CANCELLATION_FEE: EconomicPurpose.COMPENSATION,
    CashFlowType.CLOSEOUT: EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
    CashFlowType.BREAK_FEE: EconomicPurpose.COMPENSATION,
    CashFlowType.TERMINATION: EconomicPurpose.COMPENSATION,
    # General / custom
    CashFlowType.FIXED: EconomicPurpose.OTHER,
    CashFlowType.FLOATING: EconomicPurpose.OTHER,
    CashFlowType.INDEXED: EconomicPurpose.OTHER,
    CashFlowType.UPFRONT: EconomicPurpose.OTHER,
    CashFlowType.DEFERRED: EconomicPurpose.OTHER,
    CashFlowType.CONTINGENT: EconomicPurpose.OTHER,
    CashFlowType.CONDITIONAL: EconomicPurpose.OTHER,
    CashFlowType.CUSTOM: EconomicPurpose.OTHER,
}


def cashflow_category_for(cashflow_type: CashFlowType | CustomCashFlowType) -> CashFlowCategory:
    """Return the :class:`CashFlowCategory` for any built-in or custom cashflow type."""
    if isinstance(cashflow_type, (CashFlowType, CustomCashFlowType)):
        return cashflow_type.category
    return CashFlowType(str(cashflow_type)).category


def default_economic_purpose_for(cashflow_type: CashFlowType | CustomCashFlowType) -> EconomicPurpose:
    """Return the default :class:`EconomicPurpose` for any built-in or custom cashflow type."""
    if isinstance(cashflow_type, (CashFlowType, CustomCashFlowType)):
        return cashflow_type.default_economic_purpose
    return CashFlowType(str(cashflow_type)).default_economic_purpose


class CashFlowDirection(StrEnum):
    """Directional perspective of a monetary cashflow relative to the reporting party."""

    RECEIVE = "receive"
    PAY = "pay"
    NEUTRAL = "neutral"

    @property
    def sign(self) -> Decimal:
        if self is CashFlowDirection.RECEIVE:
            return Decimal("1")
        if self is CashFlowDirection.PAY:
            return Decimal("-1")
        return Decimal("0")

    def reversed(self) -> CashFlowDirection:
        if self is CashFlowDirection.RECEIVE:
            return CashFlowDirection.PAY
        if self is CashFlowDirection.PAY:
            return CashFlowDirection.RECEIVE
        return CashFlowDirection.NEUTRAL


class CashFlowStatus(StrEnum):
    """Summary operational status of a cashflow (supplemented by multi-dimensional ``CashFlowState``)."""

    PROJECTED = "projected"
    INDICATIVE = "indicative"
    PROVISIONAL = "provisional"
    CONFIRMED = "confirmed"
    INVOICED = "invoiced"
    SCHEDULED = "scheduled"
    PARTIALLY_SETTLED = "partially_settled"
    SETTLED = "settled"
    FAILED = "failed"
    REVERSED = "reversed"
    CANCELLED = "cancelled"
    SUPERSEDED = "superseded"
    UNRESOLVED = "unresolved"


class CalculationStatus(StrEnum):
    """Independent calculation determination state."""

    UNRESOLVED = "unresolved"
    PARTIAL = "partial"
    ESTIMATED = "estimated"
    PROJECTED = "projected"
    DETERMINED = "determined"


class ObligationStatus(StrEnum):
    """Independent legal/contractual obligation state."""

    CONDITIONAL = "conditional"
    ACTIVE = "active"
    CANCELLED = "cancelled"
    EXTINGUISHED = "extinguished"


class InvoiceStatus(StrEnum):
    """Independent invoicing and billing state."""

    UNINVOICED = "uninvoiced"
    PROVISIONAL = "provisional"
    FINAL = "final"
    DISPUTED = "disputed"
    CREDIT_NOTED = "credit_noted"


class PaymentStatus(StrEnum):
    """Independent cash payment / settlement execution state."""

    UNPAID = "unpaid"
    PARTIALLY_PAID = "partially_paid"
    PAID = "paid"
    FAILED = "failed"
    REVERSED = "reversed"


class DueStatus(StrEnum):
    """Derived payment timeliness status computed from evaluation time, deadline, and outstanding amount."""

    NOT_YET_DUE = "not_yet_due"
    DUE = "due"
    OVERDUE = "overdue"
    NOT_APPLICABLE = "not_applicable"


class RecordStatus(StrEnum):
    """Independent audit record versioning state."""

    ORIGINAL = "original"
    AMENDED = "amended"
    SUPERSEDED = "superseded"


class AmountCertainty(StrEnum):
    """Epistemological certainty of a cashflow's monetary amount."""

    KNOWN = "known"
    ZERO = "zero"
    PROVISIONAL = "provisional"
    ESTIMATED = "estimated"
    PROJECTED = "projected"
    PARTIAL = "partial"
    FORMULA = "formula"
    CONDITIONAL = "conditional"
    CONTINGENT = "contingent"
    SCENARIO = "scenario"
    UNRESOLVED = "unresolved"


class SettlementMethod(StrEnum):
    """Operational payment/settlement mechanism."""

    CASH_WIRE = "cash_wire"
    CLEARING_HOUSE = "clearing_house"
    NET_SETTLEMENT = "net_settlement"
    DIRECT_DEBIT = "direct_debit"
    LETTER_OF_CREDIT = "letter_of_credit"
    OPEN_ACCOUNT = "open_account"
    PREPAYMENT_OFFSET = "prepayment_offset"
    COLLATERAL_TRANSFER = "collateral_transfer"
    BOOK_TRANSFER = "book_transfer"
    CUSTOM = "custom"


class NettingEligibility(StrEnum):
    """Contractual netting eligibility classification."""

    ELIGIBLE = "eligible"
    INELIGIBLE = "ineligible"
    PAYMENT_ONLY = "payment_only"
    CLOSEOUT_ONLY = "closeout_only"
    BILATERAL_ONLY = "bilateral_only"
    MULTILATERAL_ONLY = "multilateral_only"


class CashFlowComponentKind(StrEnum):
    """Typed classification for granular cashflow sub-components."""

    BASE_AMOUNT = "base_amount"
    QUALITY_ADJUSTMENT = "quality_adjustment"
    QUANTITY_ADJUSTMENT = "quantity_adjustment"
    LOCATION_ADJUSTMENT = "location_adjustment"
    FREIGHT = "freight"
    STORAGE = "storage"
    CAPACITY = "capacity"
    TAX = "tax"
    DUTY = "duty"
    FEE = "fee"
    COMMISSION = "commission"
    DISCOUNT = "discount"
    REBATE = "rebate"
    PENALTY = "penalty"
    INTEREST = "interest"
    FX_ADJUSTMENT = "fx_adjustment"
    TRUE_UP = "true_up"
    CUSTOM = "custom"
