"""Group cashflows by aggregation dimensions without summing them.

:func:`~.aggregator.aggregate_cashflows` groups *and* totals. These helpers
stop at grouping, so callers can run any per-group logic (netting,
consolidation, reporting) over the original records. Keys use
:func:`~.aggregator.extract_dimension_value`, so a group key here equals the
key of the matching :class:`~.aggregator.AggregationBucket`.

Groups and the cashflows inside them keep a deterministic order: keys are
sorted, and cashflows keep their input order.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from types import MappingProxyType

from ..base import CashFlow
from ..exceptions import DuplicateCashFlowError
from ..identifiers import CashFlowId
from ..references import PartyReference
from .aggregator import _INACTIVE_STATUSES, extract_dimension_value
from .enums import AggregationDimension

__all__ = [
    "group_by_counterparty_pair",
    "group_cashflows",
    "index_by_id",
    "partition_cashflows",
]

GroupKey = tuple[str, ...]


def _materialise(cashflows: Iterable[CashFlow], *, exclude_inactive: bool) -> list[CashFlow]:
    out: list[CashFlow] = []
    for cf in cashflows:
        if not isinstance(cf, CashFlow):
            raise TypeError(f"Expected CashFlow, got {type(cf).__name__}")
        if exclude_inactive and cf.status in _INACTIVE_STATUSES:
            continue
        out.append(cf)
    return out


def _freeze(groups: dict[GroupKey, list[CashFlow]]) -> Mapping[GroupKey, tuple[CashFlow, ...]]:
    return MappingProxyType({k: tuple(groups[k]) for k in sorted(groups)})


def group_cashflows(
    cashflows: Iterable[CashFlow],
    *dimensions: AggregationDimension | str,
    key: Callable[[CashFlow], str] | None = None,
    perspective_party: PartyReference | str | None = None,
    exclude_inactive: bool = False,
) -> Mapping[GroupKey, tuple[CashFlow, ...]]:
    """Group by one or more dimensions, an extra custom ``key``, or both.

    Each group key holds one string per dimension, followed by ``key(cf)`` when
    ``key`` is given. With no dimensions and no key, everything goes into one
    group under the empty key ``()``.
    """
    dims = tuple(d if isinstance(d, AggregationDimension) else AggregationDimension(str(d)) for d in dimensions)
    groups: dict[GroupKey, list[CashFlow]] = {}
    for cf in _materialise(cashflows, exclude_inactive=exclude_inactive):
        parts = tuple(extract_dimension_value(cf, d, perspective_party=perspective_party) for d in dims)
        if key is not None:
            value = key(cf)
            if not isinstance(value, str):
                raise TypeError(f"key must return str, got {type(value).__name__}")
            parts += (value,)
        groups.setdefault(parts, []).append(cf)
    return _freeze(groups)


def partition_cashflows(
    cashflows: Iterable[CashFlow],
    predicate: Callable[[CashFlow], bool],
) -> tuple[tuple[CashFlow, ...], tuple[CashFlow, ...]]:
    """Split into ``(matching, rest)``, keeping input order in both."""
    yes: list[CashFlow] = []
    no: list[CashFlow] = []
    for cf in _materialise(cashflows, exclude_inactive=False):
        (yes if predicate(cf) else no).append(cf)
    return tuple(yes), tuple(no)


def group_by_counterparty_pair(
    cashflows: Iterable[CashFlow],
    *,
    exclude_inactive: bool = False,
) -> Mapping[tuple[str, str], tuple[CashFlow, ...]]:
    """Group by the unordered pair of payer and receiver ids.

    Flows A→B and B→A land in the same group, keyed ``(min, max)`` by party id,
    which is the natural unit for bilateral netting review. A missing party
    shows as ``"unknown"``. Grouping never implies a right to net; that needs an
    explicit :class:`~.netting.NettingAgreementRule`.
    """
    groups: dict[tuple[str, str], list[CashFlow]] = {}
    for cf in _materialise(cashflows, exclude_inactive=exclude_inactive):
        a = cf.payer.party_id if cf.payer is not None else "unknown"
        b = cf.receiver.party_id if cf.receiver is not None else "unknown"
        groups.setdefault((min(a, b), max(a, b)), []).append(cf)
    return MappingProxyType({k: tuple(groups[k]) for k in sorted(groups)})


def index_by_id(cashflows: Iterable[CashFlow]) -> Mapping[CashFlowId, CashFlow]:
    """Index by ``cashflow_id``. Raises :class:`DuplicateCashFlowError` on a repeated id."""
    out: dict[CashFlowId, CashFlow] = {}
    for cf in _materialise(cashflows, exclude_inactive=False):
        if cf.cashflow_id in out:
            raise DuplicateCashFlowError(
                f"Duplicate cashflow id {cf.cashflow_id!s}", cashflow_id=cf.cashflow_id,
            )
        out[cf.cashflow_id] = cf
    return MappingProxyType(out)
