"""Walk only active edges, resolving each version against a single snapshot."""

from datetime import date

from .._common import SpecificationContext, SpecificationReference
from .types import UnderlyingSchedule, UnderlyingSpecification
from .validation import validate_underlying


def validate_dependencies(product, registry, *, effective_date=None, as_of=None):
    """Validate one date, or all half-open validity segments of the product.

    Returns the resolved references in dependency-first order. Publication time is
    independent of business validity. No product identity filters flow to children.
    """
    from ..types import SpecificationSnapshot

    snapshot = registry if isinstance(registry, SpecificationSnapshot) else registry.snapshot()
    days = {effective_date} if effective_date is not None else {product.effective_period.start or date.min}
    if effective_date is None:
        def include(period):
            for day in (period.start, period.end):
                if day and product.effective_period.contains(day):
                    days.add(day)

        def boundaries(entry):
            include(entry.effective_period)
            for component in entry.components:
                boundaries(component)

        for item in (*snapshot.specifications, product):
            include(item.effective_period)
            if isinstance(item.underlying, UnderlyingSchedule):
                for entry in item.underlying.entries:
                    boundaries(entry)
            elif isinstance(item.underlying, UnderlyingSpecification):
                boundaries(item.underlying)

    ordered = {}
    for day in sorted(days):
        context = SpecificationContext(effective_date=day, as_of=as_of)
        if not product.is_effective(day, as_of=context.as_of):
            raise LookupError("Product unavailable on requested date")
        complete = set()
        visiting = set()
        resolved = {}

        def resolve(ref):
            if ref not in resolved:
                resolved[ref] = snapshot.resolve(ref, context=context).specification
            child = resolved[ref]
            visit(child)
            return child

        def visit(item):
            if item.reference in visiting:
                raise ValueError(f"Circular dependency at {item.reference} on {day}")
            if item.reference in complete:
                return
            visiting.add(item.reference)
            if isinstance(item.underlying, (UnderlyingSpecification, UnderlyingSchedule)):
                entry = item.underlying.at(day, as_of=context.as_of)
                validate_underlying(entry, expected=getattr(item.quotation, "price_unit", None),
                                    resolve=resolve)
            elif isinstance(item.underlying, SpecificationReference):
                validate_underlying(UnderlyingSpecification(item.underlying),
                                    expected=getattr(item.quotation, "price_unit", None),
                                    resolve=resolve)
            for ref in item.get_dependencies(effective_date=day, as_of=context.as_of):
                resolve(ref)
            visiting.remove(item.reference)
            complete.add(item.reference)
            if item is not product:
                ordered[item.reference] = None

        visit(product)
    return tuple(ordered)
