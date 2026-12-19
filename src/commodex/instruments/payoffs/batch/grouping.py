from collections import defaultdict


def group_requests(requests, *, key=lambda request: type(request.payoff)):
    """Group a finite chunk, retaining original positions for deterministic assembly."""
    groups = defaultdict(list)
    for index, request in enumerate(requests):
        groups[key(request)].append((index, request))
    return {k: tuple(v) for k, v in groups.items()}
