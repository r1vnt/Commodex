"""Use registry resolution for both point-in-time definitions and trusted code revisions."""
from dataclasses import replace
from .exceptions import PayoffVersionError
from .protocols import PayoffResolutionContext
from .registry import DEFAULT_PAYOFF_REGISTRY
from .resolution import resolve_payoff_implementation


def revise_payoff(definition, *, version, **changes):
    if version.strip() == definition.version or "payoff_id" in changes:
        raise PayoffVersionError("Revision requires the same identity and a new version")
    return replace(definition, version=version, **changes)


def list_payoff_versions(payoff_id, *, registry=DEFAULT_PAYOFF_REGISTRY):
    return tuple(sorted(r.version for r in registry.get_records(payoff_id)))


def resolve_payoff_version(payoff_id, *, registry=DEFAULT_PAYOFF_REGISTRY, **criteria):
    return registry.get_payoff(payoff_id, context=PayoffResolutionContext(**criteria))


def resolve_implementation_version(reference, *, registry=DEFAULT_PAYOFF_REGISTRY, **criteria):
    if not registry.is_implementation_allowlisted(reference.implementation_id):
        raise PayoffVersionError("Unknown implementation")
    context = PayoffResolutionContext(version=reference.version, **criteria)
    return resolve_payoff_implementation(reference.implementation_id, context=context, registry=registry).entry
