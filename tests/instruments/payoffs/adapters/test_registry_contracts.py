from datetime import date, datetime, timezone
from decimal import Decimal
import json

import pytest

from commodex.core.conventions.types import EffectivePeriod
from commodex.instruments.payoffs.adapters import (
    CustomPayoffAdapter, InMemoryPayoffAdapter, JsonPayoffAdapter, MappingPayoffAdapter,
    SnapshotPayoffAdapter, deserialise_payoff_definition_json, serialise_payoff_definition_json,
)
from commodex.instruments.payoffs.evaluation import PayoffEvaluator
from commodex.instruments.payoffs.exceptions import (
    AmbiguousPayoffResolutionError, PayoffNotFoundError, PayoffProviderError,
    PayoffRegistrationError, UntrustedImplementationError,
)
from commodex.instruments.payoffs.expressions.functions import RegisteredFunction
from commodex.instruments.payoffs.expressions.variables import ContractParameter
from commodex.instruments.payoffs.protocols import PayoffResolutionContext as Context
from commodex.instruments.payoffs.registry import PayoffRegistry
from commodex.instruments.payoffs.resolution import resolve_payoff_definition, resolve_payoff_implementation
from commodex.instruments.payoffs.types import PayoffDefinition, PayoffExpression


def definition(pid="gas", **kwargs):
    return PayoffDefinition(payoff_id=pid, payoff_type="custom", **kwargs)


def test_batch_rollback_and_alias_conflict():
    reg = PayoffRegistry()
    reg.register_payoff(definition())
    with pytest.raises(PayoffRegistrationError):
        reg.register_payoffs([definition("oil"), definition()])
    assert reg.list_payoffs() == ("gas",)
    reg.register_payoff_alias("NG", "gas")
    with pytest.raises(PayoffRegistrationError):
        reg.register_payoff(definition("NG"))
    with pytest.raises(PayoffRegistrationError):
        reg.register_payoff_alias("gas", "other")


def test_pinned_definition_and_provider_filters():
    reg = PayoffRegistry()
    period = EffectivePeriod(start=date(2027, 1, 1))
    reg.register_payoff(definition(effective_period=period))
    with pytest.raises(PayoffNotFoundError):
        reg.get_payoff("gas", version="1.0", effective_date=date(2026, 12, 31))
    memory = InMemoryPayoffAdapter()
    memory.add(definition(version="2"), specification_references=("A",))
    reg.register_provider(memory)
    ctx = Context(provider_id="memory", required_capabilities={"versioned"}, specification_reference="A")
    assert reg.get_payoff("gas", context=ctx).version == "2"
    with pytest.raises(AmbiguousPayoffResolutionError):
        reg.get_payoff("gas")
    with pytest.raises(PayoffNotFoundError):
        reg.get_payoff("gas", context=Context(required_capabilities={"absent"}))
    snap = SnapshotPayoffAdapter(reg.create_snapshot())
    memory.add(definition("new"))
    with pytest.raises(PayoffNotFoundError):
        snap.get_payoff_definition("new")


def test_provider_search_by_type_and_sanity_checks():
    reg = PayoffRegistry()
    reg.register_provider(CustomPayoffAdapter(provider_id="desk", lister=lambda: ["gas"],
                                               resolver=lambda pid, ctx: definition()))
    assert resolve_payoff_definition(Context(payoff_type="custom"), registry=reg).provider_id == "desk"
    with pytest.raises(PayoffProviderError):
        reg.get_payoff("oil")
    with pytest.raises(PayoffNotFoundError):
        reg.get_payoff("gas", version="missing")
    with pytest.raises(PayoffNotFoundError):
        reg.get_payoff("gas", context=Context(allow_custom_definitions=False))


def test_trusted_version_selection_and_snapshot():
    reg = PayoffRegistry()
    published = datetime(2027, 1, 1, tzinfo=timezone.utc)
    for version in ("1", "2"):
        reg.register_implementation("desk", "custom", lambda: None, version=version,
                                    published_at=published, parameter_constraints={"unit": "kg"})
    reg.restore_snapshot(reg.create_snapshot())
    with pytest.raises(AmbiguousPayoffResolutionError):
        resolve_payoff_implementation("desk", registry=reg, context=Context(contractual_parameters={"unit": "kg"}))
    for ctx in (Context(version="1"), Context(knowledge_time=published.replace(year=2026),
                                             contractual_parameters={"unit": "kg"})):
        with pytest.raises(PayoffNotFoundError):
            resolve_payoff_implementation("desk", context=ctx, registry=reg)
    ctx = Context(version="2", contractual_parameters={"unit": "kg"})
    assert resolve_payoff_implementation("desk", context=ctx, registry=reg).version == "2"


@pytest.mark.parametrize("payload", [
    {"implementation_id": "unknown"},
    {"parameters": {"layers": [[{"script": "unsafe"}]]}},
    {"parameters": {"items": [lambda: None]}},
])
def test_external_payload_denies_untrusted_content(payload):
    with pytest.raises(UntrustedImplementationError):
        MappingPayoffAdapter({"gas": payload})


def test_registry_function_evaluation_after_restore():
    reg = PayoffRegistry()
    reg.register_expression_function("desk_identity", lambda x: x, min_args=1, max_args=1)
    expr = PayoffExpression(expression_id="f", version="2",
                            root=RegisteredFunction("desk_identity", ContractParameter("rate")))
    d = definition(expression=expr, parameters={"rate": Decimal("0.1234567890123456789")}, currency="USD")
    loaded = deserialise_payoff_definition_json(serialise_payoff_definition_json(d))
    assert loaded == d
    reg.register_payoff(loaded)
    restored = PayoffRegistry()
    restored.restore_snapshot(reg.create_snapshot())
    assert restored.function_registry.get("desk_identity").min_args == 1
    result = PayoffEvaluator(registry=restored).evaluate(restored.get_payoff("gas"), {})
    assert result.result.components[0].amount == d.parameters["rate"]


def test_json_versions_no_silent_overwrite():
    entries = [{"payoff_id": "gas", "version": "1", "effective_period": {"end": "2027-01-01"}},
               {"payoff_id": "gas", "version": "2", "effective_period": {"start": "2027-01-01"}}]
    adapter = JsonPayoffAdapter.from_json_str(json.dumps(entries))
    assert adapter.get_payoff_definition("gas", context=Context(effective_date=date(2026, 1, 1))).version == "1"
    with pytest.raises(PayoffRegistrationError):
        JsonPayoffAdapter.from_json_str(json.dumps(entries * 2))


def test_bind_external_configuration_without_selecting_backend():
    reg = PayoffRegistry()
    provider = MappingPayoffAdapter(
        {"gas": {"implementation_id": "desk", "version": "contract-3", "parameters": {"region": "A"}}},
        allowlisted_implementations=("desk",),
    )
    reg.register_provider(provider)
    ctx = Context(payoff_id="gas", version="contract-3", required_capabilities={"mapping"})
    with pytest.raises(UntrustedImplementationError):
        reg.resolve_implementation(ctx)
    entry = reg.register_implementation("desk", "custom", lambda x: x * 2, version="math-1",
                                        parameter_constraints={"region": "A"})
    reg.register_evaluator("alternative", lambda x: x)
    bound = reg.resolve_implementation(ctx, implementation_version="math-1")
    assert bound is entry
    assert bound.implementation(Decimal(2)) == 4
    assert reg.get_payoff("gas").version == "contract-3"
