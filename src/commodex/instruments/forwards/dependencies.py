"""Use Base's graph expansion, provider resolution and cycle detection."""

from ..base.dependencies import build_dependency_graph, get_direct_dependencies
from ..base.types import InstrumentDependency


def forward_dependencies(instrument):
    return get_direct_dependencies(instrument.as_base_instrument())


def forward_dependency_graph(instrument, **options):
    return build_dependency_graph(instrument.as_base_instrument(), **options)


def contractual_dependencies(instrument):
    deps = list(instrument.dependencies)
    formula = instrument.pricing_terms.formula_reference
    if formula:
        deps.append(InstrumentDependency(dependency_id=f"formula:{formula}", dependency_type="payoff", target_id=formula))
    return tuple(deps)
