"""Calculational cashflow aggregation by 15 dimensions and 8 time bucket granularities (reporting only)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType

from ..amounts import ScenarioAmount
from ..base import CashFlow
from ..enums import CashFlowStatus, PaymentStatus
from ..identifiers import CashFlowId, CurrencyCode
from ..projection.models import is_determined_obligation
from ..references import PartyReference
from .buckets import CustomDateBucket, TimeBucket, assign_time_bucket
from .enums import AggregationDimension, TimeBucketGranularity

__all__ = (
    "CurrencyAggregateTotals",
    "AggregationBucket",
    "AggregationResult",
    "extract_dimension_value",
    "aggregate_cashflows",
    "aggregate_by_time_bucket",
)

_ZERO = Decimal("0")
_INACTIVE_STATUSES = frozenset({CashFlowStatus.CANCELLED, CashFlowStatus.SUPERSEDED, CashFlowStatus.REVERSED})


def _payment_status_for(cf: CashFlow) -> str:
    if cf.state is not None:
        return cf.state.payment_status.value
    if cf.status is CashFlowStatus.SETTLED:
        return PaymentStatus.PAID.value
    if cf.status is CashFlowStatus.PARTIALLY_SETTLED:
        return PaymentStatus.PARTIALLY_PAID.value
    if cf.status is CashFlowStatus.FAILED:
        return PaymentStatus.FAILED.value
    if cf.status is CashFlowStatus.REVERSED:
        return PaymentStatus.REVERSED.value
    return PaymentStatus.UNPAID.value


def extract_dimension_value(
    cashflow: CashFlow,
    dimension: AggregationDimension | str,
    *,
    perspective_party: PartyReference | str | None = None,
) -> str:
    """Extract a canonical string grouping key for `dimension` from a :class:`CashFlow`."""
    d = dimension if isinstance(dimension, AggregationDimension) else AggregationDimension(str(dimension))
    meta = cashflow.metadata
    attrs = meta.attributes

    if d is AggregationDimension.INSTRUMENT:
        return str(cashflow.instrument_id)
    if d is AggregationDimension.INSTRUMENT_FAMILY:
        return str(attrs.get("instrument_family", "unassigned"))
    if d is AggregationDimension.COMMODITY:
        return str(meta.commodity_id) if meta.commodity_id is not None else "unassigned"
    if d is AggregationDimension.COUNTERPARTY:
        persp_id = (
            perspective_party.party_id
            if isinstance(perspective_party, PartyReference)
            else (str(perspective_party) if perspective_party is not None else None)
        )
        if persp_id is not None:
            if cashflow.payer is not None and cashflow.payer.party_id != persp_id:
                return cashflow.payer.party_id
            if cashflow.receiver is not None and cashflow.receiver.party_id != persp_id:
                return cashflow.receiver.party_id
        p = cashflow.payer.party_id if cashflow.payer else "unknown"
        r = cashflow.receiver.party_id if cashflow.receiver else "unknown"
        return f"{p}->{r}"
    if d is AggregationDimension.CURRENCY:
        return str(cashflow.currency)
    if d is AggregationDimension.CONTRACTUAL_AGREEMENT:
        return str(meta.agreement_reference.agreement_id) if meta.agreement_reference is not None else "unassigned"
    if d is AggregationDimension.LEGAL_ENTITY:
        if "legal_entity" in attrs:
            return str(attrs["legal_entity"])
        persp_id = (
            perspective_party.party_id
            if isinstance(perspective_party, PartyReference)
            else (str(perspective_party) if perspective_party is not None else None)
        )
        for party in (cashflow.payer, cashflow.receiver):
            if party is not None and (persp_id is None or party.party_id == persp_id):
                return party.legal_entity_identifier or party.party_id
        return "unassigned"
    if d is AggregationDimension.PORTFOLIO_REFERENCE:
        return str(attrs.get("portfolio_id") or attrs.get("portfolio_reference") or "unassigned")
    if d is AggregationDimension.CLEARING_VENUE:
        if meta.clearing_house_id is not None:
            return str(meta.clearing_house_id)
        if meta.settlement_venue_id is not None:
            return str(meta.settlement_venue_id)
        return "bilateral"
    if d is AggregationDimension.DELIVERY_LOCATION:
        return str(meta.delivery_location_id) if meta.delivery_location_id is not None else "unassigned"
    if d is AggregationDimension.PAYMENT_DATE:
        eff = cashflow.effective_payment_date
        return eff.isoformat() if eff is not None else "unscheduled"
    if d is AggregationDimension.CASHFLOW_CATEGORY:
        return cashflow.category.value
    if d is AggregationDimension.PAYMENT_STATUS:
        return _payment_status_for(cashflow)
    if d is AggregationDimension.SCENARIO:
        if isinstance(cashflow.amount, ScenarioAmount):
            return cashflow.amount.scenario_id
        if "scenario_id" in attrs:
            return str(attrs["scenario_id"])
        return "base"
    if d is AggregationDimension.SETTLEMENT_ACCOUNT:
        if "settlement_account" in attrs:
            return str(attrs["settlement_account"])
        persp_id = (
            perspective_party.party_id
            if isinstance(perspective_party, PartyReference)
            else (str(perspective_party) if perspective_party is not None else None)
        )
        for party in (cashflow.payer, cashflow.receiver):
            if party is not None and party.account_id is not None:
                if persp_id is None or party.party_id == persp_id:
                    return party.account_id
        return "unassigned"
    raise ValueError(f"Unsupported AggregationDimension: {d!r}")  # pragma: no cover


@dataclass(frozen=True, slots=True, kw_only=True)
class CurrencyAggregateTotals:
    """Single-currency calculational rollup separating inflows, outflows, determined, projected, and unresolved items."""

    currency: CurrencyCode
    gross_inflows: Decimal
    gross_outflows: Decimal
    net_amount: Decimal
    determined_net: Decimal
    projected_net: Decimal
    cashflow_count: int
    unresolved_count: int
    cashflow_ids: tuple[CashFlowId, ...]


@dataclass(frozen=True, kw_only=True)
class AggregationBucket:
    """Single grouped reporting bucket preserving per-currency totals without implicit cross-currency summation."""

    group_key: Mapping[str, str]
    time_bucket: TimeBucket | None = None
    totals_by_currency: Mapping[CurrencyCode, CurrencyAggregateTotals] = field(
        default_factory=lambda: MappingProxyType({})
    )
    cashflows: tuple[CashFlow, ...] = ()


@dataclass(frozen=True, kw_only=True)
class AggregationResult:
    """Complete calculational aggregation output (strictly reporting, never alters contractual payment obligations)."""

    dimensions: tuple[AggregationDimension, ...]
    time_granularity: TimeBucketGranularity | None = None
    buckets: tuple[AggregationBucket, ...] = ()
    excluded_cashflow_ids: tuple[CashFlowId, ...] = ()
    is_contractual_netting: bool = field(default=False, init=False)

    @property
    def grand_totals_by_currency(self) -> dict[CurrencyCode, CurrencyAggregateTotals]:
        all_cfs: list[CashFlow] = []
        for b in self.buckets:
            all_cfs.extend(b.cashflows)
        return _rollup_by_currency(all_cfs)


def _rollup_by_currency(
    cashflows: Sequence[CashFlow],
    *,
    perspective_party: PartyReference | str | None = None,
) -> dict[CurrencyCode, CurrencyAggregateTotals]:
    by_ccy: dict[CurrencyCode, list[CashFlow]] = {}
    for cf in cashflows:
        by_ccy.setdefault(cf.currency, []).append(cf)

    out: dict[CurrencyCode, CurrencyAggregateTotals] = {}
    for ccy, group in sorted(by_ccy.items(), key=lambda kv: str(kv[0])):
        inflows = _ZERO
        outflows = _ZERO
        det_net = _ZERO
        proj_net = _ZERO
        unresolved_cnt = 0
        for cf in group:
            signed = (
                cf.signed_amount_for_party(perspective_party)
                if (perspective_party is not None and cf.payer is not None and cf.receiver is not None)
                else cf.signed_amount
            )
            if signed is None:
                unresolved_cnt += 1
                continue
            if signed > _ZERO:
                inflows += signed
            elif signed < _ZERO:
                outflows += abs(signed)
            if is_determined_obligation(cf):
                det_net += signed
            else:
                proj_net += signed
        out[ccy] = CurrencyAggregateTotals(
            currency=ccy,
            gross_inflows=inflows,
            gross_outflows=outflows,
            net_amount=inflows - outflows,
            determined_net=det_net,
            projected_net=proj_net,
            cashflow_count=len(group),
            unresolved_count=unresolved_cnt,
            cashflow_ids=tuple(cf.cashflow_id for cf in group),
        )
    return out


def aggregate_cashflows(
    cashflows: Sequence[CashFlow],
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
    """Group and aggregate cashflows calculationally across any combination of the 15 dimensions and 8 time buckets."""
    dims = tuple(
        d if isinstance(d, AggregationDimension) else AggregationDimension(str(d))
        for d in dimensions
    )
    gran = (
        None
        if time_granularity is None
        else (
            time_granularity
            if isinstance(time_granularity, TimeBucketGranularity)
            else TimeBucketGranularity(str(time_granularity))
        )
    )

    excluded: list[CashFlowId] = []
    grouped: dict[tuple[tuple[str, str], ...], tuple[TimeBucket | None, list[CashFlow]]] = {}

    for cf in cashflows:
        if not isinstance(cf, CashFlow):
            raise TypeError(f"Expected CashFlow, got {type(cf).__name__}")
        if exclude_inactive and cf.status in _INACTIVE_STATUSES:
            excluded.append(cf.cashflow_id)
            continue

        key_pairs: list[tuple[str, str]] = [
            (dim.value, extract_dimension_value(cf, dim, perspective_party=perspective_party))
            for dim in dims
        ]
        tb: TimeBucket | None = None
        if gran is not None:
            raw_ts = cf.metadata.attributes.get("settlement_timestamp")
            ts_utc = raw_ts if isinstance(raw_ts, datetime) else cf.metadata.calculated_at
            tb = assign_time_bucket(
                cf.effective_payment_date,
                gran,
                timestamp_utc=ts_utc,
                intraday_interval_minutes=intraday_interval_minutes,
                summer_start_month=summer_start_month,
                winter_start_month=winter_start_month,
                custom_buckets=custom_buckets,
            )
            key_pairs.append(("time_bucket", tb.bucket_id if tb is not None else "unbucketed"))

        key_tuple = tuple(key_pairs)
        if key_tuple not in grouped:
            grouped[key_tuple] = (tb, [])
        grouped[key_tuple][1].append(cf)

    buckets: list[AggregationBucket] = []
    for key_tuple in sorted(grouped.keys()):
        tb, group_cfs = grouped[key_tuple]
        totals = _rollup_by_currency(group_cfs, perspective_party=perspective_party)
        buckets.append(
            AggregationBucket(
                group_key=MappingProxyType(dict(key_tuple)),
                time_bucket=tb,
                totals_by_currency=MappingProxyType(totals),
                cashflows=tuple(group_cfs),
            )
        )

    return AggregationResult(
        dimensions=dims,
        time_granularity=gran,
        buckets=tuple(buckets),
        excluded_cashflow_ids=tuple(excluded),
    )


def aggregate_by_time_bucket(
    cashflows: Sequence[CashFlow],
    granularity: TimeBucketGranularity | str,
    *,
    perspective_party: PartyReference | str | None = None,
    intraday_interval_minutes: int = 60,
    summer_start_month: int = 4,
    winter_start_month: int = 10,
    custom_buckets: Sequence[CustomDateBucket] = (),
) -> AggregationResult:
    """Convenience wrapper grouping cashflows strictly by time bucket."""
    return aggregate_cashflows(
        cashflows,
        dimensions=(),
        time_granularity=granularity,
        perspective_party=perspective_party,
        intraday_interval_minutes=intraday_interval_minutes,
        summer_start_month=summer_start_month,
        winter_start_month=winter_start_month,
        custom_buckets=custom_buckets,
    )
