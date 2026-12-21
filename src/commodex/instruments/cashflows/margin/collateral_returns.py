"""Full and partial returns of excess or released cash and non-cash collateral."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..identifiers import CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from .classification import (
    ClearingArrangementKind,
    CollateralAssetKind,
    CollateralSegregationKind,
    MarginTypeKind,
)
from .collateral import (
    CollateralActionKind,
    CollateralTransferSpec,
    NonCashCollateralObligation,
    build_collateral_transfer,
)

__all__ = (
    "CollateralReturnSpec",
    "CollateralReturnOutcome",
    "build_collateral_return",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class CollateralReturnSpec:
    """Full or partial return of excess or released collateral balance."""

    return_id: str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    collateral_holder: PartyReference
    collateral_poster: PartyReference
    payment_or_delivery_date: date | None
    posted_balance: Decimal
    requested_return_amount: Decimal
    allow_partial_cap_to_balance: bool = False
    asset_kind: CollateralAssetKind = CollateralAssetKind.CASH
    asset_identifier: str | None = None
    quantity_or_par_value: Decimal | None = None
    segregation: CollateralSegregationKind = CollateralSegregationKind.SEGREGATED_INDIVIDUAL
    clearing_arrangement: ClearingArrangementKind = ClearingArrangementKind.BILATERAL
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        pb = _exact_decimal(self.posted_balance, "posted_balance")
        req = _exact_decimal(self.requested_return_amount, "requested_return_amount")
        if pb < Decimal("0") or req < Decimal("0"):
            raise ValueError("posted_balance and requested_return_amount must be >= 0")
        object.__setattr__(self, "posted_balance", pb)
        object.__setattr__(self, "requested_return_amount", req)
        object.__setattr__(self, "currency", CurrencyCode(str(self.currency)))


@dataclass(frozen=True, slots=True, kw_only=True)
class CollateralReturnOutcome:
    """Auditable collateral return result tracking remaining posted balance and partial-return status."""

    requested_return_amount: Decimal
    approved_return_amount: Decimal
    remaining_posted_balance: Decimal
    is_partial_return: bool
    cashflow: CashFlow | None = None
    non_cash_obligation: NonCashCollateralObligation | None = None


def build_collateral_return(
    spec: CollateralReturnSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> CollateralReturnOutcome:
    """Release full or partial excess collateral (cash -> ``COLLATERAL_RETURN``; non-cash -> typed obligation)."""
    if not isinstance(spec, CollateralReturnSpec):
        raise TypeError("Expected CollateralReturnSpec")
    if spec.requested_return_amount > spec.posted_balance:
        if not spec.allow_partial_cap_to_balance:
            raise ValueError(
                f"requested_return_amount ({spec.requested_return_amount}) exceeds posted_balance ({spec.posted_balance})"
            )
        approved = spec.posted_balance
    else:
        approved = spec.requested_return_amount

    remaining = spec.posted_balance - approved
    is_partial = remaining > Decimal("0") and approved > Decimal("0")
    if approved == Decimal("0"):
        return CollateralReturnOutcome(
            requested_return_amount=spec.requested_return_amount,
            approved_return_amount=Decimal("0"),
            remaining_posted_balance=remaining,
            is_partial_return=False,
        )

    out = build_collateral_transfer(
        CollateralTransferSpec(
            transfer_id=spec.return_id,
            instrument_id=spec.instrument_id,
            margin_type=MarginTypeKind.COLLATERAL_RETURN,
            action=CollateralActionKind.RETURN,
            asset_kind=spec.asset_kind,
            currency=spec.currency,
            deliverer=spec.collateral_holder,
            receiver=spec.collateral_poster,
            amount_or_supplied_value=approved,
            payment_or_delivery_date=spec.payment_or_delivery_date,
            asset_identifier=spec.asset_identifier,
            quantity_or_par_value=spec.quantity_or_par_value,
            segregation=spec.segregation,
            clearing_arrangement=spec.clearing_arrangement,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=spec.metadata,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.collateral_poster,
    )
    return CollateralReturnOutcome(
        requested_return_amount=spec.requested_return_amount,
        approved_return_amount=approved,
        remaining_posted_balance=remaining,
        is_partial_return=is_partial,
        cashflow=out.cashflow,
        non_cash_obligation=out.non_cash_obligation,
    )
