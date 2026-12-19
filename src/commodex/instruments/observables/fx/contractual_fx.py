"""Fixed contractual FX rates strictly separated from live FX observations (Section 13.1)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import Any

from .currency_pair import CurrencyPair
from .types import ContractualFXRate, FXObservation, FXOriginKind

__all__ = (
    "ContractualFXRate",
    "create_contractual_fx_rate",
    "ensure_live_fx_observation",
)


def create_contractual_fx_rate(
    contract_reference: str,
    *,
    pair: CurrencyPair | str,
    fixed_rate: Decimal | int | str,
    agreed_date: date,
    value_date: date | None = None,
    settlement_purpose: str = "contractual_settlement",
    notes: str = "",
    metadata: Mapping[str, Any] | None = None,
) -> ContractualFXRate:
    """Create a fixed contractual FX rate term (explicitly NOT a live market FX observation)."""
    return ContractualFXRate(
        contract_reference=contract_reference,
        pair=pair,
        fixed_rate=fixed_rate,  # type: ignore[arg-type]
        agreed_date=agreed_date,
        value_date=value_date,
        settlement_purpose=settlement_purpose,
        notes=notes,
        metadata=metadata if metadata is not None else {},
    )


def ensure_live_fx_observation(rate_obj: FXObservation | ContractualFXRate) -> FXObservation:
    """Guard rejecting :class:`ContractualFXRate` or fixed contractual terms wherever live market FX is required."""
    if isinstance(rate_obj, ContractualFXRate):
        raise TypeError(
            f"ContractualFXRate for contract {rate_obj.contract_reference!r} ({rate_obj.pair}) "
            "is a fixed contractual term and cannot be used as a live market FX observation"
        )
    if not isinstance(rate_obj, FXObservation):
        raise TypeError("Expected an FXObservation")
    if rate_obj.origin_kind is FXOriginKind.CONTRACTUAL_FIXED:
        raise ValueError(
            f"FXObservation for {rate_obj.pair} carries origin_kind=CONTRACTUAL_FIXED "
            "and cannot be used as a live market FX observation"
        )
    return rate_obj
