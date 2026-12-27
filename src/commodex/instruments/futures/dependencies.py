"""What a listed futures contract depends on: Base's graph, plus the contract's own dependencies.

``future_dependencies`` and ``future_dependency_graph`` use the shared
graph expansion, provider resolution and cycle detection of
:mod:`..base.dependencies` through the contract's Base instrument.
``contractual_dependencies`` lists what the terms rely on, once each and in
a stable order: the specification version, the product, the final price
observable, any pinned contract a variant settles against (never a chain
position), and the settlement calendar and conventions.
"""

from __future__ import annotations

from ..base.dependencies import build_dependency_graph, get_direct_dependencies
from ..base.enums import DependencyType
from ..base.types import InstrumentDependency

__all__ = ["contractual_dependencies", "future_dependencies", "future_dependency_graph"]


def future_dependencies(instrument):
    return get_direct_dependencies(instrument.as_base_instrument())


def future_dependency_graph(instrument, **options):
    return build_dependency_graph(instrument.as_base_instrument(), **options)


def _id(reference) -> str | None:
    for name in ("calendar_id", "convention_id", "specification_id"):
        value = getattr(reference, name, None)
        if value is not None:
            return str(value)
    return None


def _pinned(variant):
    from ..observables.fixings.pinned import PinnedFuturesReference

    for name in getattr(type(variant), "__dataclass_fields__", {}):
        value = getattr(variant, name, None)
        if isinstance(value, PinnedFuturesReference):
            yield name, value


def contractual_dependencies(instrument) -> tuple[InstrumentDependency, ...]:
    found: dict[str, InstrumentDependency] = {}

    def add(kind: DependencyType, target, description: str, *, version=None) -> None:
        if target is None:
            return
        key = f"{kind.value}:{target}"
        if key not in found:
            found[key] = InstrumentDependency(dependency_id=key, dependency_type=kind.value, target_id=str(target),
                                              version=None if version is None else str(version),
                                              description=description)

    spec = instrument.specification
    add(DependencyType.SPECIFICATION, _id(spec), "the product specification in force for this maturity",
        version=getattr(spec, "version", None))
    add(DependencyType.SPECIFICATION, instrument.product_id, "the exchange product")
    final = instrument.settlement_terms.final_price
    add(DependencyType.OBSERVATION, final.observable_id, f"the final price ({final.source.value})")
    for variant in instrument.variants:
        for name, pin in _pinned(variant):
            add(DependencyType.UNDERLYING, pin.instrument_id,
                f"{name}: the {pin.price.value.replace('_', ' ')} of {pin.product_id} {pin.maturity}")
    terms = instrument.settlement_terms
    add(DependencyType.CALENDAR, _id(terms.calendar_reference), "the settlement calendar")
    add(DependencyType.CALENDAR, _id(instrument.conventions.settlement_calendar), "the clearing settlement calendar")
    for reference in (terms.convention_reference, *instrument.conventions.references):
        add(DependencyType.CONVENTION, _id(reference), "a convention the contract follows")
    return tuple(found.values())
