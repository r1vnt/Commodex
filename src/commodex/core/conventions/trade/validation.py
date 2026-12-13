"""Cross-rule validation for trade conventions."""

from __future__ import annotations

from .enums import ExecutionMethod, FeeBasis, TradeDateRollPolicy
from .types import TradeConvention

__all__ = [
    "TradeValidationError",
    "ensure_valid_trade_convention",
    "validate_trade_convention",
]


class TradeValidationError(ValueError):
    """Raised when a :class:`TradeConvention` has inconsistent rules."""

    def __init__(self, issues: tuple[str, ...]) -> None:
        self.issues = issues
        super().__init__("; ".join(issues))


def validate_trade_convention(convention: TradeConvention) -> tuple[str, ...]:
    """Validate cross-module consistency of a :class:`TradeConvention`."""
    if not isinstance(convention, TradeConvention):
        raise TypeError("convention must be a TradeConvention")

    issues: list[str] = []

    if convention.quantity_sign.direction_convention != convention.direction:
        issues.append(
            "quantity_sign.direction_convention must match convention.direction for consistent signs"
        )

    if convention.execution.method is ExecutionMethod.EXCHANGE and convention.execution.venue_id is None:
        issues.append("EXCHANGE execution method requires venue_id")

    if convention.execution.is_cleared and convention.execution.clearing_house_id is None:
        issues.append("is_cleared=True requires clearing_house_id")

    if (
        convention.trade_date.roll_policy
        is TradeDateRollPolicy.NEXT_TRADING_SESSION_AFTER_CUTOFF
        and convention.trade_date.session_cutoff_time is None
    ):
        issues.append(
            "NEXT_TRADING_SESSION_AFTER_CUTOFF roll policy requires session_cutoff_time"
        )

    if (
        convention.allocation is not None
        and convention.allocation.allow_give_up_allocation
        and not convention.execution.supports_give_up
    ):
        issues.append(
            "allocation.allow_give_up_allocation=True conflicts with execution.supports_give_up=False"
        )

    if convention.fees is not None:
        for rule in convention.fees.rules:
            if rule.basis is FeeBasis.PER_UNIT and rule.unit is None:
                issues.append(f"PER_UNIT fee rule {rule.fee_id!r} requires an explicit unit")

    return tuple(issues)


def ensure_valid_trade_convention(convention: TradeConvention) -> TradeConvention:
    """Validate ``convention`` and raise :class:`TradeValidationError` on issues."""
    issues = validate_trade_convention(convention)
    if issues:
        raise TradeValidationError(issues)
    return convention
