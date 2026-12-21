"""Initial margin posting and release consuming externally supplied IM requirements."""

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
    "InitialMarginSpec",
    "InitialMarginOutcome",
    "evaluate_initial_margin",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class InitialMarginSpec:
    """Initial margin requirement delta specification (consumes externally computed requirement)."""

    transfer_id: str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    poster: PartyReference
    receiver: PartyReference
    payment_or_delivery_date: date | None
    required_initial_margin: Decimal
    posted_initial_margin: Decimal = Decimal("0")
    minimum_transfer_amount: Decimal = Decimal("0")
    asset_kind: CollateralAssetKind = CollateralAssetKind.CASH
    asset_identifier: str | None = None
    quantity_or_par_value: Decimal | None = None
    segregation: CollateralSegregationKind = CollateralSegregationKind.SEGREGATED_INDIVIDUAL
    clearing_arrangement: ClearingArrangementKind = ClearingArrangementKind.CENTRALLY_CLEARED
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        req = _exact_decimal(self.required_initial_margin, "required_initial_margin")
        post = _exact_decimal(self.posted_initial_margin, "posted_initial_margin")
        mta = _exact_decimal(self.minimum_transfer_amount, "minimum_transfer_amount")
        if req < Decimal("0") or post < Decimal("0") or mta < Decimal("0"):
            raise ValueError("required_initial_margin, posted_initial_margin, and minimum_transfer_amount must be >= 0")
        object.__setattr__(self, "required_initial_margin", req)
        object.__setattr__(self, "posted_initial_margin", post)
        object.__setattr__(self, "minimum_transfer_amount", mta)
        object.__setattr__(self, "currency", CurrencyCode(str(self.currency)))


@dataclass(frozen=True, slots=True, kw_only=True)
class InitialMarginOutcome:
    """Initial margin delta separating cash posting/return from non-cash collateral obligations."""

    required_initial_margin: Decimal
    posted_initial_margin: Decimal
    net_delta: Decimal
    below_mta: bool
    cashflow: CashFlow | None = None
    non_cash_obligation: NonCashCollateralObligation | None = None


def evaluate_initial_margin(
    spec: InitialMarginSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> InitialMarginOutcome:
    """Compute initial margin posting (if deficit) or release/return (if excess) honouring MTA."""
    if not isinstance(spec, InitialMarginSpec):
        raise TypeError("Expected InitialMarginSpec")
    delta = spec.required_initial_margin - spec.posted_initial_margin
    if delta == Decimal("0") or abs(delta) < spec.minimum_transfer_amount:
        return InitialMarginOutcome(
            required_initial_margin=spec.required_initial_margin,
            posted_initial_margin=spec.posted_initial_margin,
            net_delta=delta,
            below_mta=delta != Decimal("0"),
            cashflow=None,
            non_cash_obligation=None,
        )

    if delta > Decimal("0"):
        action = CollateralActionKind.POST
        deliverer, receiver = spec.poster, spec.receiver
    else:
        action = CollateralActionKind.RETURN
        deliverer, receiver = spec.receiver, spec.poster

    out = build_collateral_transfer(
        CollateralTransferSpec(
            transfer_id=spec.transfer_id,
            instrument_id=spec.instrument_id,
            margin_type=MarginTypeKind.INITIAL_MARGIN,
            action=action,
            asset_kind=spec.asset_kind,
            currency=spec.currency,
            deliverer=deliverer,
            receiver=receiver,
            amount_or_supplied_value=abs(delta),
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
        perspective_party=perspective_party if perspective_party is not None else spec.poster,
    )
    return InitialMarginOutcome(
        required_initial_margin=spec.required_initial_margin,
        posted_initial_margin=spec.posted_initial_margin,
        net_delta=delta,
        below_mta=False,
        cashflow=out.cashflow,
        non_cash_obligation=out.non_cash_obligation,
    )
