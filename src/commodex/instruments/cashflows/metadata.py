"""Associated cashflow metadata keeping specialised trade, delivery, netting, and provenance fields off ``CashFlow``."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from types import MappingProxyType
from typing import Any

from ...core.calendar.types import UTCTimestamp
from ..specifications.identifiers import _text
from .enums import NettingEligibility, SettlementMethod
from .identifiers import (
    CashFlowId,
    ClearingHouseId,
    CommodityId,
    LocationId,
    ProductId,
    SpecificationVersion,
    TradeId,
    TransactionId,
    VenueId,
)
from .references import AgreementReference, InvoiceReference

__all__ = (
    "DateWindow",
    "RevisionLink",
    "CashFlowMetadata",
)


def _req_date(val: date | None, name: str) -> date | None:
    if val is None:
        return None
    if type(val) is not date:
        raise TypeError(f"{name} must be a datetime.date (got {type(val).__name__})")
    return val


def _opt_utc(val: datetime | UTCTimestamp | None, name: str) -> datetime | None:
    if val is None:
        return None
    if isinstance(val, UTCTimestamp):
        return val.value
    if isinstance(val, datetime):
        return UTCTimestamp(val).value
    raise TypeError(f"{name} must be a timezone-aware datetime or UTCTimestamp")


def _freeze_mapping(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    if not isinstance(meta, Mapping):
        raise TypeError("attributes must be a Mapping")
    return MappingProxyType({str(k): v for k, v in sorted(meta.items(), key=lambda kv: str(kv[0]))})


@dataclass(frozen=True, slots=True)
class DateWindow:
    """Inclusive ``[start_date, end_date]`` date window (delivery period, payment window, pricing/fixing period)."""

    start_date: date
    end_date: date

    def __post_init__(self) -> None:
        if type(self.start_date) is not date or type(self.end_date) is not date:
            raise TypeError("DateWindow bounds must be datetime.date instances")
        if self.end_date < self.start_date:
            raise ValueError(f"DateWindow end_date ({self.end_date}) precedes start_date ({self.start_date})")

    def contains(self, day: date) -> bool:
        if type(day) is not date:
            raise TypeError("day must be a datetime.date")
        return self.start_date <= day <= self.end_date


@dataclass(frozen=True, slots=True, kw_only=True)
class RevisionLink:
    """Revision and supersession lineage connecting revised or replaced cashflows."""

    prior_cashflow_id: CashFlowId | None = None
    superseded_by_id: CashFlowId | None = None
    revision_reason: str | None = None

    def __post_init__(self) -> None:
        if self.prior_cashflow_id is not None and not isinstance(self.prior_cashflow_id, CashFlowId):
            object.__setattr__(self, "prior_cashflow_id", CashFlowId(str(self.prior_cashflow_id)))
        if self.superseded_by_id is not None and not isinstance(self.superseded_by_id, CashFlowId):
            object.__setattr__(self, "superseded_by_id", CashFlowId(str(self.superseded_by_id)))
        if self.revision_reason is not None:
            object.__setattr__(self, "revision_reason", _text(self.revision_reason, "revision_reason"))


@dataclass(frozen=True, slots=True, kw_only=True)
class CashFlowMetadata:
    """Optional contextual, operational, delivery, netting, and provenance metadata for a :class:`CashFlow`.

    Keeps the base :class:`CashFlow` class concise and instrument-independent while supporting:
    - Trade and transaction identifiers
    - Commodity and product identifiers
    - Clearing house and settlement venue
    - Delivery location and period
    - Invoice references
    - Payment windows, original and adjusted payment dates
    - Pricing and fixing periods
    - Netting eligibility, governing agreement, and settlement method
    - Calculation timestamp, revision/supersession lineage, and source specification version
    """

    trade_id: TradeId | None = None
    transaction_id: TransactionId | None = None
    commodity_id: CommodityId | None = None
    product_id: ProductId | None = None
    clearing_house_id: ClearingHouseId | None = None
    settlement_venue_id: VenueId | None = None
    delivery_location_id: LocationId | None = None
    delivery_period: DateWindow | None = None
    invoice_reference: InvoiceReference | None = None
    payment_window: DateWindow | None = None
    original_payment_date: date | None = None
    adjusted_payment_date: date | None = None
    pricing_period: DateWindow | None = None
    fixing_period: DateWindow | None = None
    netting_eligibility: NettingEligibility = NettingEligibility.ELIGIBLE
    agreement_reference: AgreementReference | None = None
    settlement_method: SettlementMethod | None = None
    calculated_at: datetime | None = None
    revision: RevisionLink | None = None
    source_specification_version: SpecificationVersion | None = None
    tags: frozenset[str] = frozenset()
    attributes: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        if self.trade_id is not None and not isinstance(self.trade_id, TradeId):
            object.__setattr__(self, "trade_id", TradeId(str(self.trade_id)))
        if self.transaction_id is not None and not isinstance(self.transaction_id, TransactionId):
            object.__setattr__(self, "transaction_id", TransactionId(str(self.transaction_id)))
        if self.commodity_id is not None and not isinstance(self.commodity_id, CommodityId):
            object.__setattr__(self, "commodity_id", CommodityId(str(self.commodity_id)))
        if self.product_id is not None and not isinstance(self.product_id, ProductId):
            object.__setattr__(self, "product_id", ProductId(str(self.product_id)))
        if self.clearing_house_id is not None and not isinstance(self.clearing_house_id, ClearingHouseId):
            object.__setattr__(self, "clearing_house_id", ClearingHouseId(str(self.clearing_house_id)))
        if self.settlement_venue_id is not None and not isinstance(self.settlement_venue_id, VenueId):
            object.__setattr__(self, "settlement_venue_id", VenueId(str(self.settlement_venue_id)))
        if self.delivery_location_id is not None and not isinstance(self.delivery_location_id, LocationId):
            object.__setattr__(self, "delivery_location_id", LocationId(str(self.delivery_location_id)))

        for w_attr in ("delivery_period", "payment_window", "pricing_period", "fixing_period"):
            w = getattr(self, w_attr)
            if w is not None and not isinstance(w, DateWindow):
                raise TypeError(f"{w_attr} must be a DateWindow or None")

        if self.invoice_reference is not None and not isinstance(self.invoice_reference, InvoiceReference):
            raise TypeError("invoice_reference must be an InvoiceReference or None")
        object.__setattr__(self, "original_payment_date", _req_date(self.original_payment_date, "original_payment_date"))
        object.__setattr__(self, "adjusted_payment_date", _req_date(self.adjusted_payment_date, "adjusted_payment_date"))

        ne = (
            self.netting_eligibility
            if isinstance(self.netting_eligibility, NettingEligibility)
            else NettingEligibility(str(self.netting_eligibility))
        )
        object.__setattr__(self, "netting_eligibility", ne)
        if self.agreement_reference is not None and not isinstance(self.agreement_reference, AgreementReference):
            raise TypeError("agreement_reference must be an AgreementReference or None")
        if self.settlement_method is not None:
            sm = (
                self.settlement_method
                if isinstance(self.settlement_method, SettlementMethod)
                else SettlementMethod(str(self.settlement_method))
            )
            object.__setattr__(self, "settlement_method", sm)

        object.__setattr__(self, "calculated_at", _opt_utc(self.calculated_at, "calculated_at"))
        if self.revision is not None and not isinstance(self.revision, RevisionLink):
            raise TypeError("revision must be a RevisionLink or None")
        if self.source_specification_version is not None and not isinstance(
            self.source_specification_version, SpecificationVersion
        ):
            object.__setattr__(
                self, "source_specification_version", SpecificationVersion(str(self.source_specification_version))
            )
        object.__setattr__(self, "tags", frozenset(_text(t, "tag") for t in self.tags))
        object.__setattr__(self, "attributes", _freeze_mapping(self.attributes))
