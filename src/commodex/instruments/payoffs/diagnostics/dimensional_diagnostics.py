def dimensional_diagnostics(result):
    """Report separate denominations without implicit FX or cross-unit addition."""
    return tuple(dict.fromkeys((c.currency, c.unit) for c in result.components))
