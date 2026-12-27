"""What a swap depends on: Base's graph, plus the swap's own contractual dependencies.

``swap_dependencies`` and ``swap_dependency_graph`` use the shared graph
expansion, provider resolution and cycle detection of
:mod:`..base.dependencies` through the swap's Base instrument.
``contractual_dependencies`` lists what the terms themselves rely on, each
once and in a stable order: the specification, the product, every benchmark
a leg or formula observes, FX conversions, calendars, conventions, the master
agreement and the clearing house. Pinned futures contracts are supplied at
resolution (:class:`.resolution.SwapResolutionInputs`), so they are not
part of the contract's dependencies.
"""

from __future__ import annotations

from ..base.dependencies import build_dependency_graph, get_direct_dependencies
from ..base.enums import DependencyType
from ..base.types import InstrumentDependency

__all__ = ["contractual_dependencies", "swap_dependencies", "swap_dependency_graph"]


def swap_dependencies(instrument):
    return get_direct_dependencies(instrument.base_instrument)


def swap_dependency_graph(instrument, **options):
    return build_dependency_graph(instrument.base_instrument, **options)


def _id(reference) -> str | None:
    for name in ("calendar_id", "convention_id", "agreement_id", "specification_id", "party_id"):
        value = getattr(reference, name, None)
        if value is not None:
            return str(value)
    return None


def contractual_dependencies(instrument) -> tuple[InstrumentDependency, ...]:
    found: dict[str, InstrumentDependency] = {}

    def add(kind: DependencyType, target, description: str, *, version=None, required: bool = True) -> None:
        if target is None:
            return
        key = f"{kind.value}:{target}"
        if key not in found:
            found[key] = InstrumentDependency(dependency_id=key, dependency_type=kind.value, target_id=str(target),
                                              version=None if version is None else str(version), required=required,
                                              description=description)

    spec = instrument.specification
    add(DependencyType.SPECIFICATION, _id(spec), "the swap's specification", version=getattr(spec, "version", None))
    if instrument.product_id is not None:
        add(DependencyType.SPECIFICATION, instrument.product_id, "the swap product template")
    for leg in instrument.legs:
        rule = leg.price_rule
        benchmarks = list(rule.benchmarks)
        if rule.formula is not None:
            benchmarks += [c.benchmark for c in rule.formula.components]
        for benchmark in benchmarks:
            add(DependencyType.BENCHMARK, benchmark.benchmark_id, f"observed by leg {leg.leg_id}")
    for fx in instrument.settlement_terms.fx:
        add(DependencyType.FX, f"{fx.base}/{fx.quote}", f"{fx.kind.value} conversion"
            + (f" from {fx.fixing_source}" if fx.fixing_source else ""), required=fx.fixed_rate is None)
    conventions = instrument.conventions
    for name in ("calculation_calendar", "payment_calendar", "fixing_calendar"):
        add(DependencyType.CALENDAR, _id(getattr(conventions, name)), name.replace("_", " "))
    for reference in (*conventions.references, instrument.settlement_terms.convention_reference):
        add(DependencyType.CONVENTION, _id(reference), "a convention the swap follows")
    if conventions.agreement is not None:
        add(DependencyType.CONVENTION, _id(conventions.agreement), "the master agreement")
    if conventions.clearing_house is not None:
        add(DependencyType.INSTRUMENT, _id(conventions.clearing_house), "the clearing house facing both parties")
    return tuple(found.values())
