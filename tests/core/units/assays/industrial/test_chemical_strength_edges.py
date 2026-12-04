"""Hydrometer scale inverses, equivalence arithmetic and invalid chemical domains."""
from decimal import Decimal as D
import pytest
import pint
from commodex.core.units import Q_
from commodex.core.units.assays.industrial import chemicals as c


@pytest.mark.parametrize('unit,value,estimated',[
    ('degree_Baume_heavy',D(15),False),('degree_Baume_light',D(50),False),
    ('degree_Plato',D(10),True),('degree_Brix',D(20),True)])
@pytest.mark.parametrize('metadata',[False,True])
def test_chemical_strength_hydrometer_routes_are_inverses_and_record_approximation(unit,value,estimated,metadata):
    original=Q_(value,unit)
    result=c.convert_chemical_strength(original,'dimensionless',return_metadata=metadata)
    sg=result.quantity if metadata else result
    restored=c.convert_chemical_strength(sg,unit,return_metadata=metadata)
    quantity=restored.quantity if metadata else restored
    assert float(quantity.magnitude)==pytest.approx(float(value),abs=1e-7)
    if metadata:
        assert result.method==restored.method=='convert_chemical_strength:hydrometer'
        assert result.estimated==restored.estimated==estimated
        assert result.reference_conditions.parameters['ref_temp_c']==20


@pytest.mark.parametrize('source,target,expected',[('molarity','normality',D(4)),('normality','molarity',D(1))])
@pytest.mark.parametrize('metadata',[False,True])
def test_equivalent_concentration_routes_use_explicit_reaction_factor(source,target,expected,metadata):
    result=c.convert_chemical_strength(Q_(D(2),source),target,equivalence_factor=2,return_metadata=metadata)
    quantity=result.quantity if metadata else result
    assert quantity.magnitude==expected
    if metadata:
        assert result.method=='convert_chemical_strength:equivalence'
        assert result.reference_conditions.parameters['equivalence_factor']==2
        assert not result.estimated


@pytest.mark.parametrize('metadata',[False,True])
def test_equal_concentration_dimensions_use_exact_scaling(metadata):
    result=c.convert_chemical_strength(Q_(D(2),'molarity'),'mol/m^3',return_metadata=metadata)
    quantity=result.quantity if metadata else result
    assert abs(quantity.magnitude-D(2000)) < D('1e-12')
    if metadata: assert result.classification=='exact'


@pytest.mark.parametrize('function,quantity,factor,options,error',[
    (c.molarity_to_normality,Q_(1,'kg'),2,{},pint.DimensionalityError),
    (c.molarity_to_normality,Q_(-1,'molarity'),2,{},ValueError),
    (c.molarity_to_normality,-1,2,{},ValueError),
    (c.normality_to_molarity,Q_(1,'kg'),2,{},pint.DimensionalityError),
    (c.normality_to_molarity,Q_(-1,'normality'),2,{},ValueError),
    (c.normality_to_molarity,-1,2,{},ValueError),
    (c.normality_to_molarity,Q_(1,'normality'),2,{'target_unit':'kg'},pint.DimensionalityError),
    (c.normality_to_molarity,1,0,{},ValueError),
])
def test_concentration_helpers_reject_wrong_units_negative_values_and_invalid_reaction_factors(function,quantity,factor,options,error):
    with pytest.raises(error): function(quantity,factor,**options)


@pytest.mark.parametrize('function,value,expected',[
    (c.sg_to_baume_heavy,D('1.2'),D(25)),(c.baume_heavy_to_sg,D(25),D('1.2')),
    (c.sg_to_baume_light,D('.8'),D('47.5')),(c.baume_light_to_sg,D('47.5'),D('.8'))])
def test_named_baume_scales_obey_independent_custom_modulus_equations(function,value,expected):
    assert float(function(value,modulus=150))==pytest.approx(float(expected),rel=2e-14)


@pytest.mark.parametrize('function,value,options,error',[
    (c.sg_to_baume,1.2,{'modulus':'unknown','scale':'heavy'},ValueError),
    (c.sg_to_baume,1.2,{'modulus':10,'scale':'heavy'},ValueError),
    (c.sg_to_baume,1.2,{'scale':'unknown'},ValueError),
    (c.sg_to_baume,0,{'scale':'heavy'},ValueError),
    (c.sg_to_baume,Q_(1,'kg'),{'scale':'heavy'},pint.DimensionalityError),
    (c.baume_to_sg,10,{'scale':'unknown'},ValueError),
    (c.plato_to_sg,Q_(1,'kg'),{},pint.DimensionalityError),
    (c.brix_to_sg,Q_(1,'kg'),{},pint.DimensionalityError),
])
def test_hydrometer_helpers_fail_closed_outside_units_scale_and_modulus_contracts(function,value,options,error):
    with pytest.raises(error): function(value,**options)


def test_chemical_router_rejects_nonquantity_and_unrelated_dimensions():
    with pytest.raises(TypeError): c.convert_chemical_strength(1,'molarity')
    with pytest.raises(pint.DimensionalityError): c.convert_chemical_strength(Q_(1,'kg'),'m')


def test_icumsa_loader_rejects_unknown_schema_before_reading_calibration_points(tmp_path):
    path=tmp_path/'invalid-calibration.json'
    path.write_text('{"schema_version":999}',encoding='utf-8')
    with pytest.raises(ValueError,match='schema_version'):
        c._converters_chemical_load_icumsa_brix(path)
