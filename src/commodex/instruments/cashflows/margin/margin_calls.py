"""Margin call issuance, UTC deadlines, multi-currency/mixed cash+non-cash fulfilment records, and overdue checks."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..base import CashFlow
from ..identifiers import CurrencyCode, InstrumentId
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
    "MarginCallStatus",
    "MarginCallFulfilmentRecord",
    "MarginCallRecord",
    "issue_margin_call",
)


class MarginCallStatus(StrEnum):
    """Operational lifecycle state of an issued margin call."""

    ISSUED = "issued"
    ACKNOWLEDGED = "acknowledged"
    PARTIALLY_FULFILLED = "partially_fulfilled"
    FULFILLED = "fulfilled"
    DISPUTED = "disputed"
    DEFAULTED = "defaulted"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True, kw_only=True)
class MarginCallFulfilmentRecord:
    """Single cash or non-cash delivery fulfilling all or part of an issued margin call."""

    fulfilment_id: str
    asset_kind: CollateralAssetKind
    delivery_currency: CurrencyCode
    delivered_amount: Decimal
    supplied_value_in_call_currency: Decimal
    fulfilled_at: datetime
    cashflow: CashFlow | None = None
    non_cash_obligation: NonCashCollateralObligation | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "fulfilment_id", _text(self.fulfilment_id, "fulfilment_id"))
        ak = self.asset_kind if isinstance(self.asset_kind, CollateralAssetKind) else CollateralAssetKind(str(self.asset_kind))
        object.__setattr__(self, "asset_kind", ak)
        object.__setattr__(self, "delivery_currency", CurrencyCode(str(self.delivery_currency)))
        object.__setattr__(self, "delivered_amount", _exact_decimal(self.delivered_amount, "delivered_amount"))
        sv = _exact_decimal(self.supplied_value_in_call_currency, "supplied_value_in_call_currency")
        if sv <= Decimal("0"):
            raise ValueError("supplied_value_in_call_currency must be > 0")
        object.__setattr__(self, "supplied_value_in_call_currency", sv)
        object.__setattr__(self, "fulfilled_at", UTCTimestamp(self.fulfilled_at).value)


@dataclass(frozen=True, slots=True, kw_only=True)
class MarginCallRecord:
    """Immutable margin call record tracking issuance, UTC deadline, eligible currencies, and fulfilments."""

    call_id: str
    instrument_id: InstrumentId
    margin_type: MarginTypeKind
    caller: PartyReference
    responder: PartyReference
    call_currency: CurrencyCode
    called_amount: Decimal
    issued_at: datetime
    deadline_at: datetime
    eligible_currencies: tuple[CurrencyCode, ...] = ()
    clearing_arrangement: ClearingArrangementKind = ClearingArrangementKind.BILATERAL
    segregation: CollateralSegregationKind = CollateralSegregationKind.SEGREGATED_INDIVIDUAL
    status: MarginCallStatus = MarginCallStatus.ISSUED
    disputed_amount: Decimal = Decimal("0")
    fulfilments: tuple[MarginCallFulfilmentRecord, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "call_id", _text(self.call_id, "call_id"))
        iid = (
            self.instrument_id
            if isinstance(self.instrument_id, InstrumentId)
            else InstrumentId(str(self.instrument_id))
        )
        mt = self.margin_type if isinstance(self.margin_type, MarginTypeKind) else MarginTypeKind(str(self.margin_type))
        ccy = CurrencyCode(str(self.call_currency))
        amt = _exact_decimal(self.called_amount, "called_amount")
        if amt <= Decimal("0"):
            raise ValueError(f"called_amount must be > 0 (got {amt})")
        issued = UTCTimestamp(self.issued_at).value
        deadline = UTCTimestamp(self.deadline_at).value
        if deadline < issued:
            raise ValueError("deadline_at cannot precede issued_at")
        elig = tuple(CurrencyCode(str(c)) for c in self.eligible_currencies) if self.eligible_currencies else (ccy,)
        clr = (
            self.clearing_arrangement
            if isinstance(self.clearing_arrangement, ClearingArrangementKind)
            else ClearingArrangementKind(str(self.clearing_arrangement))
        )
        seg = (
            self.segregation
            if isinstance(self.segregation, CollateralSegregationKind)
            else CollateralSegregationKind(str(self.segregation))
        )
        st = self.status if isinstance(self.status, MarginCallStatus) else MarginCallStatus(str(self.status))
        disp = _exact_decimal(self.disputed_amount, "disputed_amount")
        if disp < Decimal("0") or disp > amt:
            raise ValueError("disputed_amount must lie in [0, called_amount]")

        object.__setattr__(self, "instrument_id", iid)
        object.__setattr__(self, "margin_type", mt)
        object.__setattr__(self, "call_currency", ccy)
        object.__setattr__(self, "called_amount", amt)
        object.__setattr__(self, "issued_at", issued)
        object.__setattr__(self, "deadline_at", deadline)
        object.__setattr__(self, "eligible_currencies", elig)
        object.__setattr__(self, "clearing_arrangement", clr)
        object.__setattr__(self, "segregation", seg)
        object.__setattr__(self, "status", st)
        object.__setattr__(self, "disputed_amount", disp)
        object.__setattr__(self, "fulfilments", tuple(self.fulfilments))

    @property
    def fulfilled_value(self) -> Decimal:
        return sum((f.supplied_value_in_call_currency for f in self.fulfilments), Decimal("0"))

    @property
    def remaining_amount(self) -> Decimal:
        return max(self.called_amount - self.fulfilled_value, Decimal("0"))

    def is_overdue(self, evaluation_at: datetime) -> bool:
        if self.status in (MarginCallStatus.FULFILLED, MarginCallStatus.CANCELLED):
            return False
        eval_utc = UTCTimestamp(evaluation_at).value
        return self.remaining_amount > Decimal("0") and eval_utc > self.deadline_at

    def record_fulfilment(
        self,
        *,
        fulfilment_id: str,
        asset_kind: CollateralAssetKind,
        delivery_currency: CurrencyCode | str,
        delivered_amount: Decimal,
        fulfilled_at: datetime,
        supplied_value_in_call_currency: Decimal | None = None,
        asset_identifier: str | None = None,
        quantity_or_par_value: Decimal | None = None,
        payment_or_delivery_date: date | None = None,
        perspective_party: PartyReference | str | None = None,
    ) -> MarginCallRecord:
        """Record a cash or non-cash fulfilment (supporting multiple eligible currencies) and return updated call."""
        deliv_ccy = CurrencyCode(str(delivery_currency))
        if deliv_ccy not in self.eligible_currencies:
            raise ValueError(
                f"Currency {deliv_ccy} is not in eligible_currencies {[str(c) for c in self.eligible_currencies]}"
            )
        deliv_amt = _exact_decimal(delivered_amount, "delivered_amount")
        if supplied_value_in_call_currency is None:
            if deliv_ccy != self.call_currency:
                raise ValueError(
                    f"supplied_value_in_call_currency is required when fulfilling {self.call_currency} call in {deliv_ccy}"
                )
            call_val = deliv_amt
        else:
            call_val = _exact_decimal(supplied_value_in_call_currency, "supplied_value_in_call_currency")

        ak = asset_kind if isinstance(asset_kind, CollateralAssetKind) else CollateralAssetKind(str(asset_kind))
        out = build_collateral_transfer(
            CollateralTransferSpec(
                transfer_id=fulfilment_id,
                instrument_id=self.instrument_id,
                margin_type=self.margin_type,
                action=CollateralActionKind.POST,
                asset_kind=ak,
                currency=deliv_ccy,
                deliverer=self.responder,
                receiver=self.caller,
                amount_or_supplied_value=deliv_amt,
                payment_or_delivery_date=payment_or_delivery_date or UTCTimestamp(fulfilled_at).value.date(),
                asset_identifier=asset_identifier,
                quantity_or_par_value=quantity_or_par_value,
                segregation=self.segregation,
                clearing_arrangement=self.clearing_arrangement,
            ),
            perspective_party=perspective_party if perspective_party is not None else self.responder,
        )
        rec = MarginCallFulfilmentRecord(
            fulfilment_id=fulfilment_id,
            asset_kind=ak,
            delivery_currency=deliv_ccy,
            delivered_amount=deliv_amt,
            supplied_value_in_call_currency=call_val,
            fulfilled_at=fulfilled_at,
            cashflow=out.cashflow,
            non_cash_obligation=out.non_cash_obligation,
        )
        new_fulfilments = (*self.fulfilments, rec)
        total_fulfilled = sum((f.supplied_value_in_call_currency for f in new_fulfilments), Decimal("0"))
        new_status = (
            MarginCallStatus.FULFILLED
            if total_fulfilled >= self.called_amount
            else MarginCallStatus.PARTIALLY_FULFILLED
        )
        return replace(self, fulfilments=new_fulfilments, status=new_status)

    def dispute(self, disputed_amount: Decimal) -> MarginCallRecord:
        return replace(
            self,
            disputed_amount=_exact_decimal(disputed_amount, "disputed_amount"),
            status=MarginCallStatus.DISPUTED,
        )


def issue_margin_call(
    *,
    call_id: str,
    instrument_id: InstrumentId | str,
    margin_type: MarginTypeKind,
    caller: PartyReference,
    responder: PartyReference,
    call_currency: CurrencyCode | str,
    called_amount: Decimal,
    issued_at: datetime,
    deadline_at: datetime,
    eligible_currencies: tuple[CurrencyCode | str, ...] = (),
    clearing_arrangement: ClearingArrangementKind = ClearingArrangementKind.BILATERAL,
    segregation: CollateralSegregationKind = CollateralSegregationKind.SEGREGATED_INDIVIDUAL,
) -> MarginCallRecord:
    """Issue a new immutable :class:`MarginCallRecord`."""
    return MarginCallRecord(
        call_id=call_id,
        instrument_id=InstrumentId(str(instrument_id)),
        margin_type=margin_type,
        caller=caller,
        responder=responder,
        call_currency=CurrencyCode(str(call_currency)),
        called_amount=called_amount,
        issued_at=issued_at,
        deadline_at=deadline_at,
        eligible_currencies=tuple(CurrencyCode(str(c)) for c in eligible_currencies),
        clearing_arrangement=clearing_arrangement,
        segregation=segregation,
    )
