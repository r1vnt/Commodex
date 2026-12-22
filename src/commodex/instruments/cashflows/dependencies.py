"""Which cashflows depend on which, and the order to resolve them in.

Dependencies come from three places:

* **Revisions:** a revised cashflow depends on the one it replaces
  (:class:`~.metadata.RevisionLink`).
* **Inputs:** an amount whose ``provenance.input_references`` names another
  cashflow in the set depends on it, e.g. a final settlement that nets a prepayment.
* **Declared:** edges a generator states directly.

:class:`CashFlowDependencyGraph` answers ordering and impact questions
(what must resolve first, what changes if this flow is amended). Ordering
reuses :func:`~.resolution.topological_resolution_order`, and
:meth:`CashFlowDependencyGraph.to_resolution_dependencies` gives the mapping
that :func:`~.resolution.resolve_cashflow_dependencies` takes.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType

from .base import CashFlow
from .exceptions import CircularCashFlowDependencyError, DuplicateCashFlowError
from .identifiers import CashFlowId
from .resolution import topological_resolution_order

__all__ = [
    "CashFlowDependency",
    "CashFlowDependencyGraph",
    "CashFlowDependencyKind",
    "build_dependency_graph",
    "revision_chains",
]


class CashFlowDependencyKind(StrEnum):
    REVISION = "revision"
    INPUT = "input"
    DECLARED = "declared"


@dataclass(frozen=True, slots=True)
class CashFlowDependency:
    """``dependent`` needs ``prerequisite`` first."""

    dependent_id: CashFlowId
    prerequisite_id: CashFlowId
    kind: CashFlowDependencyKind = CashFlowDependencyKind.DECLARED

    def __post_init__(self) -> None:
        object.__setattr__(self, "dependent_id", CashFlowId(str(self.dependent_id)))
        object.__setattr__(self, "prerequisite_id", CashFlowId(str(self.prerequisite_id)))
        object.__setattr__(self, "kind", CashFlowDependencyKind(self.kind))
        if self.dependent_id == self.prerequisite_id:
            raise CircularCashFlowDependencyError(
                f"Cashflow {self.dependent_id!s} cannot depend on itself", cashflow_id=self.dependent_id,
            )


@dataclass(frozen=True)
class CashFlowDependencyGraph:
    """Dependency edges over a fixed set of cashflow ids.

    ``external`` holds edges whose prerequisite is outside the set: inputs that
    must come from elsewhere before the dependent can resolve.
    """

    cashflow_ids: tuple[CashFlowId, ...]
    edges: tuple[CashFlowDependency, ...]
    external: tuple[CashFlowDependency, ...] = ()
    _prereqs: Mapping[CashFlowId, tuple[CashFlowId, ...]] = field(init=False, repr=False, compare=False)
    _dependents: Mapping[CashFlowId, tuple[CashFlowId, ...]] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        ids = set(self.cashflow_ids)
        pre: dict[CashFlowId, list[CashFlowId]] = {cid: [] for cid in self.cashflow_ids}
        dep: dict[CashFlowId, list[CashFlowId]] = {cid: [] for cid in self.cashflow_ids}
        for e in self.edges:
            if e.dependent_id not in ids or e.prerequisite_id not in ids:
                raise ValueError(f"Edge {e.dependent_id!s} -> {e.prerequisite_id!s} leaves the cashflow set")
            if e.prerequisite_id not in pre[e.dependent_id]:
                pre[e.dependent_id].append(e.prerequisite_id)
                dep[e.prerequisite_id].append(e.dependent_id)
        object.__setattr__(self, "_prereqs", MappingProxyType({k: tuple(v) for k, v in pre.items()}))
        object.__setattr__(self, "_dependents", MappingProxyType({k: tuple(v) for k, v in dep.items()}))

    def _known(self, cid: CashFlowId | str) -> CashFlowId:
        key = CashFlowId(str(cid))
        if key not in self._prereqs:
            raise KeyError(f"Unknown cashflow {key!s}")
        return key

    def prerequisites(self, cashflow_id: CashFlowId | str) -> tuple[CashFlowId, ...]:
        """Direct prerequisites inside the set."""
        return self._prereqs[self._known(cashflow_id)]

    def dependents(self, cashflow_id: CashFlowId | str) -> tuple[CashFlowId, ...]:
        """Cashflows that directly depend on this one."""
        return self._dependents[self._known(cashflow_id)]

    @property
    def roots(self) -> tuple[CashFlowId, ...]:
        """Cashflows with no prerequisite inside the set."""
        return tuple(cid for cid in self.cashflow_ids if not self._prereqs[cid])

    def order(self) -> tuple[CashFlowId, ...]:
        """Prerequisites before dependents, deterministic. Raises on a cycle."""
        return topological_resolution_order(self.cashflow_ids, self._prereqs)

    def affected_by(self, changed: Iterable[CashFlowId | str]) -> tuple[CashFlowId, ...]:
        """Every cashflow downstream of ``changed`` (transitively), in resolution order.

        Use after an amendment to find what must be recalculated. The changed
        ids themselves are not included.
        """
        start = {self._known(c) for c in changed}
        seen: set[CashFlowId] = set()
        stack = list(start)
        while stack:
            for d in self._dependents[stack.pop()]:
                if d not in seen:
                    seen.add(d)
                    stack.append(d)
        seen -= start
        return tuple(cid for cid in self.order() if cid in seen)

    def to_resolution_dependencies(self) -> Mapping[CashFlowId, tuple[CashFlowId, ...]]:
        """The ``dependencies`` argument for :func:`resolve_cashflow_dependencies`."""
        return MappingProxyType({k: v for k, v in self._prereqs.items() if v})


def build_dependency_graph(
    cashflows: Iterable[CashFlow],
    *,
    declared: Iterable[CashFlowDependency] = (),
    include_revisions: bool = True,
    include_inputs: bool = True,
) -> CashFlowDependencyGraph:
    """Build the graph from revision links, provenance input references and declared edges.

    Cashflow ids must be unique. An input reference that does not name a
    cashflow in the set is ignored, since references also name fixings and other
    market inputs. Revision or declared links to cashflows outside the set go to
    ``external``. The graph is checked for cycles before it is returned.
    """
    flows = list(cashflows)
    ids: list[CashFlowId] = []
    for cf in flows:
        if not isinstance(cf, CashFlow):
            raise TypeError(f"Expected CashFlow, got {type(cf).__name__}")
        if cf.cashflow_id in ids:
            raise DuplicateCashFlowError(f"Duplicate cashflow id {cf.cashflow_id!s}", cashflow_id=cf.cashflow_id)
        ids.append(cf.cashflow_id)
    id_set = set(ids)

    candidates: list[CashFlowDependency] = []
    for cf in flows:
        rev = cf.metadata.revision
        if include_revisions and rev is not None:
            if rev.prior_cashflow_id is not None and rev.prior_cashflow_id != cf.cashflow_id:
                candidates.append(CashFlowDependency(cf.cashflow_id, rev.prior_cashflow_id, CashFlowDependencyKind.REVISION))
            if rev.superseded_by_id is not None and rev.superseded_by_id != cf.cashflow_id:
                candidates.append(CashFlowDependency(rev.superseded_by_id, cf.cashflow_id, CashFlowDependencyKind.REVISION))
        prov = cf.amount.provenance
        if include_inputs and prov is not None:
            for ref in prov.input_references:
                if ref in id_set and ref != cf.cashflow_id:
                    candidates.append(CashFlowDependency(cf.cashflow_id, ref, CashFlowDependencyKind.INPUT))
    candidates.extend(declared)

    edges: list[CashFlowDependency] = []
    external: list[CashFlowDependency] = []
    seen: set[tuple[CashFlowId, CashFlowId]] = set()
    for e in candidates:
        if not isinstance(e, CashFlowDependency):
            raise TypeError(f"Expected CashFlowDependency, got {type(e).__name__}")
        pair = (e.dependent_id, e.prerequisite_id)
        if pair in seen:
            continue
        seen.add(pair)
        if e.dependent_id in id_set and e.prerequisite_id in id_set:
            edges.append(e)
        elif e.dependent_id in id_set or e.prerequisite_id in id_set:
            external.append(e)
    graph = CashFlowDependencyGraph(tuple(ids), tuple(edges), tuple(external))
    graph.order()
    return graph


def revision_chains(cashflows: Iterable[CashFlow]) -> tuple[tuple[CashFlow, ...], ...]:
    """Revision chains, oldest first, ordered by the id of each chain's first cashflow.

    A cashflow with no revision links forms a chain of one. A chain that
    branches (two revisions of one cashflow) raises, since only one revision can
    be current.
    """
    flows = list(cashflows)
    graph = build_dependency_graph(flows, include_inputs=False)
    by_id = {cf.cashflow_id: cf for cf in flows}
    nxt: dict[CashFlowId, CashFlowId] = {}
    has_prev: set[CashFlowId] = set()
    for e in graph.edges:
        if e.prerequisite_id in nxt and nxt[e.prerequisite_id] != e.dependent_id:
            raise CircularCashFlowDependencyError(
                f"Cashflow {e.prerequisite_id!s} has more than one revision", cashflow_id=e.prerequisite_id,
            )
        nxt[e.prerequisite_id] = e.dependent_id
        has_prev.add(e.dependent_id)
    chains = []
    for cid in sorted((c for c in graph.cashflow_ids if c not in has_prev), key=str):
        chain = [by_id[cid]]
        while chain[-1].cashflow_id in nxt:
            chain.append(by_id[nxt[chain[-1].cashflow_id]])
        chains.append(tuple(chain))
    return tuple(chains)
