"""Collateral transfers, non-cash collateral obligations, substitutions, independent amounts, and additional margin.

Strictly enforces that ONLY cash collateral movements produce monetary ``CashFlow`` records; securities,
warehouse receipts, letters of credit, and bullion remain distinct typed ``NonCashCollateralObligation`` records.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ...specifications.identifiers import _text
from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ..enums import CashFlowType, EconomicPurpose
from ..financing.collateral_interest import CollateralInterestSpec, build_collateral_interest
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from .classification import (
    ClearingArrangementKind,
    CollateralAssetKind,
    CollateralSegregationKind,
    MarginTypeKind,
)

__all__ = (
    "CollateralActionKind",
    "NonCashCollateralObligation",
    "CollateralTransferSpec",
    "CollateralTransferOutcome",
    "CollateralSubstitutionSpec",
    "CollateralSubstitutionResult",
    "build_collateral_transfer",
    "build_independent_amount_transfer",
    "build_additional_margin_transfer",
    "build_collateral_substitution",
    "CollateralInterestSpec",
    "build_collateral_interest",
)


class CollateralActionKind(StrEnum):
    """Operational action on a collateral asset."""

    POST = "post"
    RETURN = "return"
    SUBSTITUTE_IN = "substitute_in"
    SUBSTITUTE_OUT = "substitute_out"


@dataclass(frozen=True, slots=True, kw_only=True)
class NonCashCollateralObligation:
    """Distinct typed non-cash collateral obligation (securities, warehouse receipts, LCs, bullion).

    Accepts externally supplied collateral valuation (post-haircut); never implements a haircut model
    and never masquerades as a monetary cashflow.
    """

    obligation_id: ObligationId
    instrument_id: InstrumentId
    margin_type: MarginTypeKind
    action: CollateralActionKind
    asset_kind: CollateralAssetKind
    asset_identifier: str
    quantity_or_par_value: Decimal
    supplied_collateral_value: Decimal
    valuation_currency: CurrencyCode
    deliverer: PartyReference
    receiver: PartyReference
    due_date: date | None = None
    segregation: CollateralSegregationKind = CollateralSegregationKind.SEGREGATED_INDIVIDUAL
    clearing_arrangement: ClearingArrangementKind = ClearingArrangementKind.BILATERAL
    is_non_cash: bool = field(default=True, init=False)
    notes: str | None = None

    def __post_init__(self) -> None:
        oid = (
            self.obligation_id
            if isinstance(self.obligation_id, ObligationId)
            else ObligationId(str(self.obligation_id))
        )
        iid = (
            self.instrument_id
            if isinstance(self.instrument_id, InstrumentId)
            else InstrumentId(str(self.instrument_id))
        )
        mt = self.margin_type if isinstance(self.margin_type, MarginTypeKind) else MarginTypeKind(str(self.margin_type))
        act = self.action if isinstance(self.action, CollateralActionKind) else CollateralActionKind(str(self.action))
        ak = self.asset_kind if isinstance(self.asset_kind, CollateralAssetKind) else CollateralAssetKind(str(self.asset_kind))
        if ak.is_cash:
            raise ValueError("NonCashCollateralObligation cannot have asset_kind=CollateralAssetKind.CASH")
        seg = (
            self.segregation
            if isinstance(self.segregation, CollateralSegregationKind)
            else CollateralSegregationKind(str(self.segregation))
        )
        clr = (
            self.clearing_arrangement
            if isinstance(self.clearing_arrangement, ClearingArrangementKind)
            else ClearingArrangementKind(str(self.clearing_arrangement))
        )
        q = _exact_decimal(self.quantity_or_par_value, "quantity_or_par_value")
        val = _exact_decimal(self.supplied_collateral_value, "supplied_collateral_value")
        if q <= Decimal("0") or val < Decimal("0"):
            raise ValueError("quantity_or_par_value must be > 0 and supplied_collateral_value >= 0")

        object.__setattr__(self, "obligation_id", oid)
        object.__setattr__(self, "instrument_id", iid)
        object.__setattr__(self, "margin_type", mt)
        object.__setattr__(self, "action", act)
        object.__setattr__(self, "asset_kind", ak)
        object.__setattr__(self, "asset_identifier", _text(self.asset_identifier, "asset_identifier"))
        object.__setattr__(self, "quantity_or_par_value", q)
        object.__setattr__(self, "supplied_collateral_value", val)
        object.__setattr__(self, "valuation_currency", CurrencyCode(str(self.valuation_currency)))
        object.__setattr__(self, "segregation", seg)
        object.__setattr__(self, "clearing_arrangement", clr)
        if self.due_date is not None and type(self.due_date) is not date:
            raise TypeError("due_date must be a datetime.date or None")
        if self.notes is not None:
            object.__setattr__(self, "notes", _text(self.notes, "notes"))


@dataclass(frozen=True, slots=True, kw_only=True)
class CollateralTransferSpec:
    """Single cash or non-cash collateral movement specification."""

    transfer_id: str
    instrument_id: InstrumentId | str
    margin_type: MarginTypeKind
    action: CollateralActionKind
    asset_kind: CollateralAssetKind
    currency: CurrencyCode | str
    deliverer: PartyReference
    receiver: PartyReference
    amount_or_supplied_value: Decimal
    payment_or_delivery_date: date | None
    asset_identifier: str | None = None
    quantity_or_par_value: Decimal | None = None
    segregation: CollateralSegregationKind = CollateralSegregationKind.SEGREGATED_INDIVIDUAL
    clearing_arrangement: ClearingArrangementKind = ClearingArrangementKind.BILATERAL
    cashflow_type: CashFlowType | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        object.__setattr__(self, "transfer_id", _text(self.transfer_id, "transfer_id"))
        mt = self.margin_type if isinstance(self.margin_type, MarginTypeKind) else MarginTypeKind(str(self.margin_type))
        act = self.action if isinstance(self.action, CollateralActionKind) else CollateralActionKind(str(self.action))
        ak = self.asset_kind if isinstance(self.asset_kind, CollateralAssetKind) else CollateralAssetKind(str(self.asset_kind))
        seg = (
            self.segregation
            if isinstance(self.segregation, CollateralSegregationKind)
            else CollateralSegregationKind(str(self.segregation))
        )
        clr = (
            self.clearing_arrangement
            if isinstance(self.clearing_arrangement, ClearingArrangementKind)
            else ClearingArrangementKind(str(self.clearing_arrangement))
        )
        val = _exact_decimal(self.amount_or_supplied_value, "amount_or_supplied_value")
        if val < Decimal("0"):
            raise ValueError(f"amount_or_supplied_value must be >= 0 (got {val})")
        object.__setattr__(self, "margin_type", mt)
        object.__setattr__(self, "action", act)
        object.__setattr__(self, "asset_kind", ak)
        object.__setattr__(self, "currency", CurrencyCode(str(self.currency)))
        object.__setattr__(self, "amount_or_supplied_value", val)
        object.__setattr__(self, "segregation", seg)
        object.__setattr__(self, "clearing_arrangement", clr)


@dataclass(frozen=True, slots=True, kw_only=True)
class CollateralTransferOutcome:
    """Strictly separates cash collateral ``CashFlow`` from non-cash ``NonCashCollateralObligation``."""

    cashflow: CashFlow | None = None
    non_cash_obligation: NonCashCollateralObligation | None = None


def build_collateral_transfer(
    spec: CollateralTransferSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> CollateralTransferOutcome:
    """Emit a monetary ``CashFlow`` for cash collateral OR a ``NonCashCollateralObligation`` for non-cash collateral."""
    if not isinstance(spec, CollateralTransferSpec):
        raise TypeError(f"Expected CollateralTransferSpec, got {type(spec).__name__}")

    if not spec.asset_kind.is_cash:
        if spec.amount_or_supplied_value == Decimal("0"):
            return CollateralTransferOutcome(cashflow=None, non_cash_obligation=None)
        non_cash = NonCashCollateralObligation(
            obligation_id=ObligationId(str(spec.obligation_id or f"NCC-{spec.transfer_id}")),
            instrument_id=InstrumentId(str(spec.instrument_id)),
            margin_type=spec.margin_type,
            action=spec.action,
            asset_kind=spec.asset_kind,
            asset_identifier=spec.asset_identifier or f"{spec.asset_kind.value}:{spec.transfer_id}",
            quantity_or_par_value=spec.quantity_or_par_value or spec.amount_or_supplied_value,
            supplied_collateral_value=spec.amount_or_supplied_value,
            valuation_currency=spec.currency,
            deliverer=spec.deliverer,
            receiver=spec.receiver,
            due_date=spec.payment_or_delivery_date,
            segregation=spec.segregation,
            clearing_arrangement=spec.clearing_arrangement,
        )
        return CollateralTransferOutcome(cashflow=None, non_cash_obligation=non_cash)

    default_cft = {
        MarginTypeKind.INITIAL_MARGIN: CashFlowType.INITIAL_MARGIN,
        MarginTypeKind.MAINTENANCE_MARGIN: CashFlowType.MAINTENANCE_MARGIN,
        MarginTypeKind.VARIATION_MARGIN: CashFlowType.VARIATION_MARGIN,
        MarginTypeKind.ADDITIONAL_MARGIN: CashFlowType.COLLATERAL_TRANSFER,
        MarginTypeKind.INDEPENDENT_AMOUNT: CashFlowType.COLLATERAL_TRANSFER,
        MarginTypeKind.COLLATERAL_RETURN: CashFlowType.COLLATERAL_RETURN,
        MarginTypeKind.COLLATERAL_INTEREST: CashFlowType.COLLATERAL_INTEREST,
    }[spec.margin_type]
    if spec.action in (CollateralActionKind.RETURN, CollateralActionKind.SUBSTITUTE_OUT):
        default_cft = CashFlowType.COLLATERAL_RETURN

    meta = replace(
        spec.metadata,
        attributes={
            **dict(spec.metadata.attributes),
            "margin_type": spec.margin_type.value,
            "collateral_action": spec.action.value,
            "collateral_asset_kind": spec.asset_kind.value,
            "collateral_segregation": spec.segregation.value,
            "clearing_arrangement": spec.clearing_arrangement.value,
        },
    )
    cf = build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=CashFlowId(spec.transfer_id),
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.deliverer,
            receiver=spec.receiver,
            payment_date=spec.payment_or_delivery_date,
            fixed_amount=spec.amount_or_supplied_value,
            cashflow_type=spec.cashflow_type or default_cft,
            economic_purpose=EconomicPurpose.COLLATERAL_MOVEMENT,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.deliverer,
    )
    return CollateralTransferOutcome(cashflow=cf, non_cash_obligation=None)


def build_independent_amount_transfer(
    *,
    transfer_id: str,
    instrument_id: InstrumentId | str,
    asset_kind: CollateralAssetKind,
    currency: CurrencyCode | str,
    poster: PartyReference,
    receiver: PartyReference,
    amount_or_supplied_value: Decimal,
    due_date: date | None,
    asset_identifier: str | None = None,
    quantity_or_par_value: Decimal | None = None,
    segregation: CollateralSegregationKind = CollateralSegregationKind.SEGREGATED_INDIVIDUAL,
    clearing_arrangement: ClearingArrangementKind = ClearingArrangementKind.BILATERAL,
    perspective_party: PartyReference | str | None = None,
) -> CollateralTransferOutcome:
    """Post contractual Independent Amount (cash or non-cash)."""
    return build_collateral_transfer(
        CollateralTransferSpec(
            transfer_id=transfer_id,
            instrument_id=instrument_id,
            margin_type=MarginTypeKind.INDEPENDENT_AMOUNT,
            action=CollateralActionKind.POST,
            asset_kind=asset_kind,
            currency=currency,
            deliverer=poster,
            receiver=receiver,
            amount_or_supplied_value=amount_or_supplied_value,
            payment_or_delivery_date=due_date,
            asset_identifier=asset_identifier,
            quantity_or_par_value=quantity_or_par_value,
            segregation=segregation,
            clearing_arrangement=clearing_arrangement,
        ),
        perspective_party=perspective_party,
    )


def build_additional_margin_transfer(
    *,
    transfer_id: str,
    instrument_id: InstrumentId | str,
    asset_kind: CollateralAssetKind,
    currency: CurrencyCode | str,
    poster: PartyReference,
    receiver: PartyReference,
    amount_or_supplied_value: Decimal,
    due_date: date | None,
    asset_identifier: str | None = None,
    quantity_or_par_value: Decimal | None = None,
    segregation: CollateralSegregationKind = CollateralSegregationKind.SEGREGATED_INDIVIDUAL,
    clearing_arrangement: ClearingArrangementKind = ClearingArrangementKind.CENTRALLY_CLEARED,
    perspective_party: PartyReference | str | None = None,
) -> CollateralTransferOutcome:
    """Post supplemental Additional Margin requirement (cash or non-cash)."""
    return build_collateral_transfer(
        CollateralTransferSpec(
            transfer_id=transfer_id,
            instrument_id=instrument_id,
            margin_type=MarginTypeKind.ADDITIONAL_MARGIN,
            action=CollateralActionKind.POST,
            asset_kind=asset_kind,
            currency=currency,
            deliverer=poster,
            receiver=receiver,
            amount_or_supplied_value=amount_or_supplied_value,
            payment_or_delivery_date=due_date,
            asset_identifier=asset_identifier,
            quantity_or_par_value=quantity_or_par_value,
            segregation=segregation,
            clearing_arrangement=clearing_arrangement,
        ),
        perspective_party=perspective_party,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class CollateralSubstitutionSpec:
    """Substitution exchanging outgoing posted collateral for incoming replacement collateral."""

    substitution_id: str
    incoming_transfer: CollateralTransferSpec
    outgoing_release: CollateralTransferSpec


@dataclass(frozen=True, slots=True, kw_only=True)
class CollateralSubstitutionResult:
    """Combined cashflows (cash legs only) and non-cash obligations (non-cash legs only) of a substitution."""

    substitution_id: str
    cashflows: tuple[CashFlow, ...]
    non_cash_obligations: tuple[NonCashCollateralObligation, ...]


def build_collateral_substitution(
    spec: CollateralSubstitutionSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> CollateralSubstitutionResult:
    """Execute a collateral substitution (cash<->non-cash, non-cash<->non-cash, or multi-currency cash<->cash)."""
    if not isinstance(spec, CollateralSubstitutionSpec):
        raise TypeError("Expected CollateralSubstitutionSpec")
    in_spec = replace(spec.incoming_transfer, action=CollateralActionKind.SUBSTITUTE_IN)
    out_spec = replace(spec.outgoing_release, action=CollateralActionKind.SUBSTITUTE_OUT)
    in_out = build_collateral_transfer(in_spec, perspective_party=perspective_party)
    out_out = build_collateral_transfer(out_spec, perspective_party=perspective_party)

    cfs = tuple(x for x in (in_out.cashflow, out_out.cashflow) if x is not None)
    nccs = tuple(x for x in (in_out.non_cash_obligation, out_out.non_cash_obligation) if x is not None)
    return CollateralSubstitutionResult(
        substitution_id=spec.substitution_id,
        cashflows=cfs,
        non_cash_obligations=nccs,
    )
