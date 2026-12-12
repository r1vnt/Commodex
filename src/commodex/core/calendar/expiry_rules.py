"""Public facade for explicit, product-specific contractual date rules."""

from .expiry.product_rules import (
    build_product_rule_template,
    list_product_rule_templates,
    product_rule_context,
)
from .expiry.rule_registry import (
    DEFAULT_EXPIRY_REGISTRY,
    ExpiryRegistrySnapshot,
    ExpiryRuleRegistry,
    registry_snapshot,
)
from .lifecycle.event_graphs import LifecycleGraph
from .lifecycle.types import (
    ContractAnchor,
    ContractDateRule,
    CutoffRule,
    EventReference,
    MissingLifecycleInput,
)


def register_expiry_rule(rule, *, registry=None):
    return (DEFAULT_EXPIRY_REGISTRY if registry is None else registry).register_rule(
        rule
    )


def get_expiry_rule(
    rule_id, *, on_date, registry=None, as_of=None, recorded_as_of=None, version=None
):
    return registry_snapshot(registry).get_rule(
        rule_id,
        on_date=on_date,
        as_of=as_of,
        recorded_as_of=recorded_as_of,
        version=version,
    )


def get_expiry_rule_as_of(rule_id, as_of, **kwargs):
    return get_expiry_rule(rule_id, as_of=as_of, **kwargs)


def list_expiry_rules(*, product_id=None, registry=None):
    return tuple(
        r
        for r in registry_snapshot(registry).rules
        if product_id is None or r.product_id == product_id
    )


def evaluate_contract_date_rule(rule, contract, **kwargs):
    graph = LifecycleGraph(contract, **kwargs)
    selected = graph.select_rule(
        graph.contract,
        EventReference(rule.event_type, occurrence_index=rule.occurrence_index),
    )
    if selected != rule:
        raise MissingLifecycleInput(
            "Requested rule is not the historically selected registered version."
        )
    return graph.resolve(
        graph.contract,
        EventReference(rule.event_type, occurrence_index=rule.occurrence_index),
    )


def evaluate_expiry_rule(rule, contract, **kwargs):
    return evaluate_contract_date_rule(rule, contract, **kwargs)


def explain_expiry_rule(rule, contract, **kwargs):
    return evaluate_expiry_rule(rule, contract, **kwargs)


def trace_expiry_calculation(rule, contract, **kwargs):
    return evaluate_expiry_rule(rule, contract, **kwargs).trace


def validate_expiry_rule(rule):
    if not isinstance(rule, ContractDateRule):
        raise TypeError("Expected ContractDateRule.")
    rule.__post_init__()
    return True


def validate_expiry_dependencies(contract, **kwargs):
    from .lifecycle.event_graphs import validate_lifecycle_graph

    return validate_lifecycle_graph(LifecycleGraph(contract, **kwargs))


def get_expiry_rule_coverage(*, product_id=None, registry=None):
    rules = list_expiry_rules(product_id=product_id, registry=registry)
    return {
        "rules": len(rules),
        "verified": sum(
            r.verification_status
            in ("independently_verified", "official_reference_verified")
            for r in rules
        ),
        "unverified": tuple(
            r.rule_id
            for r in rules
            if r.verification_status
            not in ("independently_verified", "official_reference_verified")
        ),
    }


def _calculator(event_type, precision):
    def calculate(contract, **kwargs):
        from .contract_dates import get_contract_lifecycle
        from .lifecycle.queries import event_value

        timezone = kwargs.pop("timezone", None)
        return event_value(
            get_contract_lifecycle(contract, **kwargs),
            event_type,
            precision=precision,
            timezone=timezone,
        )

    return calculate


calculate_last_trading_date = _calculator("LTD", "date")
calculate_expiration_timestamp = _calculator("EXP", "timestamp")
calculate_first_notice_date = _calculator("FND", "date")
calculate_last_notice_date = _calculator("LND", "date")
calculate_first_delivery_date = _calculator("FDD", "date")
calculate_last_delivery_date = _calculator("LDD", "date")
calculate_exercise_date = _calculator("EXD", "date")
calculate_final_settlement_date = _calculator("FSD", "date")


# Preserve the facade namespace as explicit public reexports.
__all__ = (
    "DEFAULT_EXPIRY_REGISTRY",
    "ContractAnchor",
    "ContractDateRule",
    "CutoffRule",
    "EventReference",
    "ExpiryRegistrySnapshot",
    "ExpiryRuleRegistry",
    "LifecycleGraph",
    "MissingLifecycleInput",
    "build_product_rule_template",
    "calculate_exercise_date",
    "calculate_expiration_timestamp",
    "calculate_final_settlement_date",
    "calculate_first_delivery_date",
    "calculate_first_notice_date",
    "calculate_last_delivery_date",
    "calculate_last_notice_date",
    "calculate_last_trading_date",
    "evaluate_contract_date_rule",
    "evaluate_expiry_rule",
    "explain_expiry_rule",
    "get_expiry_rule",
    "get_expiry_rule_as_of",
    "get_expiry_rule_coverage",
    "list_expiry_rules",
    "list_product_rule_templates",
    "product_rule_context",
    "register_expiry_rule",
    "registry_snapshot",
    "trace_expiry_calculation",
    "validate_expiry_dependencies",
    "validate_expiry_rule",
)
