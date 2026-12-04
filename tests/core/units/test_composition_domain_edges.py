"""Composition closure, normalization, physical bounds and defensive adapter errors."""
from decimal import Decimal as D
from array import array
import pint
import pytest
from commodex.core.units import Q_, composition as c, validation as v
from commodex.core.units.analytical_basis import quality_spec_from_assay
from commodex.core.units.assays.agriculture.softs import SoftsAssay


@pytest.mark.parametrize('constructor,mapping,options,error', [
    (c.ElementComposition,{}, {},ValueError),(c.ElementComposition,[],{},ValueError),
    (c.ElementComposition,{'Cu':1},{'normalize':1},TypeError),
    (c.ElementComposition,{'Cu':0},{'normalize':True},ValueError),
    (c.GasComposition,{}, {},ValueError),(c.GasComposition,[],{},ValueError),
    (c.GasComposition,{'CH4':1},{'normalize':1},TypeError),
    (c.GasComposition,{'CH4':0},{'normalize':True},ValueError),
])
def test_composition_normalization_requires_positive_totals_and_boolean_policy(constructor,mapping,options,error):
    with pytest.raises(error): constructor(mapping,**options)


def test_missing_assayed_elements_and_nonexistent_dry_gas_are_explicit_errors():
    with pytest.raises(ValueError): c.StoichiometricCompound('NaCl').element_fraction('Cu')
    with pytest.raises(ValueError): c.ElementComposition({'Cu':D('.5')}).fraction('Zn')
    with pytest.raises(ValueError): c.GasComposition({'H2O':D(1)}).dry()
    with pytest.raises(TypeError): c.GasComposition({'CH4':D(1)}).blend(object(),self_mole_fraction=D('.5'))
    with pytest.raises(ValueError):
        c.GasCalorificValues(Q_(D(10),'MJ/kg'),Q_(D(11),'MJ/kg'),Q_(D(15),'degC'),'laboratory')


@pytest.mark.parametrize('value',[D('NaN'),D('Infinity'),D('-Infinity')])
def test_material_numeric_helper_refuses_nonfinite_decimal_values(value):
    with pytest.raises(ValueError): c._materials_to_decimal(value,'measured value')


@pytest.mark.parametrize('value',[None,1,'',' '])
def test_composition_identifiers_require_nonempty_text(value):
    with pytest.raises(ValueError): c._materials_clean_name(value,'component')


def test_material_quantity_helpers_check_units_types_and_zero_organic_fraction():
    with pytest.raises(TypeError): c._materials_validate_positive_quantity(1,(Q_(1,'kg/m^3').dimensionality,),'density')
    with pytest.raises(pint.DimensionalityError):
        c._materials_validate_positive_quantity(Q_(1,'kg'),(Q_(1,'kg/m^3').dimensionality,),'density')
    with pytest.raises(ValueError): c.CompositionBasis(1)
    # All mass consists of water and ash: an organic dry ash-free basis is undefined.
    exhausted=c.MaterialComposition({},basis='AR',moisture_fraction=D('.5'),ash_fraction=D('.5'))
    with pytest.raises(ValueError,match='ash'): exhausted._dry_ash_fraction()
    with pytest.raises(ValueError,match='ash'): exhausted.to_basis('DAF')
    assert c.MaterialComposition({},moisture_fraction=D('.2')).dry_mass_fraction==D('.8')


def test_properties_price_scaling_and_explicit_source_moisture():
    model=c.MaterialProperties(moisture=D('.2'))
    assert model.mass_at_moisture(Q_(D(10),'kg'),target_moisture=D('.5')).magnitude==16
    assert model.normalize_price(Q_(D(1),'USD/kg'),'USD/metric_ton').magnitude==1000
    with pytest.raises(TypeError): model.blend_with(object(),self_mass_fraction=D('.5'))


def test_quality_adapter_rejects_a_corrupted_commodity_identity():
    # Simulate metadata corruption after constructor validation; do not invent a cotton assay.
    damaged=SoftsAssay.__new__(SoftsAssay)
    object.__setattr__(damaged,'commodity','unknown')
    with pytest.raises(TypeError,match='No agricultural quality adapter'):
        quality_spec_from_assay(damaged)


@pytest.mark.parametrize('value,expected',[(None,False),(False,False),([1,2],False),([1,-2],True),
    (array('d',[1,2]),False),(array('d',[1,-2]),True),([[1],[2]],False)])
def test_negative_magnitude_scan_checks_containers_and_preserves_non_numeric_sentinels(value,expected):
    assert v._has_negative_magnitude(value) is expected
