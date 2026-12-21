"""Margin and collateral classification enums separating settlement models, asset types, segregation, and clearing."""

from __future__ import annotations

from enum import StrEnum

from ..enums import EconomicPurpose

__all__ = (
    "MarginTypeKind",
    "MarginSettlementModel",
    "CollateralAssetKind",
    "CollateralSegregationKind",
    "ClearingArrangementKind",
    "economic_purpose_for_margin",
)


class MarginTypeKind(StrEnum):
    """Classification of contractual margin and collateral transfers."""

    INITIAL_MARGIN = "initial_margin"
    MAINTENANCE_MARGIN = "maintenance_margin"
    VARIATION_MARGIN = "variation_margin"
    ADDITIONAL_MARGIN = "additional_margin"
    INDEPENDENT_AMOUNT = "independent_amount"
    COLLATERAL_INTEREST = "collateral_interest"
    COLLATERAL_RETURN = "collateral_return"


class MarginSettlementModel(StrEnum):
    """Legal/economic treatment of variation margin transfers."""

    SETTLED_TO_MARKET = "settled_to_market"
    COLLATERALISED_TO_MARKET = "collateralised_to_market"


class CollateralAssetKind(StrEnum):
    """Asset type posted or returned as collateral; ONLY ``CASH`` generates monetary cashflows."""

    CASH = "cash"
    GOVERNMENT_SECURITY = "government_security"
    CORPORATE_SECURITY = "corporate_security"
    WAREHOUSE_RECEIPT = "warehouse_receipt"
    LETTER_OF_CREDIT = "letter_of_credit"
    GOLD_BULLION = "gold_bullion"
    OTHER_NON_CASH = "other_non_cash"

    @property
    def is_cash(self) -> bool:
        return self is CollateralAssetKind.CASH


class CollateralSegregationKind(StrEnum):
    """Custodial segregation arrangement for posted collateral."""

    SEGREGATED_INDIVIDUAL = "segregated_individual"
    SEGREGATED_OMNIBUS = "segregated_omnibus"
    NON_SEGREGATED = "non_segregated"
    CUSTODIAL_THIRD_PARTY = "custodial_third_party"


class ClearingArrangementKind(StrEnum):
    """Bilateral CSA vs centrally cleared (CCP) margining arrangement."""

    BILATERAL = "bilateral"
    CENTRALLY_CLEARED = "centrally_cleared"


def economic_purpose_for_margin(
    margin_type: MarginTypeKind,
    settlement_model: MarginSettlementModel = MarginSettlementModel.COLLATERALISED_TO_MARKET,
) -> EconomicPurpose:
    """Derive canonical :class:`EconomicPurpose` preventing collateral from being miscounted as trading profit."""
    mt = margin_type if isinstance(margin_type, MarginTypeKind) else MarginTypeKind(str(margin_type))
    sm = (
        settlement_model
        if isinstance(settlement_model, MarginSettlementModel)
        else MarginSettlementModel(str(settlement_model))
    )
    if mt is MarginTypeKind.COLLATERAL_INTEREST:
        return EconomicPurpose.FINANCING_EXPENSE_OR_INCOME
    if mt is MarginTypeKind.VARIATION_MARGIN and sm is MarginSettlementModel.SETTLED_TO_MARKET:
        return EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT
    return EconomicPurpose.COLLATERAL_MOVEMENT
