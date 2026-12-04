"""External EOS adapter failures and independently calculated Wobbe ratios."""
from decimal import Decimal as D
from types import ModuleType
import sys

import pytest

from commodex.core.units import thermodynamics as t
from commodex.core.units.composition import GasComposition
from commodex.core.units.reference_conditions import GasReferenceConditions
from commodex.core.units.registry import Q_
from commodex.core.units.assays.energy.petroleum import LiquidState


def backend(method='heos'):
    return t.builtin_gas_backend(method, temperature_range=(Q_(80, 'K'), Q_(500, 'K')),
                               pressure_range=(Q_(1, 'Pa'), Q_(1e8, 'Pa')))


def state():
    return GasReferenceConditions(temperature=Q_(300, 'K'), absolute_pressure=Q_(100000, 'Pa'))


def fake_coolprop(monkeypatch, *, phase='gas', failure=None):
    root, child = ModuleType('CoolProp'), ModuleType('CoolProp.CoolProp')
    def phase_si(*args):
        if failure == 'phase':
            raise RuntimeError('phase failure')
        return phase
    def props_si(output, *args):
        if failure == 'props':
            raise RuntimeError('property failure')
        return 450 if output == 'Dmass' else 110
    child.PhaseSI, child.PropsSI = phase_si, props_si
    root.CoolProp = child
    monkeypatch.setitem(sys.modules, 'CoolProp', root)
    monkeypatch.setitem(sys.modules, 'CoolProp.CoolProp', child)
    monkeypatch.setattr(t, 'calculate_z_factor', lambda *a, **kw: 1)


@pytest.mark.parametrize('method', ['heos', 'gerg2008'])
@pytest.mark.parametrize('operation', ['gas', 'liquid', 'dew'])
def test_missing_coolprop_is_an_explicit_adapter_failure(monkeypatch, method, operation):
    monkeypatch.setattr(t, 'calculate_z_factor', lambda *a, **kw: 1)
    selected, gas = backend(method), GasComposition({'CH4': D(1)})
    monkeypatch.setitem(sys.modules, 'CoolProp.CoolProp', None)
    with pytest.raises(t.SolverBackendUnavailableError, match='requires CoolProp'):
        if operation == 'gas':
            selected.z_factor(gas, state())
        elif operation == 'liquid':
            selected.liquid_density(gas, LiquidState(Q_(110, 'K'), Q_(100000, 'Pa')))
        else:
            selected.dew_point_calculator(gas, Q_(100000, 'Pa'), 'hydrocarbon')


@pytest.mark.parametrize('method', ['heos', 'gerg2008'])
@pytest.mark.parametrize('operation,failure', [('gas', 'phase'), ('liquid', 'phase'),
                                            ('liquid', 'props'), ('dew', 'props')])
def test_external_property_exceptions_keep_causal_diagnostics(monkeypatch, method, operation, failure):
    fake_coolprop(monkeypatch, phase='liquid' if operation == 'liquid' else 'gas', failure=failure)
    selected, gas = backend(method), GasComposition({'CH4': D(1)})
    with pytest.raises(t.SolverBackendError) as caught:
        if operation == 'gas':
            selected.z_factor(gas, state())
        elif operation == 'liquid':
            selected.liquid_density(gas, LiquidState(Q_(110, 'K'), Q_(100000, 'Pa')))
        else:
            selected.dew_point_calculator(gas, Q_(100000, 'Pa'), 'hydrocarbon')
    assert isinstance(caught.value.__cause__, RuntimeError)
    assert failure in str(caught.value).lower() or 'PropsSI' in str(caught.value)


@pytest.mark.parametrize('composition,kind,message', [
    ({'CH4': D(1)}, 'water', 'water dew point'),
    ({'CH4': D('.99'), 'H2O': D('.01')}, 'hydrocarbon', 'dry composition'),
    ({'CH4': D('.99'), 'CO2': D('.01')}, 'hydrocarbon', 'Acid-gas'),
    ({'CH4': D('.99'), 'H2S': D('.01')}, 'hydrocarbon', 'Acid-gas'),
])
def test_mixture_flash_cannot_claim_unidentified_condensation(composition, kind, message):
    with pytest.raises(ValueError, match=message):
        backend().dew_point_calculator(GasComposition(composition), Q_(100000, 'Pa'), kind)


@pytest.mark.parametrize('options,message', [
    ({'air_compressibility': D(1), 'measured_relative_density': D('.6')}, 'not both'),
    ({'air_compressibility': D(0)}, 'Air Z must be positive'),
    ({'measured_relative_density': D(0)}, 'Relative density must be positive'),
    ({'measured_relative_density': D(-1)}, 'Relative density must be positive'),
])
def test_wobbe_denominator_requires_one_positive_density_definition(options, message):
    with pytest.raises(ValueError, match=message):
        t.gas_properties(GasComposition({'CH4': D(1)}), state(), backend=backend('ideal'), **options)


def test_measured_relative_density_has_explicit_basis_and_independent_wobbe_oracle():
    result = t.gas_properties(GasComposition({'CH4': D(1)}), state(), backend=backend('ideal'),
                              measured_relative_density=D('.64'))
    assert result.relative_density == D('.64')
    assert result.relative_density_basis == 'measured at the declared metering state'
    assert result.gross_wobbe.magnitude == result.hhv.magnitude / D('.8')
    assert result.net_wobbe.magnitude == result.lhv.magnitude / D('.8')
