"""Policy isolation and typed request validation, dispatch and value contracts."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError
from decimal import Decimal
import pytest
import pint
from commodex.core.units import config, requests, conversions, Q_
from commodex.core.units.exceptions import MissingReferenceConditionsError, UnsupportedConversionError


KINDS = (
    (requests.PhysicalConversionRequest, '_execute_physical_request'),
    (requests.FinancialConversionRequest, '_execute_financial_request'),
    (requests.GasConversionRequest, '_execute_gas_request'),
    (requests.ThermalConversionRequest, '_execute_thermal_request'),
    (requests.CustodyTransferRequest, '_execute_custody_transfer_request'),
    (requests.ProcessingConversionRequest, '_execute_processing_request'),
)


@pytest.mark.parametrize('policy', list(config.ConversionPolicy))
def test_policy_enum_and_case_whitespace_normalization(policy):
    assert config.resolve_conversion_policy(policy=policy) is policy
    assert config.resolve_conversion_policy(policy=' '+policy.value.upper()+' ') is policy
    with config.conversion_policy(policy) as active:
        assert active is policy
        assert config.get_conversion_policy() is policy
        assert config.resolve_conversion_policy() is policy


@pytest.mark.parametrize('value,error', [(None,TypeError),(True,TypeError),(12,TypeError),
                                        (object(),TypeError),('',ValueError),('unknown',ValueError)])
def test_bad_explicit_policy_cannot_mutate_active_context(value,error):
    before=config.get_conversion_policy()
    with pytest.raises(error):
        config.set_conversion_policy(value)
    assert config.get_conversion_policy() is before


@pytest.mark.parametrize('strict', [True,False])
@pytest.mark.parametrize('policy', list(config.ConversionPolicy))
def test_strict_alias_conflict_matrix(policy,strict):
    conflict = strict != (policy is config.ConversionPolicy.STRICT)
    if conflict:
        with pytest.raises(ValueError,match='Conflicting'):
            config.resolve_conversion_policy(policy=policy,strict=strict)
    else:
        assert config.resolve_conversion_policy(policy=policy,strict=strict) is policy


def test_strict_alias_and_nested_exception_cleanup():
    initial=config.get_conversion_policy()
    assert config.resolve_conversion_policy(strict=True) is config.ConversionPolicy.STRICT
    assert config.resolve_conversion_policy(strict=False) is config.ConversionPolicy.LEGACY
    with config.conversion_policy('research'):
        assert config.set_conversion_policy('legacy') is config.ConversionPolicy.LEGACY
        with pytest.raises(RuntimeError):
            with config.conversion_policy('strict'):
                raise RuntimeError('domain failure')
        assert config.get_conversion_policy() is config.ConversionPolicy.LEGACY
    assert config.get_conversion_policy() is initial
    with pytest.raises(TypeError,match='boolean'):
        config.resolve_conversion_policy(strict=1)


def test_policy_isolation_between_interleaved_async_tasks_and_threads():
    async def worker(policy):
        with config.conversion_policy(policy):
            await asyncio.sleep(0)
            return config.get_conversion_policy()
    async def run():
        return await asyncio.gather(*(worker(p) for p in config.ConversionPolicy))
    with config.conversion_policy('legacy'):
        assert asyncio.run(run()) == list(config.ConversionPolicy)
        with ThreadPoolExecutor(max_workers=1) as pool:
            assert pool.submit(config.get_conversion_policy).result() is config.ConversionPolicy.STRICT
        assert config.get_conversion_policy() is config.ConversionPolicy.LEGACY


@pytest.mark.parametrize('kind,handler',KINDS)
def test_request_validation_immutability_and_dedicated_dispatch(kind,handler,monkeypatch):
    request=kind(Q_(Decimal(2),'kg'),'g',policy='research')
    assert request.resolved_policy is config.ConversionPolicy.RESEARCH
    with pytest.raises((FrozenInstanceError,AttributeError)):
        request.target_unit='lb'
    seen=[]
    expected=object()
    monkeypatch.setattr(conversions,handler,lambda actual: seen.append(actual) or expected)
    assert request.execute() is expected
    assert seen == [request]


@pytest.mark.parametrize('kind,handler',KINDS)
def test_request_rejects_nonquantity_unknown_units_foreign_registry_and_bad_policy(kind,handler):
    with pytest.raises(TypeError,match='Quantity'):
        kind(2,'g')
    with pytest.raises(pint.UndefinedUnitError):
        kind(Q_(2,'kg'),'unknown_request_unit')
    with pytest.raises(TypeError):
        kind(Q_(2,'kg'),'g',strict=1)
    with pytest.raises(ValueError):
        kind(Q_(2,'kg'),'g',policy='research',strict=True)


def test_physical_request_executes_independent_mass_factor():
    request=requests.PhysicalConversionRequest(Q_(Decimal('2.5'),'kg'),'g')
    assert request.execute().magnitude == Decimal(2500)
    with pytest.raises(TypeError):
        requests.ConversionRequest()


@pytest.mark.parametrize('kwargs,error', [
    ({'source_reference':object()},MissingReferenceConditionsError),
    ({'target_reference':object()},MissingReferenceConditionsError),
    ({'gas_conservation':'total_gas'},MissingReferenceConditionsError),
    ({'source_reference':object(),'target_reference':object(),'assay':object()},UnsupportedConversionError),
    ({'source_reference':object(),'target_reference':object(),'basis':'HHV'},UnsupportedConversionError),
    ({'source_reference':object(),'target_reference':object(),'btu_per_scf':1000},UnsupportedConversionError),
])
def test_gas_request_requires_complete_unambiguous_route(kwargs,error):
    with pytest.raises(error):
        requests.GasConversionRequest(Q_(2,'m^3'),'m^3',**kwargs)


def test_thermal_request_snapshots_override_mapping():
    original={'basis':'HHV'}
    request=requests.ThermalConversionRequest(Q_(1,'kg'),'kg',heat_overrides=original)
    original['basis']='LHV'
    assert request.heat_overrides['basis']=='HHV'
    with pytest.raises(TypeError):
        request.heat_overrides['basis']='LHV'


@pytest.mark.parametrize('kwargs,error', [
    ({'liquid_method':object()},MissingReferenceConditionsError),
    ({'liquid_observed_state':object()},MissingReferenceConditionsError),
    ({'liquid_method':object(),'liquid_observed_state':object(),'observed_temp':15},UnsupportedConversionError),
])
def test_custody_request_rejects_missing_or_conflicting_liquid_state(kwargs,error):
    with pytest.raises(error):
        requests.CustodyTransferRequest(Q_(1,'m^3'),'m^3',**kwargs)


def test_processing_request_requires_distinct_fuel_and_generation_steps():
    with pytest.raises(UnsupportedConversionError,match='thermal energy first'):
        requests.ProcessingConversionRequest(Q_(1,'kg'),'kg',energy_process=object(),assay=object())
