"""Reduce a cashflow set to one record per real payment, without netting.

Two separate jobs:

* :func:`latest_revisions` keeps only the newest cashflow of each revision chain
  (linked by :class:`~..metadata.RevisionLink`), so a report does not count an
  amended flow twice.
* :func:`consolidate_cashflows` merges cashflows that describe the *same*
  payment leg (same instrument, currency, direction, effective payment date,
  parties, type, obligation and status) into one cashflow. Opposite directions
  are never combined, because offsetting a payment against a receipt is netting,
  and netting needs an agreement (see :mod:`.payment_netting`).

Only definitive amounts (known or zero, with no outstanding inputs) are merged.
Everything else passes through untouched. Each merged cashflow records its
sources in ``metadata.attributes["consolidated_from"]``.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from types import MappingProxyType

from ..amounts import KnownAmount
from ..base import CashFlow
from ..exceptions import CashFlowValidationError
from ..identifiers import CashFlowId

__all__ = [
    "CONSOLIDATED_FROM",
    "ConsolidatedCashFlow",
    "ConsolidationResult",
    "consolidation_key",
    "consolidate_cashflows",
    "latest_revisions",
]

CONSOLIDATED_FROM = "consolidated_from"
"""Metadata attribute listing the source cashflow ids of a consolidated cashflow."""

ConsolidationKey = tuple[str, ...]


def latest_revisions(cashflows: Iterable[CashFlow]) -> tuple[CashFlow, ...]:
    """Drop every cashflow that a later revision in the set replaces.

    A cashflow is replaced when another cashflow names it as
    ``revision.prior_cashflow_id``, when it names a successor via
    ``revision.superseded_by_id`` that is present, or when a cashflow with the
    same id has a higher ``version``. Input order is kept for the survivors.
    """
    flows = list(cashflows)
    for cf in flows:
        if not isinstance(cf, CashFlow):
            raise TypeError(f"Expected CashFlow, got {type(cf).__name__}")
    ids = {cf.cashflow_id for cf in flows}
    top_version: dict[CashFlowId, int] = {}
    for cf in flows:
        top_version[cf.cashflow_id] = max(top_version.get(cf.cashflow_id, 0), cf.version)
    replaced: set[CashFlowId] = set()
    for cf in flows:
        rev = cf.metadata.revision
        if rev is None:
            continue
        if rev.prior_cashflow_id is not None and rev.prior_cashflow_id != cf.cashflow_id:
            replaced.add(rev.prior_cashflow_id)
        if rev.superseded_by_id is not None and rev.superseded_by_id in ids and rev.superseded_by_id != cf.cashflow_id:
            replaced.add(cf.cashflow_id)
    out = []
    seen: set[CashFlowId] = set()
    for cf in flows:
        if cf.cashflow_id in replaced or cf.version < top_version[cf.cashflow_id] or cf.cashflow_id in seen:
            continue
        seen.add(cf.cashflow_id)
        out.append(cf)
    return tuple(out)


def _party_key(party) -> str:
    if party is None:
        return ""
    return f"{party.party_id}|{party.account_id or ''}"


def consolidation_key(cf: CashFlow) -> ConsolidationKey:
    """The fields that must match for two cashflows to be the same payment leg."""
    pay = cf.effective_payment_date
    return (
        str(cf.instrument_id),
        str(cf.currency),
        cf.direction.value,
        pay.isoformat() if pay is not None else "",
        _party_key(cf.payer),
        _party_key(cf.receiver),
        str(getattr(cf.cashflow_type, "value", cf.cashflow_type)),
        str(cf.obligation_id or ""),
        cf.status.value,
    )


@dataclass(frozen=True, slots=True)
class ConsolidatedCashFlow:
    """One output cashflow and the inputs it replaces (itself, if not merged)."""

    cashflow: CashFlow
    sources: tuple[CashFlow, ...]

    @property
    def is_merged(self) -> bool:
        return len(self.sources) > 1

    @property
    def source_ids(self) -> tuple[CashFlowId, ...]:
        return tuple(cf.cashflow_id for cf in self.sources)


@dataclass(frozen=True, slots=True)
class ConsolidationResult:
    records: tuple[ConsolidatedCashFlow, ...]

    @property
    def cashflows(self) -> tuple[CashFlow, ...]:
        return tuple(r.cashflow for r in self.records)

    @property
    def merged_count(self) -> int:
        return sum(1 for r in self.records if r.is_merged)


def _default_id(sources: Sequence[CashFlow]) -> CashFlowId:
    digest = hashlib.sha256("|".join(sorted(str(cf.cashflow_id) for cf in sources)).encode()).hexdigest()[:12]
    return CashFlowId(f"CONS-{digest}")


def _merge(sources: Sequence[CashFlow], new_id: CashFlowId) -> CashFlow:
    first = sources[0]
    total = sum((cf.amount.value for cf in sources), Decimal("0"))
    attrs = dict(first.metadata.attributes)
    attrs[CONSOLIDATED_FROM] = tuple(str(cf.cashflow_id) for cf in sources)
    tags = frozenset().union(*(cf.metadata.tags for cf in sources))
    component_ids = [c.component_id for cf in sources for c in cf.components]
    components = (
        tuple(c for cf in sources for c in cf.components)
        if len(component_ids) == len(set(component_ids)) else ()
    )
    return replace(
        first,
        cashflow_id=new_id,
        amount=KnownAmount(value=total, currency=first.currency),
        components=components,
        metadata=replace(first.metadata, attributes=MappingProxyType(attrs), tags=tags, revision=None),
        version=1,
    )


def consolidate_cashflows(
    cashflows: Iterable[CashFlow],
    *,
    key: Callable[[CashFlow], ConsolidationKey] = consolidation_key,
    id_factory: Callable[[Sequence[CashFlow]], CashFlowId | str] = _default_id,
    latest_only: bool = True,
) -> ConsolidationResult:
    """Merge definitive cashflows with the same consolidation key.

    ``latest_only`` first drops replaced revisions, so a superseded amount is
    never added to its replacement. Records keep the order of each group's first
    member. Components are carried over when their ids stay unique, and dropped
    otherwise (sources remain available on the record).
    """
    flows = list(latest_revisions(cashflows) if latest_only else cashflows)
    order: list[ConsolidationKey | int] = []
    groups: dict[ConsolidationKey, list[CashFlow]] = {}
    passthrough: dict[int, CashFlow] = {}
    for i, cf in enumerate(flows):
        if not isinstance(cf, CashFlow):
            raise TypeError(f"Expected CashFlow, got {type(cf).__name__}")
        if not cf.amount.is_definitive:
            order.append(i)
            passthrough[i] = cf
            continue
        k = key(cf)
        if k not in groups:
            groups[k] = []
            order.append(k)
        groups[k].append(cf)

    records = []
    for item in order:
        if isinstance(item, int):
            cf = passthrough[item]
            records.append(ConsolidatedCashFlow(cf, (cf,)))
            continue
        members = groups[item]
        if len(members) == 1:
            records.append(ConsolidatedCashFlow(members[0], tuple(members)))
            continue
        if len({cf.currency for cf in members}) > 1 or len({cf.direction for cf in members}) > 1:
            raise CashFlowValidationError(
                "Consolidation key must separate currencies and directions",
                cashflow_id=members[0].cashflow_id,
            )
        new_id = CashFlowId(str(id_factory(members)))
        records.append(ConsolidatedCashFlow(_merge(members, new_id), tuple(members)))
    return ConsolidationResult(tuple(records))
