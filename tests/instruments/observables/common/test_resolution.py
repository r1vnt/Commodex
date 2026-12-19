from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from commodex.core.units.types import PhysicalQuantity
from commodex.instruments.observables.registry import ObservableRegistry
from commodex.instruments.observables.requirements import ObservationRequirement
from commodex.instruments.observables.resolution import (
    ObservationResolutionError, ObservationResolver, resolve_observation, resolve_observations,
)
from commodex.instruments.observables.snapshots.snapshot import ObservationSnapshot as Sealed
from commodex.instruments.observables.snapshots.types import SnapshotObservationEntry
from commodex.instruments.observables.types import (
    BaseObservationRequirement, ObservableDefinition, ObservableReference, Observation,
    ObservationContext, ObservationKey, ObservationQuality, ObservationRequirement as Dated,
    ObservationSnapshot, ObservationValue, ObservationWindow,
)

T = datetime(2027, 1, 15, 12, tzinfo=UTC)
H = timedelta(hours=1)
REF = ObservableReference(observable_id="OIL.X", observation_type="price")
KEY = ObservationKey(observation_date=T.date())
REQ = ObservationRequirement(requirement_id="fix", observable_reference=REF, observation_key=KEY)


def quote(oid="a", amount="-10", when=T, **changes):
    values = dict(observation_id=oid, observable_reference=REF, observation_key=KEY,
                  value=ObservationValue(value_type="decimal", value=Decimal(amount), unit="USD/t", currency="USD"),
                  status="final", published_at=when, available_at=when, revision_id="rev-" + oid)
    return Observation(**{**values, **changes})


def test_alias_version_units_and_diagnostics():
    definition = ObservableDefinition(observable_id="OIL.X", name="Oil", observable_type="price",
                                      value_type="decimal", unit="USD/t", currency="USD", version="2")
    registry = ObservableRegistry([definition])
    registry.register_alias("alias", "OIL.X")
    req = replace(REQ, observable_reference=replace(REF, observation_id="alias"), required_unit="USD/kg")
    record = quote(observable_reference=definition.reference())
    bad = replace(record, observation_id="bad", quality=ObservationQuality(status="invalid"))
    candidates = [bad, record, quote("old")]
    result = resolve_observation(req, registry=registry, observations=candidates)
    assert result.observable_reference.observable_id == "OIL.X"
    assert result.value.value == Decimal("-0.01")
    assert result.applied_transformations == ("unit:USD/t->USD/kg",)
    assert len(result.rejected_candidates) == 2
    assert result.fingerprint == resolve_observation(req, registry=registry, observations=reversed(candidates)).fingerprint
    assert record.value.value == -10
    assert not resolve_observation(replace(req, required_currency="GBP"), registry=registry,
                                   observations=[record]).is_resolved


def test_time_and_revisions():
    early = quote(status="preliminary")
    final = quote("b", when=T+H, supersedes_id="a")
    revised = quote("c", when=T+2*H, received_at=T+4*H, status="corrected", supersedes_id="b")
    inputs = [revised, early, final]
    ctx = ObservationContext(as_of=T+3*H)
    assert resolve_observation(REQ, observations=inputs, context=ctx).observation == final
    assert resolve_observation(REQ, observations=inputs, policy="first_published").observation == early
    assert resolve_observation(REQ, observations=inputs, policy="final_only").observation == revised
    assert resolve_observation(REQ, observations=inputs, policy="pinned",
                               pinned_revision_id="rev-b").selected_revision == "rev-b"
    assert not resolve_observation(REQ, observations=inputs, context=ctx, pinned_revision_id="rev-c").is_resolved
    assert not resolve_observation(REQ, observations=[quote(when=None)], context=ctx).is_resolved
    assert not resolve_observation(REQ, observations=[final, replace(revised, status="withdrawn")]).is_resolved


def test_physical_quantity_preserves_requested_units_and_source():
    value = ObservationValue(value_type="quantity", value=PhysicalQuantity(Decimal("1.1"), "tonne"))
    record = quote(value=value)
    result = resolve_observation(replace(REQ, required_unit="kg"), observations=[record])
    assert result.value.value.magnitude == Decimal("1100")
    assert result.value.value.units == PhysicalQuantity(1, "kg").units
    assert record.value.value.magnitude == Decimal("1.1")
    assert not resolve_observation(replace(REQ, required_unit="hour"), observations=[record]).is_resolved


def test_strict_and_missing():
    assert resolve_observation(REQ, observations=[]).value is None
    with pytest.raises(ObservationResolutionError) as failure:
        resolve_observation(REQ, policy="strict", observations=[quote(), quote("b")])
    assert failure.value.result.observation is None
    assert "Ambiguous" in str(failure.value)
    with pytest.raises(ObservationResolutionError):
        resolve_observation(REQ, policy="strict", observations=[])
    assert resolve_observation(REQ, observations=[quote(amount="0")]).value.value == 0


class Feed:
    def __init__(self, pid, record):
        self.provider_id = pid
        self.record = record
        self.calls = 0

    def get_price_observation(self, requirement, *, context):
        self.calls += 1
        assert context.provider_id == self.provider_id
        return self.record


def test_provider_priority_authorisation_and_no_silent_fallback():
    registry = ObservableRegistry([ObservableDefinition(observable_id="OIL.X", name="Oil",
                                                        observable_type="price", value_type="decimal")])
    a, b = Feed("a", None), Feed("b", quote())
    registry.register_provider(b)
    registry.register_provider(a, priority=2)
    resolver = ObservationResolver(registry)
    assert not resolver.resolve(REQ, policy="provider_priority").is_resolved
    assert (a.calls, b.calls) == (1, 0)
    req = replace(REQ, metadata={"fallback_provider_ids": ["b"]})
    result = resolver.resolve(req, policy="provider_priority")
    assert result.provider_reference == "b" and result.applied_fallbacks == ("provider:b",)
    assert not resolver.resolve(req, policy="explicit_provider", provider_id="a").is_resolved
    assert resolver.resolve(REQ, allowed_provider_ids=["b"]).is_resolved
    assert (a.calls, b.calls) == (3, 2)


def test_base_requirement_and_snapshots():
    base = BaseObservationRequirement(requirement_id="base", observation_type="price", observable_reference=REF)
    dated = Dated(requirement=base, observation_key=KEY)
    snapshot = ObservationSnapshot(snapshot_id="asof", as_of=T, observations=(quote(),))
    result = resolve_observation(dated, snapshot=snapshot, policy="snapshot")
    assert result.is_resolved and result.snapshot_id == "asof"
    assert not resolve_observation(REQ, snapshot=snapshot, context=ObservationContext(as_of=T-H)).is_resolved
    sealed = Sealed(snapshot_id="sealed", knowledge_time=T, implementation_version="1",
                    observations=(SnapshotObservationEntry(observation_id="a", observable_id="OIL.X",
                                  series_key="2027-01-15", value=Decimal(12), knowledge_time=T),))
    assert resolve_observation(REQ, snapshot=sealed).value.value == 12
    with pytest.raises(ValueError):
        resolve_observation(REQ, snapshot=sealed, observations=[quote()])


def test_substitution_is_opt_in():
    alt = replace(REF, observation_id="OIL.Y")
    req = replace(REQ, alternative_references=(alt,))
    records = [quote(observable_reference=alt)]
    assert not resolve_observation(req, observations=records).is_resolved
    result = resolve_observation(replace(req, missing_data_policy="substitute"), observations=records)
    assert result.applied_fallbacks == ("substitute:OIL.Y",)
    assert result.observation.observable_id == "OIL.Y"


def test_scenario_separation():
    hypothetical = quote("s", amount="99", origin="simulated")
    actual = quote()
    inputs = [hypothetical, actual]
    assert resolve_observation(REQ, observations=inputs).observation == actual
    assert resolve_observation(REQ, observations=inputs, policy="scenario").observation == hypothetical


def test_intervals_and_ordered_gaps():
    interval = ObservationKey(window=ObservationWindow(start=T, end=T+H))
    records = [quote(observation_key=interval)]
    batch = resolve_observations(replace(REQ, observation_keys=(interval,)), observations=iter(records))
    assert [r.is_resolved for r in batch] == [False, True]


def test_research_treatments():
    prior = quote(observation_key=ObservationKey(observation_date=date(2027, 1, 14)))
    later = quote("b", amount="10", when=T+H, observation_key=ObservationKey(observation_date=date(2027, 1, 16)))
    req = replace(REQ, missing_data_policy="forward_fill")
    assert not resolve_observation(req, observations=[prior]).is_resolved
    assert resolve_observation(req, policy="research", observations=[prior]).value.value == -10
    req = replace(req, missing_data_policy="interpolate")
    options = dict(policy="research", observations=[prior, later])
    assert not resolve_observation(req, **options).is_resolved
    assert resolve_observation(req, allow_lookahead=True, **options).value.value == 0
    assert not resolve_observation(req, allow_lookahead=True, context=ObservationContext(as_of=T), **options).is_resolved


def test_explicit_provider_cannot_be_bypassed_by_an_alternative():
    alt = replace(REF, observation_id="ALT", provider_id="other")
    req = replace(REQ, alternative_references=(alt,), missing_data_policy="substitute")
    result = resolve_observation(req, observations=[quote(observable_reference=alt)],
                                 policy="explicit_provider", provider_id="primary")
    assert not result.is_resolved
    assert result.rejected_candidates[0].reason == "Provider mismatch"


def test_requirement_cannot_supply_missing_currency_or_methodology():
    req = replace(REQ, required_currency="USD")
    amount = ObservationValue(value_type="decimal", value=Decimal("1"))
    assert not resolve_observation(req, observations=[quote(value=amount)]).is_resolved
    definition = ObservableDefinition(observable_id=REF.observable_id, name="Oil", observable_type="price",
                                      value_type="decimal", methodology_reference="contract-method")
    registry = ObservableRegistry([definition])
    bad = quote(methodology_reference="other-method")
    good = quote("b", methodology_reference="contract-method")
    chosen = resolve_observation(req, registry=registry, observations=[bad, good])
    assert chosen.observation == good
    assert "methodology" in chosen.rejected_candidates[0].reason


def test_point_in_time_provider_and_withdrawal():
    class Archive:
        provider_id = "archive"

        def get_observation_as_of(self, requirement, *, knowledge_time):
            assert knowledge_time == T
            return quote(when=T+H)

    registry = ObservableRegistry([ObservableDefinition(observable_id="OIL.X", name="Oil",
                                                        observable_type="price", value_type="decimal")])
    registry.register_provider(Archive())
    assert not resolve_observation(REQ, registry=registry, context=ObservationContext(as_of=T)).is_resolved
    withdrawal = replace(quote("b", when=T+H), status="withdrawn", availability="unavailable",
                         value=None, supersedes_id="a")
    assert not resolve_observation(REQ, observations=[quote(), withdrawal]).is_resolved
    assert resolve_observation(REQ, observations=[quote(), withdrawal], context=ObservationContext(as_of=T)).is_resolved


def test_contractual_pins_and_finality_cannot_be_relaxed():
    req = replace(REQ, revision_policy="pinned_revision", metadata={"pinned_revision_id": "rev-a"})
    with pytest.raises(ValueError, match="Conflicting"):
        resolve_observation(req, observations=[quote()], pinned_revision_id="rev-b")
    final = replace(REQ, revision_policy="final_only")
    assert not resolve_observation(final, observations=[quote(status="preliminary")],
                                   policy="first_published").is_resolved
