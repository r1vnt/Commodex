"""Immutable typed CashFlowCollection with non-mutating queries, aggregation, netting, and optional export adapters."""

from __future__ import annotations

import importlib
import json
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, overload

from .aggregation.aggregator import AggregationResult, aggregate_cashflows, extract_dimension_value
from .aggregation.buckets import CustomDateBucket
from .aggregation.enums import AggregationDimension, NettingType, TimeBucketGranularity
from .aggregation.netting import NettingAgreementRule, NettingResult, execute_netting
from .base import CashFlow
from .enums import (
    AmountCertainty,
    CashFlowCategory,
    CashFlowDirection,
    CashFlowStatus,
    CashFlowType,
    CustomCashFlowType,
    DueStatus,
    EconomicPurpose,
    PaymentStatus,
)
from .identifiers import CurrencyCode, InstrumentId
from .projection.models import is_determined_obligation
from .references import PartyReference
from .results.cashflow_schedule import CashFlowSchedule
from .status import derive_due_status

__all__ = ("CashFlowCollection",)

_ZERO = Decimal("0")
_TERMINAL_UNOUTSTANDING = frozenset(
    {
        CashFlowStatus.SETTLED,
        CashFlowStatus.CANCELLED,
        CashFlowStatus.SUPERSEDED,
        CashFlowStatus.REVERSED,
    }
)
_PROJECTED_CERTAINTIES = frozenset(
    {
        AmountCertainty.PROJECTED,
        AmountCertainty.ESTIMATED,
        AmountCertainty.SCENARIO,
    }
)
_UNRESOLVED_CERTAINTIES = frozenset(
    {
        AmountCertainty.UNRESOLVED,
        AmountCertainty.PARTIAL,
        AmountCertainty.FORMULA,
        AmountCertainty.CONDITIONAL,
        AmountCertainty.CONTINGENT,
    }
)


def _require_optional(module_name: str, feature: str) -> Any:
    try:
        return importlib.import_module(module_name)
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise ImportError(
            f"Optional dependency {module_name!r} is required for {feature}; "
            f"install it with `pip install {module_name}`"
        ) from exc


def _cashflow_to_record(cf: CashFlow, *, include_metadata: bool = False, as_strings: bool = False) -> dict[str, Any]:
    val = cf.amount.value
    signed = cf.signed_amount
    rec: dict[str, Any] = {
        "cashflow_id": str(cf.cashflow_id),
        "instrument_id": str(cf.instrument_id),
        "cashflow_type": cf.cashflow_type.value,
        "category": cf.category.value,
        "economic_purpose": cf.economic_purpose.value if cf.economic_purpose else None,
        "currency": str(cf.currency),
        "direction": cf.direction.value,
        "certainty": cf.amount.certainty.value,
        "amount": str(val) if (as_strings and val is not None) else val,
        "signed_amount": str(signed) if (as_strings and signed is not None) else signed,
        "payment_date": cf.effective_payment_date.isoformat() if cf.effective_payment_date else None,
        "determination_date": cf.determination_date.isoformat() if cf.determination_date else None,
        "accrual_start": cf.accrual_start.isoformat() if cf.accrual_start else None,
        "accrual_end": cf.accrual_end.isoformat() if cf.accrual_end else None,
        "status": cf.status.value,
        "payer_id": cf.payer.party_id if cf.payer else None,
        "receiver_id": cf.receiver.party_id if cf.receiver else None,
        "leg_id": str(cf.leg_id) if cf.leg_id else None,
        "obligation_id": str(cf.obligation_id) if cf.obligation_id else None,
        "version": cf.version,
    }
    if include_metadata:
        meta = cf.metadata
        rec["trade_id"] = str(meta.trade_id) if meta.trade_id else None
        rec["commodity_id"] = str(meta.commodity_id) if meta.commodity_id else None
        rec["clearing_house_id"] = str(meta.clearing_house_id) if meta.clearing_house_id else None
        rec["settlement_venue_id"] = str(meta.settlement_venue_id) if meta.settlement_venue_id else None
        rec["delivery_location_id"] = str(meta.delivery_location_id) if meta.delivery_location_id else None
        rec["agreement_id"] = str(meta.agreement_reference.agreement_id) if meta.agreement_reference else None
        rec["invoice_id"] = str(meta.invoice_reference.invoice_id) if meta.invoice_reference else None
        rec["settlement_method"] = meta.settlement_method.value if meta.settlement_method else None
        rec["netting_eligibility"] = meta.netting_eligibility.value
        rec["calculated_at"] = meta.calculated_at.isoformat() if meta.calculated_at else None
    return rec


@dataclass(frozen=True)
class CashFlowCollection:
    """Immutable, typed collection of :class:`CashFlow` objects with non-mutating query and export operations."""

    items: tuple[CashFlow, ...] = ()

    def __post_init__(self) -> None:
        cfs = tuple(self.items)
        for cf in cfs:
            if not isinstance(cf, CashFlow):
                raise TypeError(f"CashFlowCollection only accepts CashFlow instances, got {type(cf).__name__}")
        object.__setattr__(self, "items", cfs)

    @classmethod
    def of(cls, cashflows: Iterable[CashFlow]) -> CashFlowCollection:
        return cls(items=tuple(cashflows))

    def __len__(self) -> int:
        return len(self.items)

    def __iter__(self) -> Iterator[CashFlow]:
        return iter(self.items)

    def __bool__(self) -> bool:
        return bool(self.items)

    @overload
    def __getitem__(self, index: int) -> CashFlow: ...

    @overload
    def __getitem__(self, index: slice) -> CashFlowCollection: ...

    def __getitem__(self, index: int | slice) -> CashFlow | CashFlowCollection:
        if isinstance(index, slice):
            return CashFlowCollection(self.items[index])
        return self.items[index]

    # ------------------------------------------------------------------
    # Non-mutating combinators
    # ------------------------------------------------------------------

    def append(self, cashflow: CashFlow) -> CashFlowCollection:
        if not isinstance(cashflow, CashFlow):
            raise TypeError(f"Expected CashFlow, got {type(cashflow).__name__}")
        return CashFlowCollection((*self.items, cashflow))

    def extend(self, cashflows: Iterable[CashFlow]) -> CashFlowCollection:
        return CashFlowCollection((*self.items, *cashflows))

    def to_schedule(self, *, schedule_name: str | None = None) -> CashFlowSchedule:
        return CashFlowSchedule.from_cashflows(self.items, schedule_name=schedule_name)

    def totals_by_currency(self, *, perspective_party: PartyReference | str | None = None) -> dict[CurrencyCode, Decimal]:
        totals: dict[CurrencyCode, Decimal] = {}
        for cf in self.items:
            signed = (
                cf.signed_amount_for_party(perspective_party)
                if (perspective_party is not None and cf.payer is not None and cf.receiver is not None)
                else cf.signed_amount
            )
            if signed is not None:
                totals[cf.currency] = totals.get(cf.currency, _ZERO) + signed
        return totals

    # ------------------------------------------------------------------
    # Filtering, sorting, and grouping
    # ------------------------------------------------------------------

    def filter(
        self,
        predicate: Callable[[CashFlow], bool] | None = None,
        *,
        cashflow_types: Iterable[CashFlowType | CustomCashFlowType | str] | None = None,
        categories: Iterable[CashFlowCategory | str] | None = None,
        statuses: Iterable[CashFlowStatus | str] | None = None,
        economic_purposes: Iterable[EconomicPurpose | str] | None = None,
        currencies: Iterable[CurrencyCode | str] | None = None,
        instrument_ids: Iterable[InstrumentId | str] | None = None,
        direction: CashFlowDirection | str | None = None,
    ) -> CashFlowCollection:
        """Return a new :class:`CashFlowCollection` matching `predicate` and/or typed attribute filters."""
        type_set = {t.value if isinstance(t, (CashFlowType, CustomCashFlowType)) else str(t) for t in cashflow_types} if cashflow_types is not None else None
        cat_set = {c if isinstance(c, CashFlowCategory) else CashFlowCategory(str(c)) for c in categories} if categories is not None else None
        st_set = {s if isinstance(s, CashFlowStatus) else CashFlowStatus(str(s)) for s in statuses} if statuses is not None else None
        ep_set = {p if isinstance(p, EconomicPurpose) else EconomicPurpose(str(p)) for p in economic_purposes} if economic_purposes is not None else None
        ccy_set = {CurrencyCode(str(c)) for c in currencies} if currencies is not None else None
        inst_set = {InstrumentId(str(i)) for i in instrument_ids} if instrument_ids is not None else None
        dir_val = (
            (direction if isinstance(direction, CashFlowDirection) else CashFlowDirection(str(direction)))
            if direction is not None
            else None
        )

        out: list[CashFlow] = []
        for cf in self.items:
            if type_set is not None and cf.cashflow_type.value not in type_set:
                continue
            if cat_set is not None and cf.category not in cat_set:
                continue
            if st_set is not None and cf.status not in st_set:
                continue
            if ep_set is not None and cf.economic_purpose not in ep_set:
                continue
            if ccy_set is not None and cf.currency not in ccy_set:
                continue
            if inst_set is not None and cf.instrument_id not in inst_set:
                continue
            if dir_val is not None and cf.direction is not dir_val:
                continue
            if predicate is not None and not predicate(cf):
                continue
            out.append(cf)
        return CashFlowCollection(tuple(out))

    def sort(
        self,
        *,
        key: Callable[[CashFlow], Any] | None = None,
        by: str = "payment_date",
        reverse: bool = False,
    ) -> CashFlowCollection:
        """Return a new sorted :class:`CashFlowCollection` by callable `key` or named field."""
        if key is not None:
            return CashFlowCollection(tuple(sorted(self.items, key=key, reverse=reverse)))

        def _default_key(cf: CashFlow) -> Any:
            if by == "payment_date":
                eff = cf.effective_payment_date
                return (0 if eff is not None else 1, eff or date.max, str(cf.cashflow_id))
            if by == "amount":
                return (0 if cf.amount.value is not None else 1, cf.amount.value or _ZERO, str(cf.cashflow_id))
            if by == "signed_amount":
                s = cf.signed_amount
                return (0 if s is not None else 1, s or _ZERO, str(cf.cashflow_id))
            if by == "currency":
                return (str(cf.currency), cf.effective_payment_date or date.max, str(cf.cashflow_id))
            if by == "instrument_id":
                return (str(cf.instrument_id), cf.effective_payment_date or date.max, str(cf.cashflow_id))
            if by == "cashflow_id":
                return str(cf.cashflow_id)
            raise ValueError(f"Unsupported sort field: {by!r}")

        return CashFlowCollection(tuple(sorted(self.items, key=_default_key, reverse=reverse)))

    def group_by(
        self,
        key: AggregationDimension | str | Callable[[CashFlow], Any],
        *,
        perspective_party: PartyReference | str | None = None,
    ) -> dict[Any, CashFlowCollection]:
        """Group cashflows non-mutatingly by an :class:`AggregationDimension` or callable key."""
        grouped: dict[Any, list[CashFlow]] = {}
        if callable(key):
            for cf in self.items:
                grouped.setdefault(key(cf), []).append(cf)
        else:
            dim = key if isinstance(key, AggregationDimension) else AggregationDimension(str(key))
            for cf in self.items:
                k = extract_dimension_value(cf, dim, perspective_party=perspective_party)
                grouped.setdefault(k, []).append(cf)
        return {k: CashFlowCollection(tuple(v)) for k, v in grouped.items()}

    def between(self, start_date: date, end_date: date, *, inclusive: bool = True) -> CashFlowCollection:
        """Filter cashflows whose effective payment date falls within `[start_date, end_date]`."""
        if end_date < start_date:
            raise ValueError("end_date cannot precede start_date")
        return self.filter(
            lambda cf: cf.effective_payment_date is not None
            and (
                (start_date <= cf.effective_payment_date <= end_date)
                if inclusive
                else (start_date < cf.effective_payment_date < end_date)
            )
        )

    @overload
    def by_currency(self, currency: CurrencyCode | str) -> CashFlowCollection: ...

    @overload
    def by_currency(self, currency: None = None) -> dict[CurrencyCode, CashFlowCollection]: ...

    def by_currency(
        self, currency: CurrencyCode | str | None = None
    ) -> CashFlowCollection | dict[CurrencyCode, CashFlowCollection]:
        """Filter to one currency or partition into a currency-keyed dict of collections."""
        if currency is not None:
            ccy = currency if isinstance(currency, CurrencyCode) else CurrencyCode(str(currency))
            return self.filter(currencies=(ccy,))
        grouped: dict[CurrencyCode, list[CashFlow]] = {}
        for cf in self.items:
            grouped.setdefault(cf.currency, []).append(cf)
        return {k: CashFlowCollection(tuple(v)) for k, v in sorted(grouped.items(), key=lambda kv: str(kv[0]))}

    @overload
    def by_counterparty(
        self, party: PartyReference | str, *, perspective_party: PartyReference | str | None = None
    ) -> CashFlowCollection: ...

    @overload
    def by_counterparty(
        self, party: None = None, *, perspective_party: PartyReference | str | None = None
    ) -> dict[str, CashFlowCollection]: ...

    def by_counterparty(
        self,
        party: PartyReference | str | None = None,
        *,
        perspective_party: PartyReference | str | None = None,
    ) -> CashFlowCollection | dict[str, CashFlowCollection]:
        """Filter to cashflows involving `party` or partition by counterparty ID."""
        if party is not None:
            pid = party.party_id if isinstance(party, PartyReference) else str(party)
            return self.filter(
                lambda cf: (cf.payer is not None and cf.payer.party_id == pid)
                or (cf.receiver is not None and cf.receiver.party_id == pid)
            )
        return self.group_by(AggregationDimension.COUNTERPARTY, perspective_party=perspective_party)

    @overload
    def by_instrument(self, instrument_id: InstrumentId | str) -> CashFlowCollection: ...

    @overload
    def by_instrument(self, instrument_id: None = None) -> dict[InstrumentId, CashFlowCollection]: ...

    def by_instrument(
        self, instrument_id: InstrumentId | str | None = None
    ) -> CashFlowCollection | dict[InstrumentId, CashFlowCollection]:
        """Filter to one `instrument_id` or partition by `InstrumentId`."""
        if instrument_id is not None:
            iid = instrument_id if isinstance(instrument_id, InstrumentId) else InstrumentId(str(instrument_id))
            return self.filter(instrument_ids=(iid,))
        grouped: dict[InstrumentId, list[CashFlow]] = {}
        for cf in self.items:
            grouped.setdefault(cf.instrument_id, []).append(cf)
        return {k: CashFlowCollection(tuple(v)) for k, v in sorted(grouped.items(), key=lambda kv: str(kv[0]))}

    # ------------------------------------------------------------------
    # State & certainty selectors
    # ------------------------------------------------------------------

    def outstanding(self) -> CashFlowCollection:
        """Active cashflows that have not been fully settled, cancelled, superseded, or reversed."""
        def _is_outstanding(cf: CashFlow) -> bool:
            if cf.status in _TERMINAL_UNOUTSTANDING:
                return False
            if cf.state is not None and cf.state.payment_status is PaymentStatus.PAID:
                return False
            if cf.amount.is_zero:
                return False
            return True

        return self.filter(_is_outstanding)

    def overdue(self, as_of_date: date) -> CashFlowCollection:
        """Outstanding cashflows whose payment deadline has passed as of `as_of_date`."""
        if type(as_of_date) is not date:
            raise TypeError("as_of_date must be a datetime.date")

        def _is_overdue(cf: CashFlow) -> bool:
            if cf.status in _TERMINAL_UNOUTSTANDING:
                return False
            pstatus = cf.state.payment_status if cf.state is not None else PaymentStatus.UNPAID
            out_amt = cf.amount.value if (cf.amount.has_value and cf.amount.value is not None) else None
            due_st = derive_due_status(
                evaluation_at=as_of_date,
                payment_deadline=cf.effective_payment_date,
                outstanding_amount=out_amt,
                payment_status=pstatus,
            )
            return due_st is DueStatus.OVERDUE

        return self.filter(_is_overdue)

    def determined(self) -> CashFlowCollection:
        """Definitively determined contractual obligations (excluding projections and unresolved amounts)."""
        return self.filter(is_determined_obligation)

    def projected(self) -> CashFlowCollection:
        """Projected, estimated, or scenario cashflows (strictly distinct from determined obligations)."""
        return self.filter(
            lambda cf: cf.amount.certainty in _PROJECTED_CERTAINTIES
            or cf.status in {CashFlowStatus.PROJECTED, CashFlowStatus.INDICATIVE}
        )

    def unresolved(self) -> CashFlowCollection:
        """Cashflows whose monetary amounts are unresolved, partial, conditional, contingent, or symbolic formulas."""
        return self.filter(
            lambda cf: cf.amount.certainty in _UNRESOLVED_CERTAINTIES or cf.status is CashFlowStatus.UNRESOLVED
        )

    # ------------------------------------------------------------------
    # Calculational aggregation & contractual netting
    # ------------------------------------------------------------------

    def aggregate(
        self,
        *,
        dimensions: Sequence[AggregationDimension | str] = (),
        time_granularity: TimeBucketGranularity | str | None = None,
        perspective_party: PartyReference | str | None = None,
        exclude_inactive: bool = True,
        intraday_interval_minutes: int = 60,
        summer_start_month: int = 4,
        winter_start_month: int = 10,
        custom_buckets: Sequence[CustomDateBucket] = (),
    ) -> AggregationResult:
        """Delegate to calculational :func:`aggregate_cashflows` without altering payment obligations."""
        return aggregate_cashflows(
            self.items,
            dimensions=dimensions,
            time_granularity=time_granularity,
            perspective_party=perspective_party,
            exclude_inactive=exclude_inactive,
            intraday_interval_minutes=intraday_interval_minutes,
            summer_start_month=summer_start_month,
            winter_start_month=winter_start_month,
            custom_buckets=custom_buckets,
        )

    def net(
        self,
        *,
        netting_type: NettingType | str,
        agreement_rule: NettingAgreementRule | None = None,
        perspective_party: PartyReference | None = None,
        instruction_id_prefix: str = "NET",
    ) -> NettingResult:
        """Delegate to validated :func:`execute_netting` preserving all original gross cashflows."""
        return execute_netting(
            self.items,
            netting_type=netting_type,
            agreement_rule=agreement_rule,
            perspective_party=perspective_party,
            instruction_id_prefix=instruction_id_prefix,
        )

    # ------------------------------------------------------------------
    # Export adapters (optional dependencies loaded lazily)
    # ------------------------------------------------------------------

    def to_records(self, *, include_metadata: bool = False, as_strings: bool = False) -> list[dict[str, Any]]:
        """Export as a list of plain Python dictionaries."""
        return [
            _cashflow_to_record(cf, include_metadata=include_metadata, as_strings=as_strings)
            for cf in self.items
        ]

    def to_json(self, *, indent: int | None = None, include_metadata: bool = False) -> str:
        """Export as lossless JSON (exact Decimal amounts encoded as strings)."""
        return json.dumps(self.to_records(include_metadata=include_metadata, as_strings=True), indent=indent)

    def to_pandas(self, *, include_metadata: bool = False, as_strings: bool = False) -> Any:
        """Export as a ``pandas.DataFrame`` (requires optional ``pandas`` dependency)."""
        pd = _require_optional("pandas", "CashFlowCollection.to_pandas()")
        return pd.DataFrame(self.to_records(include_metadata=include_metadata, as_strings=as_strings))

    def to_numpy(self, *, field: str = "signed_amount", dtype: Any = object) -> Any:
        """Export a numeric or structured column as a ``numpy.ndarray`` (requires optional ``numpy``)."""
        np = _require_optional("numpy", "CashFlowCollection.to_numpy()")
        records = self.to_records(include_metadata=False, as_strings=False)
        if field not in (records[0] if records else {"signed_amount", "amount"}):
            if records:
                raise KeyError(f"Unknown cashflow export field: {field!r}")
        values = [r[field] for r in records]
        if dtype is float or str(dtype).startswith("float"):
            values = [float(v) if v is not None else float("nan") for v in values]
        return np.array(values, dtype=dtype)

    def to_arrow(self, *, include_metadata: bool = False) -> Any:
        """Export as a ``pyarrow.Table`` (requires optional ``pyarrow`` dependency)."""
        pa = _require_optional("pyarrow", "CashFlowCollection.to_arrow()")
        return pa.Table.from_pylist(self.to_records(include_metadata=include_metadata, as_strings=True))

    def to_polars(self, *, include_metadata: bool = False) -> Any:
        """Export as a ``polars.DataFrame`` (requires optional ``polars`` dependency)."""
        pl = _require_optional("polars", "CashFlowCollection.to_polars()")
        return pl.DataFrame(self.to_records(include_metadata=include_metadata, as_strings=True))
