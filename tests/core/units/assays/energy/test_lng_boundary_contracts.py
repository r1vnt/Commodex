"""LNG survey records reject ambiguous inputs and incompatible energy bases."""
from dataclasses import replace
from decimal import Decimal as D
import pytest
from commodex.core.units.registry import ureg
from commodex.core.units.composition import GasComposition
from commodex.core.units.reference_conditions import GasReferenceConditions
from commodex.core.units.thermodynamics import builtin_gas_backend
from commodex.core.units.assays.energy.petroleum import LiquidState
from commodex.core.units.assays.energy import lng

Q = ureg.Quantity


@pytest.fixture
def cargo():
    return lng.LNGCargo('synthetic cargo', GasComposition({'CH4': 1}),
                        LiquidState(Q(112, 'K'), Q(150000, 'Pa')),
                        measured_density=Q(450, 'kg/m^3'), density_source='synthetic measurement')


def test_cargo_specification_requires_typed_consistent_properties(cargo):
    backend = builtin_gas_backend('ideal', temperature_range=(Q(100, 'K'), Q(400, 'K')),
        pressure_range=(Q(10000, 'Pa'), Q(5000000, 'Pa')))
    for kwargs, error in (({'composition': None}, TypeError), ({'liquid_state': None}, TypeError),
        ({'measured_density': None, 'density_backend': object()}, TypeError),
        ({'measured_density': None, 'density_backend': backend, 'density_source': 'conflicting'}, ValueError),
        ({'composition': GasComposition({'CH4': D('.9'), 'H2O': D('.1')})}, ValueError),
        ({'calorific_values': object()}, TypeError),
        ({'composition': GasComposition({'N2': 1}), 'calorific_values': None}, ValueError)):
        with pytest.raises(error):
            replace(cargo, **kwargs)
    with pytest.raises(TypeError):
        lng.LNGInventory(None, Q(1, 'm^3'))
    with pytest.raises(TypeError):
        lng._converters_gas_geometric_volume(1, GasReferenceConditions.from_standard('iso15'))
    reference = GasReferenceConditions.from_standard('iso15', combustion_reference_temperature=Q(300, 'K'))
    with pytest.raises(ValueError, match='temperatures differ'):
        lng.composition_gas_energy(Q(1, 'm^3'), cargo.composition, reference, backend=backend, basis='hhv')


def test_transfer_record_domains_and_negative_net_energy(cargo):
    opening = lng.LNGInventory(cargo, Q(1, 'm^3'))
    closing = lng.LNGInventory(cargo, Q(2, 'm^3'))
    adjustment = lng.LNGTransferAdjustment('debit', Q(1, 'MJ'), 'hhv', 'debit', 'synthetic fixture', Q(288.15, 'K'))
    with pytest.raises(ValueError):
        replace(adjustment, direction='unknown')
    args = dict(opening=opening, closing=closing, direction='loading', basis='hhv', adjustments=())
    changed_values = replace(cargo.calorific_values, combustion_temperature=Q(300, 'K'))
    different = lng.LNGInventory(replace(cargo, calorific_values=changed_values), Q(2, 'm^3'))
    for kwargs, error in (({'direction': 'unknown'}, ValueError), ({'opening': None}, TypeError),
        ({'closing': None}, TypeError), ({'closing': different}, ValueError),
        ({'adjustments': (object(),)}, TypeError),
        ({'adjustments': (replace(adjustment, energy=Q(1e12, 'MJ')), )}, ValueError)):
        with pytest.raises(error):
            lng.calculate_lng_transfer(**(args | kwargs))
