"""Contractual treatment of physical transit, evaporation, and ocean losses."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import cast

__all__ = [
    "TransitLossEvaluation",
    "TransitLossRule",
    "TransitLossTreatment",
    "evaluate_transit_loss",
]


class TransitLossTreatment(StrEnum):
    """Contractual allocation of transit losses between loaded and discharged quantities."""

    BUYER_BEARS = "buyer_bears"
    """Buyer bears transit losses (settlement based on loaded quantity)."""

    SELLER_BEARS = "seller_bears"
    """Seller bears transit losses (settlement based on discharged quantity)."""

    SHARED = "shared"
    """Transit loss is split between seller and buyer per ``seller_share_fraction``."""

    DEDUCTIBLE_FRANCHISE = "deductible_franchise"
    """Loss up to allowance franchise is borne by buyer; only excess loss above allowance is claimed from seller."""

    CONTRACTUAL_ALLOWANCE = "contractual_allowance"
    """Loss within allowance is borne by buyer; if exceeded, entire loss is allocated to seller."""


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _decimal(value: object, name: str, *, allow_negative: bool = False) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and result < 0:
        raise ValueError(f"{name} cannot be negative")
    return result


@dataclass(frozen=True, slots=True)
class TransitLossRule:
    """Contractual rule allocating transit losses (e.g. 0.5% ocean loss franchise)."""

    treatment: TransitLossTreatment | str = TransitLossTreatment.DEDUCTIBLE_FRANCHISE
    allowance_fraction: Decimal = Decimal(0)
    allowance_quantity: Decimal | None = None
    seller_share_fraction: Decimal = Decimal("0.5")
    quantity_unit: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "treatment", TransitLossTreatment(self.treatment))
        af = _decimal(self.allowance_fraction, "allowance_fraction")
        if af > Decimal(1):
            raise ValueError("allowance_fraction cannot exceed 1")
        object.__setattr__(self, "allowance_fraction", af)
        if self.allowance_quantity is not None:
            object.__setattr__(
                self, "allowance_quantity", _decimal(self.allowance_quantity, "allowance_quantity")
            )
        share = _decimal(self.seller_share_fraction, "seller_share_fraction")
        if share > Decimal(1):
            raise ValueError("seller_share_fraction cannot exceed 1")
        object.__setattr__(self, "seller_share_fraction", share)
        object.__setattr__(self, "quantity_unit", _opt_text(self.quantity_unit, "quantity_unit"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


@dataclass(frozen=True, slots=True)
class TransitLossEvaluation:
    """Auditable allocation of transit loss between buyer and seller."""

    loaded_quantity: Decimal
    discharged_quantity: Decimal
    total_loss: Decimal
    allowance_limit: Decimal
    excess_loss: Decimal
    buyer_borne_loss: Decimal
    seller_borne_loss: Decimal
    accepted_settlement_quantity: Decimal
    treatment: TransitLossTreatment


def evaluate_transit_loss(
    rule: TransitLossRule,
    *,
    loaded_quantity: Decimal | int,
    discharged_quantity: Decimal | int,
) -> TransitLossEvaluation:
    """Allocate transit loss between buyer and seller and derive accepted settlement quantity."""
    if not isinstance(rule, TransitLossRule):
        raise TypeError("rule must be a TransitLossRule")
    loaded = _decimal(loaded_quantity, "loaded_quantity")
    discharged = _decimal(discharged_quantity, "discharged_quantity")
    loss = max(Decimal(0), loaded - discharged)

    limits = [loaded * rule.allowance_fraction]
    if rule.allowance_quantity is not None:
        limits.append(rule.allowance_quantity)
    allowance = min(limits)
    excess = max(Decimal(0), loss - allowance)

    treatment = cast(TransitLossTreatment, rule.treatment)
    if loss == 0:
        buyer_loss = Decimal(0)
        seller_loss = Decimal(0)
        accepted = discharged
    elif treatment is TransitLossTreatment.BUYER_BEARS:
        buyer_loss = loss
        seller_loss = Decimal(0)
        accepted = loaded
    elif treatment is TransitLossTreatment.SELLER_BEARS:
        buyer_loss = Decimal(0)
        seller_loss = loss
        accepted = discharged
    elif treatment is TransitLossTreatment.SHARED:
        seller_loss = loss * rule.seller_share_fraction
        buyer_loss = loss - seller_loss
        accepted = loaded - seller_loss
    elif treatment is TransitLossTreatment.DEDUCTIBLE_FRANCHISE:
        seller_loss = excess
        buyer_loss = loss - seller_loss
        accepted = loaded - seller_loss
    else:
        # TransitLossTreatment.CONTRACTUAL_ALLOWANCE
        if loss <= allowance:
            buyer_loss = loss
            seller_loss = Decimal(0)
            accepted = loaded
        else:
            buyer_loss = Decimal(0)
            seller_loss = loss
            accepted = discharged

    return TransitLossEvaluation(
        loaded_quantity=loaded,
        discharged_quantity=discharged,
        total_loss=loss,
        allowance_limit=allowance,
        excess_loss=excess,
        buyer_borne_loss=buyer_loss,
        seller_borne_loss=seller_loss,
        accepted_settlement_quantity=accepted,
        treatment=treatment,
    )
