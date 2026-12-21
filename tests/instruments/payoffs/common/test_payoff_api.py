from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal as D
from importlib.resources import files
import json

import pytest

from commodex.instruments.payoffs import (
    PayoffContext, PayoffEngine, PayoffResult, PayoffDefinition, VanillaPayoff, LinearCombination, WeightedObservable,
)
from commodex.instruments.payoffs.adapters import JsonPayoffAdapter
from commodex.instruments.payoffs.averaging import AsianCallPayoff
from commodex.instruments.payoffs.diagnostics import build_audit_report, render_audit_report
from commodex.instruments.payoffs.exceptions import PayoffSerialisationError, PayoffValidationError
from commodex.instruments.payoffs.fingerprinting import (
    fingerprint_definition, fingerprint_result, fingerprint_context, fingerprint_dependencies, fingerprint_state,
)
from commodex.instruments.payoffs.normalisation import normalise_payoff
from commodex.instruments.payoffs.serialisation import to_bytes, from_bytes, from_dict, to_dict
from commodex.instruments.payoffs.types import PayoffState
from commodex.instruments.payoffs.validation import validate_payoff
from commodex.instruments.payoffs.evaluation.types import EvaluationOptions
from commodex.instruments.observables.snapshots.snapshot import ObservationSnapshot
from commodex.instruments.observables.snapshots.types import SnapshotObservationEntry

ROOT = files("commodex.instruments.payoffs").joinpath("reference_data")
T = datetime(2027, 1, 1, tzinfo=timezone.utc)


def test_declarative_fixture():
    adapter = JsonPayoffAdapter.from_json_str(ROOT.joinpath("examples/asian.json").read_text())
    p = adapter.get_payoff_definition("EXAMPLE.CRUDE.ASIAN.CALL")
    assert p.metadata.source_type == "synthetic"
    assert p.parameters["averaging"]["revision_policy"] == "final_only"
    normal = normalise_payoff(p)
    assert validate_payoff(normal).is_valid
    assert from_bytes(to_bytes(normal)) == normal
    assert p.parameters["strike"]["amount"] == "75.00"
    with pytest.raises(PayoffValidationError) as exc:
        validate_payoff(replace(p, parameters={**p.parameters, "quantity": D(-1)}), raise_on_error=True)
    assert exc.value.__cause__ is not None
    with pytest.raises(PayoffSerialisationError):
        from_dict(dict(to_dict(p), schema_version="999"))


def test_all_schemas_and_synthetic_fixture():
    validator = pytest.importorskip("jsonschema").Draft202012Validator
    manifest = json.loads(ROOT.joinpath("manifests/synthetic.json").read_text())
    assert len(manifest["schemas"]) == 22
    for name in manifest["schemas"]:
        validator.check_schema(json.loads(ROOT.joinpath(name).read_text()))
    for family, folder in (("asian", "examples"), ("vanilla", "templates")):
        schema = json.loads(ROOT.joinpath(f"schemas/{family}.schema.json").read_text())
        validator(schema).validate(json.loads(ROOT.joinpath(f"{folder}/{family}.json").read_text()))


def test_snapshot_and_cache_separate_revisions():
    def snapshot(price, revision):
        entry = SnapshotObservationEntry(observation_id=f"fix-{revision}", observable_id="settlement_price",
            series_key="day", value=D(price), revision_number=revision, knowledge_time=T)
        return ObservationSnapshot(snapshot_id="daily", observations=(entry,), knowledge_time=T, implementation_version="1")

    p = VanillaPayoff(right="call", strike=75, quantity=1000)
    e = PayoffEngine(default_options=EvaluationOptions(enable_caching=True))
    a = PayoffContext(effective_at=T, knowledge_time=T, evaluation_mode="realised", observation_snapshot=snapshot(80, 1))
    b = replace(a, observation_snapshot=snapshot(85, 2))
    identity = fingerprint_definition(p)
    x, y = e.evaluate(p, a), e.evaluate(p, b)
    assert isinstance(x, PayoffResult)
    assert (x.components[0].amount, y.components[0].amount) == (5000, 10000)
    assert fingerprint_context(a) != fingerprint_context(b)
    assert fingerprint_result(x) != fingerprint_result(y)
    assert fingerprint_definition(p) == identity
    assert fingerprint_dependencies({"fix": "1"}) != fingerprint_dependencies({"fix": "2"})
    assert fingerprint_state(PayoffState(state_id="s", as_of=T, inventory_level=D(1))) != fingerprint_state(
        PayoffState(state_id="s", as_of=T, inventory_level=D(2)))
    with pytest.raises(ValueError):
        replace(a, knowledge_time=T.replace(year=2026))


def test_spread_definition_and_scenarios():
    spread = LinearCombination((WeightedObservable("near", 1), WeightedObservable("far", -1)))
    p = VanillaPayoff(right="call", strike=D("0.5"), quantity=1000, underlying_expression=spread)
    assert from_bytes(to_bytes(p)) == p
    results = PayoffEngine().evaluate_scenarios(p, [{"near": D(80), "far": D(75)}, {"near": D(10), "far": D(15)}])
    assert [x.components[0].amount for x in results] == [4500, 0]
    assert all(x.evaluation_mode == "scenario" for x in results)


def test_partial_asian_audit_and_residual():
    p = AsianCallPayoff(payoff_id="oil", series_key="fix", currency="USD", strike_price=D(75),
                        quantity=D(1000), expected_fixing_count=22)
    e = PayoffEngine()
    partial = e.partially_evaluate(p, {"fix": [D(75)] * 15, "api_key": "never-print", "other": D(999)})
    assert len(partial.outstanding_requirements) == 7
    remaining = {r.input_name: D(97) for r in partial.outstanding_requirements}
    assert partial.residual_expression.evaluate(observations=remaining).value == 7000
    report = build_audit_report(partial, payoff=p)
    text = render_audit_report(report)
    assert report.analytical_amount is None
    assert "68.1818%" in text and "7 mandatory" in text
    assert "never-print" not in text and "999" not in text
