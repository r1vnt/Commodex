"""Enumerations for exchange-cleared and bilateral collateral conventions."""

from __future__ import annotations

from enum import StrEnum

__all__ = [
    "CollateralArrangementType",
    "CollateralAssetClass",
    "CollateralPartyRole",
    "CollateralTransferStructure",
    "ConcentrationLimitBasis",
    "HaircutMethod",
    "MarginFrequencyType",
    "MarginRoundingDirection",
    "MarginType",
    "NegativeRatePolicy",
    "RehypothecationPermission",
    "RemunerationCompounding",
    "SegregationModel",
    "SubstitutionSettlementOrder",
]


class CollateralArrangementType(StrEnum):
    """High-level contractual collateral arrangement structure."""

    EXCHANGE_CLEARED = "exchange_cleared"
    BILATERAL_CSA = "bilateral_csa"
    TRIPARTY = "triparty"
    BILATERAL_CREDIT_ANNEX = "bilateral_credit_annex"
    CUSTOM = "custom"


class MarginType(StrEnum):
    """Collateral margin obligation category."""

    VARIATION_MARGIN = "variation_margin"
    INITIAL_MARGIN = "initial_margin"
    INDEPENDENT_AMOUNT = "independent_amount"
    DEFAULT_FUND = "default_fund"
    CUSTOM = "custom"


class CollateralAssetClass(StrEnum):
    """Eligible collateral asset classification."""

    CASH = "cash"
    SOVEREIGN_BOND = "sovereign_bond"
    TREASURY_BILL = "treasury_bill"
    AGENCY_BOND = "agency_bond"
    CORPORATE_BOND = "corporate_bond"
    LETTER_OF_CREDIT = "letter_of_credit"
    BANK_GUARANTEE = "bank_guarantee"
    GOLD_BULLION = "gold_bullion"
    PRECIOUS_METALS = "precious_metals"
    COMMODITY_WARRANT = "commodity_warrant"
    MONEY_MARKET_FUND = "money_market_fund"
    EQUITY = "equity"
    CUSTOM = "custom"


class CollateralTransferStructure(StrEnum):
    """Legal transfer mechanism for posted collateral."""

    TITLE_TRANSFER = "title_transfer"
    SECURITY_INTEREST = "security_interest"
    PLEDGE = "pledge"
    DOCUMENTARY_UNDERTAKING = "documentary_undertaking"
    CUSTOM = "custom"


class SegregationModel(StrEnum):
    """Contractual segregation treatment for posted collateral."""

    OMNIBUS = "omnibus"
    INDIVIDUAL_SEGREGATED = "individual_segregated"
    LSOC = "lsoc"
    THIRD_PARTY_CUSTODIAN = "third_party_custodian"
    TRIPARTY_SEGREGATED = "triparty_segregated"
    UNSEGREGATED = "unsegregated"
    CUSTOM = "custom"


class RehypothecationPermission(StrEnum):
    """Explicitly supplied contractual permission to re-use posted collateral."""

    PROHIBITED = "prohibited"
    PERMITTED = "permitted"
    PERMITTED_WITH_CONSENT = "permitted_with_consent"
    PERMITTED_WITH_CAP = "permitted_with_cap"


class ConcentrationLimitBasis(StrEnum):
    """Dimension along which a collateral concentration limit is measured."""

    ISSUER = "issuer"
    ASSET_CLASS = "asset_class"
    CURRENCY = "currency"
    COUNTRY = "country"
    CUSTODIAN_OR_WAREHOUSE = "custodian_or_warehouse"
    INSTRUMENT = "instrument"
    CUSTOM = "custom"


class HaircutMethod(StrEnum):
    """Contractual methodology used to determine a collateral valuation haircut."""

    FIXED_PERCENTAGE = "fixed_percentage"
    MATURITY_SCHEDULE = "maturity_schedule"
    RATING_SCHEDULE = "rating_schedule"
    ASSET_AND_FX_COMBINED = "asset_and_fx_combined"
    EXCHANGE_SCHEDULE_REFERENCE = "exchange_schedule_reference"
    CUSTOM = "custom"


class MarginFrequencyType(StrEnum):
    """Contractual margin valuation and call cadence."""

    DAILY = "daily"
    INTRADAY = "intraday"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    CONTRACTUAL_EVENT = "contractual_event"
    THRESHOLD_BREACH = "threshold_breach"
    CUSTOM = "custom"


class MarginRoundingDirection(StrEnum):
    """Rounding direction applied to margin delivery or return amounts."""

    UP = "up"
    DOWN = "down"
    NEAREST = "nearest"
    TOWARD_POSTER = "toward_poster"
    TOWARD_SECURED_PARTY = "toward_secured_party"


class RemunerationCompounding(StrEnum):
    """Compounding convention for interest accrued on cash collateral."""

    SIMPLE = "simple"
    DAILY_COMPOUNDED = "daily_compounded"
    MONTHLY_COMPOUNDED = "monthly_compounded"
    NONE = "none"


class NegativeRatePolicy(StrEnum):
    """Contractual treatment when the cash collateral remuneration rate is negative."""

    PASS_THROUGH = "pass_through"
    FLOOR_AT_ZERO = "floor_at_zero"
    CUSTOM_FLOOR = "custom_floor"


class SubstitutionSettlementOrder(StrEnum):
    """Required operational order when substituting posted collateral."""

    SIMULTANEOUS = "simultaneous"
    NEW_COLLATERAL_FIRST = "new_collateral_first"
    RELEASE_FIRST = "release_first"


class CollateralPartyRole(StrEnum):
    """Party to which a threshold, MTA, or collateral rule applies."""

    POSTER = "poster"
    RECEIVER = "receiver"
    MUTUAL = "mutual"
    CLEARING_HOUSE = "clearing_house"
    CLEARING_MEMBER = "clearing_member"
    COUNTERPARTY_A = "counterparty_a"
    COUNTERPARTY_B = "counterparty_b"
