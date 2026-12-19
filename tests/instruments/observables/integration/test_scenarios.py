"""Synthetic contractual workflows, numbered by the Observables acceptance matrix."""
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest

from commodex.instruments.base.types import ObservationRequirement as BaseRequirement
from commodex.instruments.observables import (
    InMemoryObservationProvider, ObservableReference, Observation, ObservationContext,
    ObservationKey, ObservationProvider, ObservationRegistry, ObservationRequirement,
    ObservationResolver, ObservationSnapshot, ObservationValue, ObservationWindow,
    aggregation, derived, flows, fx, inventory, paths, returns, schedules, transformations,
)
from commodex.instruments.observables.fingerprinting import fingerprint, fingerprint_snapshot
from commodex.instruments.observables.serialisation import from_bytes, to_bytes
from commodex.instruments.observables.schedules.types import MonitoringMode
from commodex.instruments.observables.versioning import revise_observation

T = datetime(2027, 1, 1, 18, tzinfo=UTC)
DAY = timedelta(days=1)
HOUR = timedelta(hours=1)


def sample(name, value, *, when=T, key=None, family="price", unit=None, tag="decimal", **fields):
    ref = ObservableReference(observable_id=name, observation_type=family)
    return Observation(
        observation_id=f"{name}.{when.isoformat()}", observable_reference=ref,
        observation_key=key or ObservationKey(observation_date=when.date()),
        value=ObservationValue(value_type=tag, value=D(value) if tag == "decimal" else value, unit=unit),
        available_at=when, status=fields.pop("status", "final"), **fields,
    )


def request(row, **terms):
    return ObservationRequirement(requirement_id=str(row.observable_id),
                                  observable_reference=row.observable_reference,
                                  observation_key=row.observation_key, **terms)


def resolver(*rows):
    registry = ObservationRegistry()
    registry.register_provider(InMemoryObservationProvider(rows))
    return ObservationResolver(registry)


def selected(*rows):
    results = resolver(*rows).resolve_many([request(r) for r in rows], raise_on_error=True)
    return [r.value.value for r in results]


def inputs(*rows):
    return [derived.DerivedInputValue(observable_id=r.observable_id, observation_id=r.observation_id,
                                      unit=r.value.unit, value=v)
            for r, v in zip(rows, selected(*rows), strict=True)]


def test_01_oil_finality():
    row = sample("OIL", "75.20", status="preliminary", unit="USD/bbl")
    req = request(row, required_status="final")
    assert not resolver(row).resolve(req).is_resolved
    final = replace(row, status="final", observation_id="final", available_at=T+HOUR)
    assert resolver(row, final).resolve(req).observation == final


def revision_pair(name, family="price"):
    first = sample(name, 51, family=family, revision_id="1")
    second = revise_observation(first, observation_id="revision", revision_id="2", recorded_at=T+DAY,
                                available_at=T+DAY, value=replace(first.value, value=D(53)))
    return first, second


def test_02_daily_futures_revision():
    old, new = revision_pair("FUTURE")
    engine = resolver(new, old)
    assert engine.resolve(request(old), context=ObservationContext(as_of=T)).observation == old
    assert engine.resolve(request(old), context=ObservationContext(as_of=T+DAY)).observation == new


def scheduled(count):
    dates = [(T + i*DAY).date() for i in range(31)]
    schedule = schedules.create_daily_schedule("JAN", observable_reference="OIL", dates=dates,
                                               unit="USD/bbl", currency="USD")
    keys = schedule.to_observation_schedule().keys
    rows = [sample("OIL", 50+i, when=T+i*DAY, family="benchmark", unit="USD/bbl") for i in range(count)]
    req = replace(request(rows[0]), observation_key=None, observation_keys=keys)
    return resolver(*rows).resolve_many([req])


def test_03_monthly_benchmark_swap():
    results = scheduled(31)
    observations = [aggregation.AggregationInput(observation_id=r.observation.observation_id,
                                                value=r.value.value, unit="USD/bbl") for r in results]
    assert aggregation.aggregate_arithmetic_mean(observations).value == 65


def test_04_partial_asian():
    results = scheduled(10)
    weights = list(map(D, range(1, 32)))
    realised = sum(w for w, result in zip(weights, results, strict=True) if result.is_resolved)
    assert realised == 55 and sum(weights) - realised == 441
    assert all(r.value is None for r in results[10:])


def test_05_gas_basis_common_date():
    a, b, stale = sample("A", 30), sample("B", 22), sample("B", 5, when=T-DAY)
    engine = resolver(a, b, stale)
    left, right = engine.resolve_many([request(a), request(b)])
    assert left.observation_key == right.observation_key and left.value.value - right.value.value == 8
    assert not resolver(a, stale).resolve(request(b)).is_resolved


def test_06_clean_spark():
    rows = [sample("POWER", 100, unit="EUR/MWh"), sample("GAS", 30, unit="EUR/MWh"),
            sample("CARBON", 50, unit="EUR/tCO2")]
    result = derived.derive_clean_spark_margin(*inputs(*rows), derived_id="CSS", observation_id="1",
                                              efficiency=D(".5"), carbon_emissions_factor=D(".4"),
                                              carbon_factor_source="synthetic")
    assert result.value == 20


@pytest.mark.parametrize("price", ["-25.50", "0"])
def test_07_power_signed(price):
    assert selected(sample("POWER", price, unit="EUR/MWh")) == [D(price)]


def test_08_baseload_hourly():
    rows = [sample("METER", 10, unit="MWh", family="flow", when=T+i*HOUR,
                   key=ObservationKey(window=ObservationWindow(start=T+(i-1)*HOUR, end=T+i*HOUR)))
            for i in range(24)]
    assert sum(selected(*rows)) == 240


@pytest.mark.parametrize("month, day, hours", [(3, 28, 23), (10, 31, 25)])
def test_09_dst(month, day, hours):
    start = datetime(2027, month, day, tzinfo=ZoneInfo("Europe/Berlin"))
    window = ObservationWindow(start=start, end=start+DAY)
    energy = flows.power_rate_to_interval_energy("POWER", average_power_mw=D(100),
                                                 start=window.start, end=window.end)
    assert energy.value == 100 * hours


def test_10_pay_as_produced():
    pairs = [(sample("PRICE", p, when=T+i*HOUR, key=ObservationKey(instant=T+i*HOUR)),
              sample("GEN", q, family="production", unit="MWh", when=T+i*HOUR,
                     key=ObservationKey(instant=T+i*HOUR))) for i, (p, q) in enumerate([(-10, 1), (50, 3)])]
    observations = []
    for price, meter in pairs:
        p, q = selected(price, meter)
        observations.append(aggregation.AggregationInput(observation_id=price.observation_id,
                                                         value=p, unit="EUR/MWh", quantity=q))
    assert aggregation.aggregate_quantity_weighted_mean(observations).value == 35


def test_11_gas_storage():
    attrs = dict(facility_id="F", commodity="natural_gas", unit="MWh")
    opening = inventory.create_opening_inventory("O", value=D(100), as_of_date=T.date(), **attrs)
    closing = inventory.create_closing_inventory("C", value=D(115), as_of_date=(T+DAY).date(), **attrs)
    injection = flows.create_injection_flow("I", facility_id="F", value=D(20), unit="MWh")
    withdrawal = flows.create_withdrawal_flow("W", facility_id="F", value=D(5), unit="MWh")
    assert inventory.reconcile_inventory(opening=opening, observed_closing=closing,
                                         inflows=injection.value, outflows=withdrawal.value).is_reconciled


def test_12_pipeline():
    attrs = dict(unit="MWh", gas_day=T.date())
    stages = flows.reconcile_flow_stages(
        unit="MWh", nominated=flows.create_flow_nomination("N", value=D(100), **attrs),
        confirmed=flows.create_confirmed_flow("C", value=D(99), **attrs),
        allocated=flows.create_flow_allocation("A", value=D(97), **attrs),
        metered=flows.create_gas_flow("M", value=D(98), **attrs))
    assert stages.metered_vs_confirmed_delta == -1 and stages.allocated_vs_nominated_imbalance == -3


def test_13_lng_cargo():
    mass, heat, price = selected(sample("CARGO", 500, family="quantity", unit="t"),
                                 sample("GCV", 50, family="quality", unit="GJ/t"),
                                 sample("INDEX", 7, family="benchmark", unit="USD/GJ"))
    assert mass * heat == 25000 and price == 7


def test_14_copper_assay():
    provisional = sample("CU", "24.5", family="quality", status="provisional")
    final = replace(provisional, observation_id="assay", available_at=T+DAY, status="final",
                    value=replace(provisional.value, value=D("25.1")))
    engine = resolver(provisional, final)
    req = request(final, required_status="final")
    assert not engine.resolve(req, context=ObservationContext(as_of=T)).is_resolved
    assert engine.resolve(req).value.value == D("25.1")


def test_15_grain_delivery():
    moisture, grade = selected(sample("MOISTURE", "12.2", family="quality"),
                               sample("GRADE", "A", family="quality", tag="category"))
    assert moisture < D("13") and grade in {"A", "B"}


def test_16_degree_days():
    temperatures = inputs(sample("COLD", 10, family="weather", unit="C"),
                          sample("HOT", 22, family="weather", unit="C", when=T+DAY))
    opts = dict(base_temperature=D(18), methodology_reference="daily_mean")
    assert derived.derive_hdd_index(temperatures, derived_id="H", observation_id="h", **opts).value == 8
    assert derived.derive_cdd_index(temperatures, derived_id="C", observation_id="c", **opts).value == 4


def test_17_freight_routes():
    def route(name, value):
        return sample("FREIGHT", value, family="benchmark", unit="USD/t", when=T,
                      key=ObservationKey(observation_date=T.date(), dimensions={"route": name}))
    a, b = route("A", 10), replace(route("B", 30), observation_id="second")
    assert selected(b, a) == [30, 10]


def test_18_carbon_transfer():
    confirmation = sample("REGISTRY", True, family="event", tag="boolean")
    engine = resolver(confirmation)
    assert not engine.resolve(request(confirmation), context=ObservationContext(as_of=T-HOUR)).is_resolved
    assert engine.resolve(request(confirmation)).value.value is True


def test_19_certificate_issuance():
    generation = sample("GEN", 45, family="production", unit="MWh")
    issuance = sample("ISSUED", 45, family="entitlement", tag="integer", when=T+DAY)
    assert selected(generation, issuance) == [45, 45]
    assert not resolver(issuance).resolve(request(issuance), context=ObservationContext(as_of=T)).is_resolved


def test_20_commodity_financing():
    assert selected(sample("FIX", ".04", family="interest_rate"), sample("GOLD", 2000)) == [D(".04"), 2000]


def test_21_contractual_fx():
    fixing = fx.create_fx_fixing("EUR/USD", rate=D("1.10"), reference_timestamp=T,
                                 provider="TEST", fixing_methodology="CLOSE")
    chosen = fx.resolve_historical_fx_fixing([fixing], pair="EUR/USD", required_date=T.date(),
                                            fixing_methodology="CLOSE")
    assert selected(sample("POWER", 50, unit="EUR/MWh"))[0] * chosen.rate == 55


def path(prices):
    rows = [sample("OIL", value, when=T+i*DAY) for i, value in enumerate(prices)]
    points = [paths.PathPoint(observation_id=row.observation_id, timestamp=row.available_at,
                              value=v, unit="USD/bbl") for row, v in zip(rows, selected(*rows), strict=True)]
    return paths.create_realised_path("P", observable_reference="OIL", points=points, unit="USD/bbl")


def test_22_barrier():
    def monitor(values):
        return paths.evaluate_barrier_monitoring(path(values), barrier_level=D(80),
                                                 direction=paths.BarrierDirection.UP,
                                                 required_monitoring_mode=MonitoringMode.CONTINUOUS)
    assert not monitor([72, 76]).is_confirmed_realised
    assert monitor([72, 85]).outcome == paths.BarrierMonitoringOutcome.CONFIRMED_TRIGGERED


def test_23_lookback():
    extrema = paths.compute_path_extrema(path([20, 25, -1, 5]))
    assert (extrema.minimum_value, extrema.maximum_value) == (-1, 25)


def test_24_variance_return_coverage():
    rows = [sample("OIL", value, when=T+i*DAY) for i, value in enumerate([100, 110, 121])]
    points = [returns.PricePoint(reference_date=row.observation_key.start, value=v, currency="USD", unit="bbl")
              for row, v in zip(rows, selected(*rows), strict=True)]
    series = returns.compute_log_return_series("OIL", points)
    assert len(series) == len(rows)-1
    assert abs(sum(r.value**2 for r in series) - 2*D("1.1").ln()**2) < D("1e-24")


def test_25_basket():
    metal = transformations.TransformableObservation(observation_id="CU", value=D(8000),
                                                      unit="EUR/t", currency="EUR")
    kg = transformations.convert_observation_unit(metal, target_unit="EUR/kg")
    usd = transformations.convert_observation_currency(kg, target_currency="USD", fx_rate=D("1.25"),
                                                       fx_pair="EUR/USD", fx_observation_reference="FX")
    parts = inputs(sample("CU", usd.value, unit=usd.unit), sample("NI", 20, unit="USD/kg"))
    result = derived.derive_basket_value(dict(zip(("a", "b"), parts)), {"a": D(".5"), "b": D(".5")},
                                         derived_id="BASKET", observation_id="1")
    assert result.value == 15


def test_26_authorised_cessation():
    primary, replacement = sample("OLD", 12), sample("NEW", 14)
    req = request(primary, alternative_references=(replacement.observable_reference,))
    engine = resolver(replacement)
    assert not engine.resolve(req).is_resolved
    decision = engine.resolve(replace(req, missing_data_policy="substitute"))
    assert decision.applied_fallbacks == ("substitute:NEW",) and decision.value.value == 14


def test_27_estimate_is_opt_in():
    prior = sample("PRICE", 12, when=T-DAY)
    req = request(sample("PRICE", 0), missing_data_policy="forward_fill")
    engine = ObservationResolver()
    assert engine.resolve(req, observations=[prior]).value is None
    result = engine.resolve(req, observations=[prior], policy="research")
    assert result.value.value == 12 and result.applied_fallbacks == ("forward_fill",)


def test_28_meter_reconciliation():
    old, revised = revision_pair("METER", "flow")
    latest = revise_observation(revised, observation_id="close", revision_id="3", recorded_at=T+2*DAY,
                                available_at=T+2*DAY, value=replace(old.value, value=D(52)))
    engine = resolver(old, revised, latest)
    values = [engine.resolve(request(old), context=ObservationContext(as_of=T+i*DAY)).value.value
              for i in range(3)]
    assert values == [51, 53, 52]


def test_29_forecast_issue_and_target():
    target = ObservationKey(observation_date=(T+3*DAY).date())
    forecast = sample("WIND", 20, family="weather", key=target, origin="forecast", perspective="projected")
    engine = resolver(forecast)
    assert not engine.resolve(request(forecast), context=ObservationContext(as_of=T)).is_resolved
    for cutoff, expected in [(T-HOUR, False), (T, True)]:
        context = ObservationContext(as_of=cutoff, perspective="projected")
        assert engine.resolve(request(forecast), context=context).is_resolved == expected


def test_30_custom_provider():
    row = sample("CUSTOM", "OK", family="custom", tag="category")

    class External:
        provider_id = "external"

        def get_observation(self, requirement, *, context):
            assert requirement.observation_key == row.observation_key
            return row

    registry = ObservationRegistry()
    assert isinstance(External(), ObservationProvider)
    registry.register_provider(External())
    result = ObservationResolver(registry).resolve(request(row))
    assert result.provider_reference == "external" and result.value.value == "OK"


def test_31_snapshot_vintage():
    old, revised = revision_pair("OIL")
    result = resolver(revised, old).resolve(request(old), context=ObservationContext(as_of=T))
    snapshot = ObservationSnapshot.from_resolutions([result], knowledge_time=T)
    restored = from_bytes(to_bytes(snapshot))
    assert restored.observations_at(old.observation_key) == (old,)
    assert fingerprint_snapshot(restored) == snapshot.fingerprint
    assert ObservationResolver(snapshot=restored).resolve(request(old)).selected_revision == "1"


def test_32_conflicting_providers():
    row = sample("OIL", 10)
    registry = ObservationRegistry()
    for priority in (1, 2):
        registry.register_provider(InMemoryObservationProvider([sample("OIL", priority)],
                                                               provider_id=str(priority)), priority=priority)
    engine = ObservationResolver(registry)
    assert not engine.resolve(request(row)).is_resolved
    assert engine.resolve(request(row), policy="provider_priority").value.value == 2


def test_33_dependency_lineage():
    registry = derived.DerivedObservableRegistry()
    for name, deps, expression in [("basis", ("a", "b"), "a-b"), ("double", ("basis",), "basis*2")]:
        derived.register_expression_observable(registry, derived_id=name, input_dependencies=deps,
                                               expression=expression, output_unit="USD/bbl")
    rows = inputs(sample("a", 50, unit="USD/bbl"), sample("b", 45, unit="USD/bbl"))
    result = derived.evaluate_derived_observable("double", registry=registry,
                                                supplied_inputs={r.observable_id: r for r in rows})
    assert result.value == 10 and result.provenance.dependency_order == ("basis", "double")
    assert fingerprint(result) == fingerprint(from_bytes(to_bytes(result)))


def test_34_interval_revision_codec():
    original = sample("GAS", "15.0200", key=ObservationKey(window=ObservationWindow(start=T-HOUR, end=T)))
    revised = revise_observation(original, observation_id="new", revision_id="r2", recorded_at=T+HOUR)
    restored = from_bytes(to_bytes(revised))
    assert restored.supersedes_id == original.observation_id
    assert restored.value.value.as_tuple() == D("15.0200").as_tuple()
    assert restored.observation_key.window == original.observation_key.window


def test_35_base_declaration():
    row = sample("GOLD", 2000)
    requirement = BaseRequirement(requirement_id="gold", observation_type="price", reference_id="GOLD")
    results = resolver(row).resolve_many([requirement], keys_by_requirement={"gold": row.observation_key})
    assert results[0].observation == row
