"""Backend protocol fault injection; these fixtures do not certify an EOS."""
import commodex.core.units.conversions as _domain_conversions
import commodex.core.units.thermodynamics as _domain_thermodynamics
import commodex.core.units.composition as _domain_composition
from dataclasses import replace
from decimal import Decimal as D
import sys
from types import ModuleType
import importlib.metadata
import pytest
import commodex.core.units as u
from commodex.core.units import conversions as c, thermodynamics as t


@pytest.mark.parametrize('value',[None,object(),'not-a-number',0,-1,float('nan'),float('inf')])
def test_backend_z_requires_a_finite_positive_number(value):
    with pytest.raises(t.SolverBackendError): _domain_conversions._checked_backend_z(value,'test backend')


@pytest.mark.parametrize('resolved',['test-version','',None,RuntimeError('metadata unavailable')])
def test_backend_version_detection_survives_missing_or_broken_distribution_metadata(monkeypatch,resolved):
    module = ModuleType('test-backend')
    module.__file__ = 'test_backend.py'
    monkeypatch.setitem(sys.modules,'test-backend',module)
    def version(name):
        assert name == 'test-backend'
        if isinstance(resolved,Exception): raise resolved
        return resolved
    monkeypatch.setattr(importlib.metadata,'version',version)
    assert _domain_conversions._detect_package_version(module,'test-backend') == ('test-version' if resolved == 'test-version' else None)
    module.__version__ = ' declared-version '
    assert _domain_conversions._detect_package_version(module,'test-backend') == 'declared-version'


@pytest.mark.parametrize('recipe,options,error', [({}, {},ValueError),({'unknown':0},{},ValueError),
    ({'CH4':True},{},TypeError),({'CH4':1},{'normalize':1},TypeError),({'CH4':-1},{},ValueError),
    ({'CH4':float('nan')},{},ValueError),({'CH4':0},{},ValueError),({'CH4':.5},{},ValueError)])
def test_backend_composition_boundary_cannot_omit_invalid_or_unrecognised_components(recipe,options,error):
    with pytest.raises(error): _domain_conversions._validated_composition(recipe,**options)


def test_backend_composition_normalisation_is_explicit_and_conserves_moles():
    assert _domain_conversions._validated_composition({'CH4':2,'N2':1,'CO2':0},normalize=True) == {'CH4':2/3,'N2':1/3}


@pytest.mark.parametrize('backend', ['aga8','heos','gerg2008'])
def test_requested_optional_eos_does_not_silently_fallback(monkeypatch,backend):
    monkeypatch.setitem(sys.modules,'pyaga8' if backend == 'aga8' else 'CoolProp',None)
    monkeypatch.setitem(sys.modules,'CoolProp.CoolProp',None)
    with pytest.raises(t.SolverBackendUnavailableError):
        _domain_thermodynamics.solve_z_factor(u.Q_(100,'kPa'),u.Q_(300,'K'),method=backend,molar_composition={'CH4':1})


@pytest.mark.parametrize('error', [RuntimeError('backend failure'),t.SolverDomainError('outside backend domain')])
@pytest.mark.parametrize('backend', ['aga8','HEOS'])
def test_backend_failures_are_wrapped_and_domain_exceptions_propagate(monkeypatch,backend,error):
    def fail(*args,**kwargs): raise error
    if backend == 'aga8':
        module = ModuleType('pyaga8')
        module.Composition = fail
        monkeypatch.setitem(sys.modules,'pyaga8',module)
        call = lambda: t._solve_z_aga8_detail(100,300,{'CH4':1})
    else:
        root, child = ModuleType('CoolProp'),ModuleType('CoolProp.CoolProp')
        child.PropsSI = fail
        root.CoolProp = child
        monkeypatch.setitem(sys.modules,'CoolProp',root)
        monkeypatch.setitem(sys.modules,'CoolProp.CoolProp',child)
        call = lambda: t._solve_z_coolprop(100,300,{'CH4':1},backend)
    expected = t.SolverDomainError if isinstance(error,t.SolverError) else t.SolverBackendError
    with pytest.raises(expected) as caught: call()
    if isinstance(error,t.SolverError): assert caught.value is error
    else: assert caught.value.__cause__ is error


@pytest.mark.parametrize('iterations,residual,expected_iterations,expected_residual', [(3,-.01,3,.01),(True,True,0,0),(-1,float('nan'),0,0)])
def test_aga8_protocol_maps_components_and_validates_optional_diagnostics(monkeypatch,iterations,residual,expected_iterations,expected_residual):
    module = ModuleType('pyaga8')
    module.__version__ = 'protocol-test'
    class Composition: pass
    class Detail:
        z = .95
        def set_composition(self,composition):
            assert composition.methane == .9 and composition.nitrogen == .1
            assert composition.carbon_dioxide == 0
        def calc_density(self):
            assert self.pressure == 100 and self.temperature == 300
        def calc_properties(self): pass
    Detail.iterations,Detail.residual = iterations,residual
    module.Composition,module.Detail = Composition,Detail
    monkeypatch.setitem(sys.modules,'pyaga8',module)
    result = t._solve_z_aga8_detail(100,300,{'CH4':.9,'N2':.1},('prior warning',))
    assert result.value == .95 and result.converged
    assert result.iterations == expected_iterations and result.residual == expected_residual
    assert result.warnings == ('prior warning',)


@pytest.mark.parametrize('version_result', ['protocol-test','',RuntimeError('version unavailable')])
def test_coolprop_protocol_preserves_backend_identity_and_version_fallback(monkeypatch,version_result):
    root, child = ModuleType('CoolProp'),ModuleType('CoolProp.CoolProp')
    def version(name):
        assert name == 'version'
        if isinstance(version_result,Exception): raise version_result
        return version_result
    def properties(output,p_key,p,t_key,temperature,fluid):
        assert (output,p_key,p,t_key,temperature) == ('Z','P',100000.,'T',300)
        assert fluid == 'GERG2008::Methane[1]'
        return .98
    child.PropsSI,child.get_global_param_string = properties,version
    root.CoolProp = child
    monkeypatch.setitem(sys.modules,'CoolProp',root)
    monkeypatch.setitem(sys.modules,'CoolProp.CoolProp',child)
    monkeypatch.setattr(c,'_detect_package_version',lambda *args:None)
    result = t._solve_z_coolprop(100,300,{'CH4':1},'GERG2008')
    assert result.method == 'GERG-2008' and result.value == .98
    assert result.backend_version == ('protocol-test' if version_result == 'protocol-test' else None)
    with pytest.raises(ValueError): t._solve_z_coolprop(100,300,{'CH4':1},'invalid')


@pytest.mark.parametrize('changes,error', [
    ({'pressure':1},TypeError),({'temperature':1},TypeError),({'raise_on_nonconvergence':1},TypeError),
    ({'method':1},TypeError),({'method':'unknown'},ValueError),({'tol':True},ValueError),
    ({'tol':0},ValueError),({'tol':float('nan')},ValueError),({'max_iter':False},ValueError),
    ({'max_iter':0},ValueError),({'co2_mol_frac':.1,'molar_composition':{'CH4':1}},t.SolverDomainError),
    ({'method':'heos'},t.SolverDomainError),({'method':'gerg2008'},t.SolverDomainError),
    ({'method':'aga8'},t.SolverDomainError),({'pressure':u.Q_(-1,'kPa')},t.SolverDomainError),
    ({'temperature':u.Q_(0,'K')},t.SolverDomainError),
])
def test_solver_input_contracts(changes,error):
    arguments = {'pressure':u.Q_(100,'kPa'),'temperature':u.Q_(300,'K'),**changes}
    with pytest.raises(error): _domain_thermodynamics.solve_z_factor(**arguments)


def backend():
    return t.builtin_gas_backend('ideal',temperature_range=(u.Q_(200,'K'),u.Q_(400,'K')),
                                pressure_range=(u.Q_(1,'kPa'),u.Q_(1000,'kPa')))


def test_dew_point_phase_and_applicability_contracts():
    model,gas = backend(),_domain_composition.GasComposition({'CH4':1})
    for composition,kind in ((gas,'unknown'),(gas,'water'),(_domain_composition.GasComposition({'N2':1}),'hydrocarbon')):
        with pytest.raises(ValueError): t.gas_dew_point(composition,u.Q_(100,'kPa'),kind=kind,backend=model)
    with pytest.raises(ValueError): t.gas_dew_point(gas,u.Q_(2000,'kPa'),kind='hydrocarbon',backend=model)
    with pytest.raises(ValueError): t.gas_dew_point(gas,u.Q_(100,'kPa'),kind='hydrocarbon',backend=model)
    calibrated = replace(model,dew_point_calculator=lambda comp,pressure,kind:u.Q_(250,'K'))
    result = t.gas_dew_point(gas,u.Q_(100,'kPa'),kind='hydrocarbon',backend=calibrated)
    assert result.temperature == u.Q_(250,'K') and result.kind == 'hydrocarbon'
    saturated = t.ideal_water_saturation_model()
    with pytest.raises(ValueError): saturated.saturate(gas.with_water(D('.01')),u.GasReferenceConditions.from_standard('iso15'))
    with pytest.raises(ValueError): saturated.dew_point(gas,u.Q_(100,'kPa'))
    with pytest.raises(ValueError): replace(saturated,dew_point_calculator=lambda *args:u.Q_(400,'K')).dew_point(gas.with_water(D('.01')),u.Q_(100,'kPa'))
