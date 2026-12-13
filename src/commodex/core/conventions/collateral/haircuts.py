"""Contractual collateral valuation haircut conventions."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .enums import CollateralAssetClass, HaircutMethod

__all__ = [
    "CollateralHaircutRule",
    "HaircutScheduleConvention",
    "HaircutTier",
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


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _rate(value: object, name: str) -> Decimal:
    r = _decimal(value, name)
    if r < 0 or r > Decimal("1"):
        raise ValueError(f"{name} must be in [0, 1]")
    return r


@dataclass(frozen=True, slots=True)
class HaircutTier:
    """Maturity-bucket or credit-rating tier within a collateral haircut rule."""

    haircut_rate: Decimal
    min_maturity_days: int | None = None
    max_maturity_days: int | None = None
    credit_rating: str | None = None

    def __post_init__(self) -> None:
        rate = _rate(self.haircut_rate, "haircut_rate")
        for field_name in ("min_maturity_days", "max_maturity_days"):
            val = getattr(self, field_name)
            if val is not None:
                if isinstance(val, bool) or not isinstance(val, int):
                    raise TypeError(f"{field_name} must be an int")
                if val < 0:
                    raise ValueError(f"{field_name} must be non-negative")
        if (
            self.min_maturity_days is not None
            and self.max_maturity_days is not None
            and self.min_maturity_days > self.max_maturity_days
        ):
            raise ValueError("min_maturity_days must be <= max_maturity_days")

        object.__setattr__(self, "haircut_rate", rate)
        object.__setattr__(self, "credit_rating", _opt_text(self.credit_rating, "credit_rating"))

    def matches(
        self,
        *,
        remaining_maturity_days: int | None = None,
        credit_rating: str | None = None,
    ) -> bool:
        if self.credit_rating is not None and credit_rating != self.credit_rating:
            return False
        if self.min_maturity_days is not None or self.max_maturity_days is not None:
            if remaining_maturity_days is None:
                return False
            if self.min_maturity_days is not None and remaining_maturity_days < self.min_maturity_days:
                return False
            if self.max_maturity_days is not None and remaining_maturity_days > self.max_maturity_days:
                return False
        return True


@dataclass(frozen=True, slots=True)
class CollateralHaircutRule:
    """Contractual valuation deduction rule for a collateral asset class."""

    asset_class: CollateralAssetClass
    method: HaircutMethod = HaircutMethod.FIXED_PERCENTAGE
    base_haircut_rate: Decimal = Decimal("0")
    fx_mismatch_haircut_rate: Decimal = Decimal("0")
    tiers: tuple[HaircutTier, ...] = ()
    schedule_reference: str | None = None
    currency: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        asset_class = CollateralAssetClass(self.asset_class)
        method = HaircutMethod(self.method)
        base = _rate(self.base_haircut_rate, "base_haircut_rate")
        fx = _rate(self.fx_mismatch_haircut_rate, "fx_mismatch_haircut_rate")
        tiers = tuple(self.tiers)
        if any(not isinstance(t, HaircutTier) for t in tiers):
            raise TypeError("tiers must contain HaircutTier instances")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "asset_class", asset_class)
        object.__setattr__(self, "method", method)
        object.__setattr__(self, "base_haircut_rate", base)
        object.__setattr__(self, "fx_mismatch_haircut_rate", fx)
        object.__setattr__(self, "tiers", tiers)
        object.__setattr__(
            self, "schedule_reference", _opt_text(self.schedule_reference, "schedule_reference")
        )
        ccy = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", ccy.upper() if ccy is not None else None)

    def effective_haircut(
        self,
        *,
        remaining_maturity_days: int | None = None,
        credit_rating: str | None = None,
        currency_mismatch: bool = False,
        combine_fx_multiplicatively: bool = False,
    ) -> Decimal:
        """Resolve effective haircut rate in ``[0, 1]`` for the supplied asset attributes."""
        asset_h = self.base_haircut_rate
        if self.tiers:
            for tier in self.tiers:
                if tier.matches(
                    remaining_maturity_days=remaining_maturity_days,
                    credit_rating=credit_rating,
                ):
                    asset_h = tier.haircut_rate
                    break
        if not currency_mismatch or self.fx_mismatch_haircut_rate == 0:
            return asset_h
        if combine_fx_multiplicatively:
            return Decimal("1") - (Decimal("1") - asset_h) * (
                Decimal("1") - self.fx_mismatch_haircut_rate
            )
        return min(Decimal("1"), asset_h + self.fx_mismatch_haircut_rate)

    def collateral_value(
        self,
        market_value: Decimal | int | str,
        *,
        remaining_maturity_days: int | None = None,
        credit_rating: str | None = None,
        currency_mismatch: bool = False,
        combine_fx_multiplicatively: bool = False,
    ) -> Decimal:
        """Compute post-haircut collateral value: ``market_value * (1 - haircut)``."""
        mv = _decimal(market_value, "market_value")
        if mv < 0:
            raise ValueError("market_value must be non-negative")
        h = self.effective_haircut(
            remaining_maturity_days=remaining_maturity_days,
            credit_rating=credit_rating,
            currency_mismatch=currency_mismatch,
            combine_fx_multiplicatively=combine_fx_multiplicatively,
        )
        return mv * (Decimal("1") - h)


@dataclass(frozen=True, slots=True)
class HaircutScheduleConvention:
    """Collection of contractual collateral haircut rules across asset classes."""

    rules: tuple[CollateralHaircutRule, ...]
    default_fx_mismatch_haircut: Decimal = Decimal("0")
    combine_fx_multiplicatively: bool = False
    notes: str = ""

    def __post_init__(self) -> None:
        rules = tuple(self.rules)
        if not rules:
            raise ValueError("rules must contain at least one CollateralHaircutRule")
        if any(not isinstance(r, CollateralHaircutRule) for r in rules):
            raise TypeError("rules must contain CollateralHaircutRule instances")
        fx = _rate(self.default_fx_mismatch_haircut, "default_fx_mismatch_haircut")
        if type(self.combine_fx_multiplicatively) is not bool:
            raise TypeError("combine_fx_multiplicatively must be bool")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "rules", rules)
        object.__setattr__(self, "default_fx_mismatch_haircut", fx)

    def rule_for(
        self,
        asset_class: CollateralAssetClass | str,
        *,
        currency: str | None = None,
    ) -> CollateralHaircutRule | None:
        """Look up the most specific haircut rule for ``asset_class`` and optional ``currency``."""
        target = CollateralAssetClass(asset_class)
        ccy = _opt_text(currency, "currency")
        ccy_upper = ccy.upper() if ccy is not None else None
        fallback: CollateralHaircutRule | None = None
        for rule in self.rules:
            if rule.asset_class is not target:
                continue
            if ccy_upper is not None and rule.currency == ccy_upper:
                return rule
            if rule.currency is None and fallback is None:
                fallback = rule
        return fallback
