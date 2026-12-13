"""Contractual fallback rules when primary pricing references are unavailable."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import TypeAlias, cast

from .enums import PricingFallbackAction

__all__ = [
    "FallbackPriceResolver",
    "PricingFallbackResult",
    "PricingFallbackRule",
    "apply_pricing_fallback",
]

FallbackPriceResolver: TypeAlias = Callable[[Mapping[str, object]], Decimal]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _decimal(
    value: object,
    name: str,
    *,
    allow_negative: bool = True,
    allow_zero: bool = True,
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and result < 0:
        raise ValueError(f"{name} cannot be negative")
    if not allow_zero and result == 0:
        raise ValueError(f"{name} must be non-zero")
    return result


@dataclass(frozen=True, slots=True)
class PricingFallbackRule:
    """Explicit contractual fallback when a primary pricing observation is missing or disrupted."""

    action: PricingFallbackAction | str = PricingFallbackAction.ERROR
    substitute_benchmark_id: str | None = None
    spread_adjustment: Decimal = Decimal(0)
    max_carry_forward_days: int | None = None
    custom_resolver: FallbackPriceResolver | None = None
    reason: str = ""

    def __post_init__(self) -> None:
        action = PricingFallbackAction(self.action)
        object.__setattr__(self, "action", action)
        sub = _opt_text(self.substitute_benchmark_id, "substitute_benchmark_id")
        object.__setattr__(self, "substitute_benchmark_id", sub)
        object.__setattr__(
            self, "spread_adjustment", _decimal(self.spread_adjustment, "spread_adjustment")
        )
        if self.max_carry_forward_days is not None:
            if (
                isinstance(self.max_carry_forward_days, bool)
                or not isinstance(self.max_carry_forward_days, int)
                or self.max_carry_forward_days < 0
            ):
                raise ValueError("max_carry_forward_days must be a non-negative integer")
        if action is PricingFallbackAction.SUBSTITUTE_BENCHMARK and sub is None:
            raise ValueError("SUBSTITUTE_BENCHMARK fallback requires substitute_benchmark_id")
        if action is PricingFallbackAction.CUSTOM_FALLBACK:
            if self.custom_resolver is None or not callable(self.custom_resolver):
                raise ValueError("CUSTOM_FALLBACK requires a callable custom_resolver")
        if not isinstance(self.reason, str):
            raise TypeError("reason must be a string")


@dataclass(frozen=True, slots=True)
class PricingFallbackResult:
    """Result of executing a contractual :class:`PricingFallbackRule`."""

    price: Decimal | None
    action_applied: PricingFallbackAction
    used_fallback: bool
    is_deferred: bool = False
    is_provisional: bool = False
    source_benchmark_id: str | None = None
    reason: str = ""


def apply_pricing_fallback(
    rule: PricingFallbackRule,
    *,
    prior_price: Decimal | int | None = None,
    days_since_prior: int | None = None,
    substitute_price: Decimal | int | None = None,
    provisional_price: Decimal | int | None = None,
    context_data: Mapping[str, object] | None = None,
) -> PricingFallbackResult:
    """Apply an explicit :class:`PricingFallbackRule` when primary price data is unavailable."""
    if not isinstance(rule, PricingFallbackRule):
        raise TypeError("rule must be a PricingFallbackRule")
    action = cast(PricingFallbackAction, rule.action)

    if action is PricingFallbackAction.ERROR:
        raise ValueError(rule.reason or "Primary pricing input unavailable and fallback action is ERROR")

    if action is PricingFallbackAction.DEFER:
        return PricingFallbackResult(
            price=None,
            action_applied=action,
            used_fallback=True,
            is_deferred=True,
            is_provisional=True,
            reason=rule.reason,
        )

    if action is PricingFallbackAction.CARRY_FORWARD:
        if prior_price is None:
            raise ValueError("CARRY_FORWARD fallback requires prior_price")
        if rule.max_carry_forward_days is not None and days_since_prior is not None:
            if days_since_prior > rule.max_carry_forward_days:
                raise ValueError(
                    f"Prior price age {days_since_prior}d exceeds max_carry_forward_days="
                    f"{rule.max_carry_forward_days}"
                )
        return PricingFallbackResult(
            price=_decimal(prior_price, "prior_price"),
            action_applied=action,
            used_fallback=True,
            reason=rule.reason,
        )

    if action is PricingFallbackAction.SUBSTITUTE_BENCHMARK:
        if substitute_price is None:
            raise ValueError("SUBSTITUTE_BENCHMARK fallback requires substitute_price")
        adj = _decimal(substitute_price, "substitute_price") + rule.spread_adjustment
        return PricingFallbackResult(
            price=adj,
            action_applied=action,
            used_fallback=True,
            source_benchmark_id=rule.substitute_benchmark_id,
            reason=rule.reason,
        )

    if action is PricingFallbackAction.PROVISIONAL:
        if provisional_price is None:
            raise ValueError("PROVISIONAL fallback requires provisional_price")
        return PricingFallbackResult(
            price=_decimal(provisional_price, "provisional_price"),
            action_applied=action,
            used_fallback=True,
            is_provisional=True,
            reason=rule.reason,
        )

    # PricingFallbackAction.CUSTOM_FALLBACK
    assert rule.custom_resolver is not None
    resolved = _decimal(rule.custom_resolver(context_data or {}), "custom fallback price")
    return PricingFallbackResult(
        price=resolved,
        action_applied=action,
        used_fallback=True,
        reason=rule.reason,
    )
