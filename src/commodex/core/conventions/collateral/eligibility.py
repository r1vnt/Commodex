"""Collateral eligibility, concentration limits, segregation, and rehypothecation rules."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .enums import (
    CollateralAssetClass,
    CollateralTransferStructure,
    ConcentrationLimitBasis,
    MarginType,
    RehypothecationPermission,
    SegregationModel,
)

__all__ = [
    "CollateralEligibilityConvention",
    "ConcentrationLimitRule",
    "EligibleCollateralAsset",
    "RehypothecationConvention",
    "SegregationConvention",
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


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _upper_tuple(values: object, name: str) -> tuple[str, ...]:
    return tuple(_text(v, f"{name}[]").upper() for v in values)  # type: ignore[union-attr]


def _text_tuple(values: object, name: str) -> tuple[str, ...]:
    return tuple(_text(v, f"{name}[]") for v in values)  # type: ignore[union-attr]


@dataclass(frozen=True, slots=True)
class EligibleCollateralAsset:
    """Contractual specification of a permitted collateral asset class and constraints."""

    asset_class: CollateralAssetClass
    currencies: tuple[str, ...] = ()
    issuers: tuple[str, ...] = ()
    minimum_credit_rating: str | None = None
    min_remaining_maturity_days: int | None = None
    max_remaining_maturity_days: int | None = None
    eligible_for_margin_types: tuple[MarginType, ...] = (
        MarginType.VARIATION_MARGIN,
        MarginType.INITIAL_MARGIN,
    )
    custodian_or_depository_reference: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        asset_class = CollateralAssetClass(self.asset_class)
        margin_types = tuple(MarginType(m) for m in self.eligible_for_margin_types)
        if not margin_types:
            raise ValueError("eligible_for_margin_types must be non-empty")

        for field_name in ("min_remaining_maturity_days", "max_remaining_maturity_days"):
            val = getattr(self, field_name)
            if val is not None:
                if isinstance(val, bool) or not isinstance(val, int):
                    raise TypeError(f"{field_name} must be an int")
                if val < 0:
                    raise ValueError(f"{field_name} must be non-negative")
        if (
            self.min_remaining_maturity_days is not None
            and self.max_remaining_maturity_days is not None
            and self.min_remaining_maturity_days > self.max_remaining_maturity_days
        ):
            raise ValueError("min_remaining_maturity_days must be <= max_remaining_maturity_days")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "asset_class", asset_class)
        object.__setattr__(self, "currencies", _upper_tuple(self.currencies, "currencies"))
        object.__setattr__(self, "issuers", _text_tuple(self.issuers, "issuers"))
        object.__setattr__(
            self,
            "minimum_credit_rating",
            _opt_text(self.minimum_credit_rating, "minimum_credit_rating"),
        )
        object.__setattr__(self, "eligible_for_margin_types", margin_types)
        object.__setattr__(
            self,
            "custodian_or_depository_reference",
            _opt_text(
                self.custodian_or_depository_reference, "custodian_or_depository_reference"
            ),
        )


@dataclass(frozen=True, slots=True)
class ConcentrationLimitRule:
    """Contractual eligibility cap limiting concentration in a collateral dimension."""

    basis: ConcentrationLimitBasis
    scope_identifier: str | None = None
    max_portfolio_share: Decimal | None = None
    max_absolute_amount: Decimal | None = None
    currency: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        basis = ConcentrationLimitBasis(self.basis)
        share = (
            _decimal(self.max_portfolio_share, "max_portfolio_share")
            if self.max_portfolio_share is not None
            else None
        )
        amount = (
            _decimal(self.max_absolute_amount, "max_absolute_amount")
            if self.max_absolute_amount is not None
            else None
        )
        if share is None and amount is None:
            raise ValueError(
                "ConcentrationLimitRule requires max_portfolio_share or max_absolute_amount"
            )
        if share is not None and (share <= 0 or share > Decimal("1")):
            raise ValueError("max_portfolio_share must be in (0, 1]")
        if amount is not None:
            if amount <= 0:
                raise ValueError("max_absolute_amount must be positive")
            if self.currency is None:
                raise ValueError("currency is required when max_absolute_amount is set")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "basis", basis)
        object.__setattr__(
            self, "scope_identifier", _opt_text(self.scope_identifier, "scope_identifier")
        )
        object.__setattr__(self, "max_portfolio_share", share)
        object.__setattr__(self, "max_absolute_amount", amount)
        ccy = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", ccy.upper() if ccy is not None else None)

    def is_share_within_limit(self, share: Decimal | int | str) -> bool:
        """Check whether a portfolio share is within ``max_portfolio_share``."""
        s = _decimal(share, "share")
        if s < 0:
            raise ValueError("share must be non-negative")
        if self.max_portfolio_share is None:
            return True
        return s <= self.max_portfolio_share

    def is_amount_within_limit(self, amount: Decimal | int | str) -> bool:
        """Check whether a collateral value is within ``max_absolute_amount``."""
        amt = _decimal(amount, "amount")
        if amt < 0:
            raise ValueError("amount must be non-negative")
        if self.max_absolute_amount is None:
            return True
        return amt <= self.max_absolute_amount


@dataclass(frozen=True, slots=True)
class SegregationConvention:
    """Contractual collateral segregation and legal transfer treatment."""

    model: SegregationModel
    transfer_structure: CollateralTransferStructure = CollateralTransferStructure.TITLE_TRANSFER
    applies_to_margin_types: tuple[MarginType, ...] = (MarginType.INITIAL_MARGIN,)
    custodian_reference: str | None = None
    account_structure_reference: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        model = SegregationModel(self.model)
        transfer = CollateralTransferStructure(self.transfer_structure)
        margin_types = tuple(MarginType(m) for m in self.applies_to_margin_types)
        if not margin_types:
            raise ValueError("applies_to_margin_types must be non-empty")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "model", model)
        object.__setattr__(self, "transfer_structure", transfer)
        object.__setattr__(self, "applies_to_margin_types", margin_types)
        object.__setattr__(
            self, "custodian_reference", _opt_text(self.custodian_reference, "custodian_reference")
        )
        object.__setattr__(
            self,
            "account_structure_reference",
            _opt_text(self.account_structure_reference, "account_structure_reference"),
        )


@dataclass(frozen=True, slots=True)
class RehypothecationConvention:
    """Explicitly supplied contractual permission for collateral re-use / rehypothecation."""

    permission: RehypothecationPermission = RehypothecationPermission.PROHIBITED
    applies_to_margin_types: tuple[MarginType, ...] = (MarginType.VARIATION_MARGIN,)
    max_rehypothecation_fraction: Decimal | None = None
    requires_written_consent: bool = False
    agreement_reference: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        perm = RehypothecationPermission(self.permission)
        margin_types = tuple(MarginType(m) for m in self.applies_to_margin_types)
        if not margin_types:
            raise ValueError("applies_to_margin_types must be non-empty")
        cap = (
            _decimal(self.max_rehypothecation_fraction, "max_rehypothecation_fraction")
            if self.max_rehypothecation_fraction is not None
            else None
        )
        if cap is not None and (cap <= 0 or cap > Decimal("1")):
            raise ValueError("max_rehypothecation_fraction must be in (0, 1]")
        if perm is RehypothecationPermission.PERMITTED_WITH_CAP and cap is None:
            raise ValueError(
                "max_rehypothecation_fraction is required when permission is PERMITTED_WITH_CAP"
            )
        if perm is RehypothecationPermission.PROHIBITED and cap is not None:
            raise ValueError("max_rehypothecation_fraction cannot be set when PROHIBITED")
        if type(self.requires_written_consent) is not bool:
            raise TypeError("requires_written_consent must be bool")
        if perm is RehypothecationPermission.PERMITTED_WITH_CONSENT:
            object.__setattr__(self, "requires_written_consent", True)
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "permission", perm)
        object.__setattr__(self, "applies_to_margin_types", margin_types)
        object.__setattr__(self, "max_rehypothecation_fraction", cap)
        object.__setattr__(
            self, "agreement_reference", _opt_text(self.agreement_reference, "agreement_reference")
        )

    @property
    def is_permitted(self) -> bool:
        """Return True if any form of contractual rehypothecation is authorised."""
        return self.permission is not RehypothecationPermission.PROHIBITED


@dataclass(frozen=True, slots=True)
class CollateralEligibilityConvention:
    """Complete collateral eligibility, concentration, segregation, and rehypothecation terms."""

    eligible_assets: tuple[EligibleCollateralAsset, ...]
    concentration_limits: tuple[ConcentrationLimitRule, ...] = ()
    segregation: SegregationConvention | None = None
    rehypothecation: RehypothecationConvention | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        assets = tuple(self.eligible_assets)
        if not assets:
            raise ValueError("eligible_assets must contain at least one EligibleCollateralAsset")
        if any(not isinstance(a, EligibleCollateralAsset) for a in assets):
            raise TypeError("eligible_assets must contain EligibleCollateralAsset instances")
        limits = tuple(self.concentration_limits)
        if any(not isinstance(lim, ConcentrationLimitRule) for lim in limits):
            raise TypeError("concentration_limits must contain ConcentrationLimitRule instances")
        if self.segregation is not None and not isinstance(self.segregation, SegregationConvention):
            raise TypeError("segregation must be a SegregationConvention")
        if self.rehypothecation is not None and not isinstance(
            self.rehypothecation, RehypothecationConvention
        ):
            raise TypeError("rehypothecation must be a RehypothecationConvention")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "eligible_assets", assets)
        object.__setattr__(self, "concentration_limits", limits)

    def is_asset_class_eligible(
        self,
        asset_class: CollateralAssetClass | str,
        *,
        margin_type: MarginType | str | None = None,
        currency: str | None = None,
    ) -> bool:
        """Check whether an asset class (and optional margin type/currency) is eligible."""
        target_class = CollateralAssetClass(asset_class)
        target_margin = MarginType(margin_type) if margin_type is not None else None
        target_ccy = _text(currency, "currency").upper() if currency is not None else None

        for asset in self.eligible_assets:
            if asset.asset_class is not target_class:
                continue
            if target_margin is not None and target_margin not in asset.eligible_for_margin_types:
                continue
            if target_ccy is not None and asset.currencies and target_ccy not in asset.currencies:
                continue
            return True
        return False
