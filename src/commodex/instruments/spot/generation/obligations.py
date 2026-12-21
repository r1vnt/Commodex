"""Project existing delivery and monetary obligations without creating new claims."""


def generate_obligations(result):
    """Delivery includes its contractual title terms or registry/warehouse entitlement."""
    return result.obligations
