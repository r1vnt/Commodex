"""Enumerated vocabularies for contractual commodity payment conventions."""

from __future__ import annotations

from enum import StrEnum

__all__ = [
    "DocumentaryCollectionType",
    "InvoiceIssuanceTrigger",
    "LatePaymentInterestBasis",
    "LetterOfCreditType",
    "PaymentAnchorType",
    "PaymentBasisType",
    "PaymentLagUnit",
    "PaymentTermType",
]


class PaymentTermType(StrEnum):
    """Canonical contractual payment terms (13 supported definitions)."""

    ADVANCE_PAYMENT = "advance_payment"
    """Payment before delivery."""

    CASH_ON_DELIVERY = "cash_on_delivery"
    """Payment linked to delivery."""

    CASH_AGAINST_DOCUMENTS = "cash_against_documents"
    """Payment against presentation of required documents."""

    NET_N = "net_n"
    """Payment after a specified number of calendar or business days."""

    END_OF_MONTH = "end_of_month"
    """Payment relative to the end of the delivery or invoice month."""

    INVOICE_DATE = "invoice_date"
    """Payment relative to commercial invoice issuance."""

    BILL_OF_LADING = "bill_of_lading"
    """Payment relative to shipment bill-of-lading date."""

    PROVISIONAL_PAYMENT = "provisional_payment"
    """Initial payment subject to later finalisation and true-up adjustment."""

    INSTALMENT_PAYMENT = "instalment_payment"
    """Multiple scheduled milestone or tranche payments."""

    DEFERRED_PAYMENT = "deferred_payment"
    """Contractually agreed later payment."""

    OPEN_ACCOUNT = "open_account"
    """Bilateral open-account payment arrangement."""

    LETTER_OF_CREDIT = "letter_of_credit"
    """Documentary letter-of-credit payment convention."""

    DOCUMENTARY_COLLECTION = "documentary_collection"
    """Bank-intermediated documentary collection arrangement (D/P or D/A)."""


class PaymentAnchorType(StrEnum):
    """Contractual anchor date from which payment lags are counted."""

    TRADE_DATE = "trade_date"
    DELIVERY_DATE = "delivery_date"
    END_OF_DELIVERY_MONTH = "end_of_delivery_month"
    END_OF_DELIVERY_PERIOD = "end_of_delivery_period"
    INVOICE_DATE = "invoice_date"
    BILL_OF_LADING_DATE = "bill_of_lading_date"
    DOCUMENT_PRESENTATION_DATE = "document_presentation_date"
    NOTICE_DATE = "notice_date"
    FINAL_FIXING_DATE = "final_fixing_date"
    EXPIRY_DATE = "expiry_date"
    EXPLICIT_DATE = "explicit_date"


class PaymentLagUnit(StrEnum):
    """Explicit day-counting basis distinguishing calendar-day vs. business-day payment lags."""

    SAME_DAY = "same_day"
    CALENDAR_DAYS = "calendar_days"
    BUSINESS_DAYS = "business_days"
    DAY_OF_FOLLOWING_MONTH = "day_of_following_month"
    BUSINESS_DAY_OF_FOLLOWING_MONTH = "business_day_of_following_month"


class PaymentBasisType(StrEnum):
    """Monetary basis on which a payment obligation is calculated."""

    FULL_INVOICE = "full_invoice"
    PROVISIONAL_PERCENTAGE = "provisional_percentage"
    MILESTONE_SHARE = "milestone_share"
    NET_SETTLEMENT = "net_settlement"
    GROSS_SETTLEMENT = "gross_settlement"


class LetterOfCreditType(StrEnum):
    """Documentary letter-of-credit structure."""

    SIGHT = "sight"
    USANCE = "usance"
    STANDBY = "standby"
    REVOLVING = "revolving"
    BACK_TO_BACK = "back_to_back"


class DocumentaryCollectionType(StrEnum):
    """Documentary collection settlement structure."""

    DOCUMENTS_AGAINST_PAYMENT = "documents_against_payment"
    DOCUMENTS_AGAINST_ACCEPTANCE = "documents_against_acceptance"


class LatePaymentInterestBasis(StrEnum):
    """Method for accruing contractual late-payment charges."""

    SIMPLE = "simple"
    COMPOUND = "compound"
    FIXED_FEE = "fixed_fee"


class InvoiceIssuanceTrigger(StrEnum):
    """Contractual event triggering issuance of a commercial invoice."""

    ON_DELIVERY = "on_delivery"
    ON_BILL_OF_LADING = "on_bill_of_lading"
    END_OF_MONTH = "end_of_month"
    ON_FINAL_ASSAY = "on_final_assay"
    ON_FIXING = "on_fixing"
    ON_MILESTONE = "on_milestone"
