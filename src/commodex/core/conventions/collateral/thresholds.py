"""Contractual exposure threshold and independent-amount conventions."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .enums import CollateralPartyRole, MarginType

__all__ = [
    "ExposureThresholdConvention",
    "ThresholdTier",
]


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, (int, str)):
        result = Decimal(value)
    else:
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


@dataclass(frozen=True, slots=True)
class ThresholdTier:
    """Credit-rating-linked exposure threshold tier."""

    credit_rating: str
    threshold_amount: Decimal | None = None
    is_unlimited: bool = False

    def __post_init__(self) -> None:
        if type(self.is_unlimited) is not bool:
            raise TypeError("is_unlimited must be bool")
        amt = (
            _decimal(self.threshold_amount, "threshold_amount")
            if self.threshold_amount is not None
            else None
        )
        if self.is_unlimited and amt is not None:
            raise ValueError("threshold_amount must be None when is_unlimited is True")
        if not self.is_unlimited:
            if amt is None:
                raise ValueError("threshold_amount is required unless is_unlimited is True")
            if amt < 0:
                raise ValueError("threshold_amount must be non-negative")

        object.__setattr__(self, "credit_rating", _text(self.credit_rating, "credit_rating"))
        object.__setattr__(self, "threshold_amount", amt)


@dataclass(frozen=True, slots=True)
class ExposureThresholdConvention:
    """Contractual unsecured exposure threshold and independent amount terms."""

    currency: str
    threshold_amount: Decimal | None = Decimal("0")
    is_unlimited: bool = False
    applies_to_party: CollateralPartyRole = CollateralPartyRole.MUTUAL
    margin_type: MarginType = MarginType.VARIATION_MARGIN
    independent_amount: Decimal = Decimal("0")
    rating_tiers: tuple[ThresholdTier, ...] = ()
    notes: str = ""

    def __post_init__(self) -> None:
        if type(self.is_unlimited) is not bool:
            raise TypeError("is_unlimited must be bool")
        amt = (
            _decimal(self.threshold_amount, "threshold_amount")
            if self.threshold_amount is not None
            else None
        )
        if self.is_unlimited:
            if amt is not None:
                raise ValueError("threshold_amount must be None when is_unlimited is True")
        else:
            if amt is None:
                raise ValueError("threshold_amount is required when is_unlimited is False")
            if amt < 0:
                raise ValueError("threshold_amount must be non-negative")

        indep = _decimal(self.independent_amount, "independent_amount")
        if indep < 0:
            raise ValueError("independent_amount must be non-negative")
        tiers = tuple(self.rating_tiers)
        if any(not isinstance(t, ThresholdTier) for t in tiers):
            raise TypeError("rating_tiers must contain ThresholdTier instances")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "currency", _text(self.currency, "currency").upper())
        object.__setattr__(self, "threshold_amount", amt)
        object.__setattr__(self, "applies_to_party", CollateralPartyRole(self.applies_to_party))
        object.__setattr__(self, "margin_type", MarginType(self.margin_type))
        object.__setattr__(self, "independent_amount", indep)
        object.__setattr__(self, "rating_tiers", tiers)

    def threshold_for_rating(self, credit_rating: str | None = None) -> Decimal | None:
        """Return effective threshold amount, or ``None`` if unlimited."""
        if credit_rating is not None:
            for tier in self.rating_tiers:
                if tier.credit_rating == credit_rating:
                    return None if tier.is_unlimited else tier.threshold_amount
        return None if self.is_unlimited else self.threshold_amount

    def excess_exposure(
        self,
        exposure: Decimal | int | str,
        *,
        credit_rating: str | None = None,
    ) -> Decimal:
        """Return collateralisable exposure above threshold (``0`` if unlimited or within threshold)."""
        exp = _decimal(exposure, "exposure")
        thresh = self.threshold_for_rating(credit_rating)
        if thresh is None:
            return Decimal("0")
        return max(Decimal("0"), exp - thresh)
