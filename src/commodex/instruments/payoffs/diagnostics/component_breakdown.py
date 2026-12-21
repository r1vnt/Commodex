from .types import ComponentLine


def component_breakdown(result):
    return tuple(ComponentLine(c.leg_id or c.component_id, c.category.value, getattr(c, "amount", None),
                               c.currency, getattr(c, "quantity", None), c.unit) for c in result.components)
