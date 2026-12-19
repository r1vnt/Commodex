"""Shared immutable base and helpers for structured commodity payoffs (Section 28)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, ClassVar

from ..base import NonLinearPayoff, PayoffCapability
from ..linear.base import (
    RoundingConfig,
    _normalize_ccy,
    resolve_linear_input,
    validate_contract_multiplier,
)
from ..primitives.types import _exact_decimal
from ..vanilla.base import OptionPositionSide

__all__ = (
    "resolve_structured_value",
    "extract_state_as_of",
    "BaseStructuredPayoff",
)

_ZERO = Decimal("0")
_EPOCH_UTC = datetime(1970, 1, 1, tzinfo=timezone.utc)


def extract_state_as_of(context: Any) -> datetime:
    """Extract explicit UTC effective_at timestamp from PayoffContext (never calling system clock)."""
    if context is not None:
        eff = getattr(context, "effective_at", None)
        if isinstance(eff, datetime):
            return eff
    return _EPOCH_UTC


def resolve_structured_value(
    context: Any,
    key: str | None,
    *,
    static_value: Decimal | None = None,
) -> tuple[Decimal | None, bool]:
    """Resolve an observation or contractual parameter without shadowing explicit keys with defaults."""
    return resolve_linear_input(
        context,
        key,
        static_value=None if key is not None else static_value,
        is_parameter=True,
    )


@dataclass(frozen=True, kw_only=True)
class BaseStructuredPayoff(NonLinearPayoff):
    """Common immutable base for all structured commodity payoffs (Section 28)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.SCALAR, PayoffCapability.STATE_DEPENDENT, PayoffCapability.CONDITIONAL}
    )

    currency: str
    notional: Decimal = Decimal("1")
    contract_multiplier: Decimal = Decimal("1")
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        n = _exact_decimal(self.notional, "notional")
        if n < _ZERO:
            raise ValueError(f"notional must be >= 0 (got {n})")
        object.__setattr__(self, "notional", n)
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)
