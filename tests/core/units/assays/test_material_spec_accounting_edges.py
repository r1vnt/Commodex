"""Composable specifications preserve water, contained material and processing mass."""
from dataclasses import replace
from decimal import Decimal as D
import pytest
from commodex.core.units import Q_, HeatContentAssay
from commodex.core.units.assays.base import MaterialSpec, MaterialSpecification
from commodex.core.units.composition import MaterialProperties, MaterialComposition, ElementComposition
from commodex.core.units.processing import ProcessingSpecification
from commodex.core.units.exceptions import MissingAssayError, IncompatibleAnalyticalBasisError


def composed():
    return MaterialSpec('copper feed',
        properties=MaterialProperties(density=Q_(D(1000),'kg/m^3'),moisture=D('.1'),purity=D('.8')),
        composition=MaterialComposition({'Cu':D('.5')},moisture_fraction=D('.1')),
        processing=ProcessingSpecification('ore',{'metal':D('.5'),'tailings':D('.4')},
                                           recovery_rates={'metal':D('.8')},process_losses={'loss':D('.1')}))


def physical(**changes):
    fields=dict(name='measured concentrate',density=Q_(D(1000),'kg/m^3'),moisture_fraction=D('.1'),
        composition=ElementComposition({'Cu':D('.5')}),recovery_fractions={'Cu':D('.8')},
        payable_fractions={'Cu':D('.9')})
    fields.update(changes)
    return MaterialSpecification(**fields)


def test_composed_specification_delegates_to_independent_physical_and_processing_oracles():
    model=composed()
    assert model.volume_to_mass(Q_(D(2),'m^3')).magnitude==2000
    assert model.mass_to_volume(Q_(D(2000),'kg')).magnitude==2
    assert model.gross_to_pure(Q_(D(10),'kg')).magnitude==8
    assert model.pure_to_gross(Q_(D(8),'kg')).magnitude==10
    assert model.wet_to_dry(Q_(D(10),'wmt')).magnitude==9
    assert model.dry_to_wet(Q_(D(9),'dmt')).magnitude==10
    assert model.contained_mass(Q_(D(10),'dmt'),'Cu').magnitude==5
    assert model.required_mass_for_contained(Q_(D(5),'contained_metal_tonne'),'Cu').magnitude==10
    assert model.input_to_output(Q_(D(100),'kg'),'metal').magnitude==40
    assert model.output_to_input(Q_(D(40),'kg'),'metal').magnitude==100
    assert float(model.normalize_price(Q_(D(100),'USD/kg'),'USD/m^3').magnitude)==pytest.approx(100000)
    assert model.as_context().name=='material_copper_feed'


def test_composed_specs_synchronize_moisture_and_blend_all_available_components():
    original=composed()
    from_comp=replace(original,properties=replace(original.properties,moisture=None))
    assert from_comp.properties.moisture==D('.1')
    from_props=replace(original,composition=replace(original.composition,moisture_fraction=None))
    assert from_props.composition.moisture_fraction==D('.1')
    blended=original.blend_with(original,self_mass_fraction=D('.25'),blend_name='declared blend')
    assert blended.name=='declared blend'
    assert blended.composition==original.composition
    assert blended.processing.output_yields==original.processing.output_yields
    missing=MaterialSpec('bare')
    assert missing.blend_with(missing,self_mass_fraction=D('.5')).composition is None
    assert missing.blend_with(missing,self_mass_fraction=D('.5')).processing is None
    assert replace(original,composition=None).wet_to_dry(Q_(D(10),'wmt')).magnitude==9
    assert replace(original,composition=None).dry_to_wet(Q_(D(9),'dmt')).magnitude==10


@pytest.mark.parametrize('changes,error',[({'properties':object()},TypeError),({'composition':object()},TypeError),
    ({'processing':object()},TypeError),({'properties':MaterialProperties(moisture=D('.2'))},ValueError)])
def test_composed_spec_rejects_incompatible_metadata(changes,error):
    with pytest.raises(error): replace(composed(),**changes)


def test_missing_composed_components_and_bad_blend_inputs_are_explicit_errors():
    model=MaterialSpec('bare')
    for method,args in ((model.contained_mass,(Q_(1,'kg'),'Cu')),
        (model.required_mass_for_contained,(Q_(1,'kg'),'Cu')),
        (model.input_to_output,(Q_(1,'kg'),'metal')),(model.output_to_input,(Q_(1,'kg'),'metal'))):
        with pytest.raises(ValueError): method(*args)
    with pytest.raises(TypeError): model.blend_with(object(),self_mass_fraction=D('.5'))


def test_received_feed_recovery_and_inverse_obey_water_and_element_balances():
    model=physical()
    wet=Q_(D(100),'kg')
    assert model.contained_mass(wet,component='Cu',mass_basis='received').magnitude==45
    assert model.recovered_mass(wet,component='Cu',mass_basis='received').magnitude==36
    payable=model.payable_mass(wet,component='Cu',mass_basis='received')
    assert payable.magnitude==D('32.4')
    assert model.feed_required(payable,component='Cu',stage='payable',mass_basis='received').magnitude==100
    assert abs(model.feed_required(payable,component='Cu',stage='payable',mass_basis='dry').magnitude-D(90)) < D('1e-22')
    assert model.mass_at_moisture(wet,D('.25')).magnitude==120
    assert model.dry_to_wet_mass(Q_(D(90),'kg')).magnitude==100
    with pytest.raises(IncompatibleAnalyticalBasisError): model._dry_feed(wet,'unknown')
    with pytest.raises(IncompatibleAnalyticalBasisError): model.feed_required(payable,component='Cu',stage='payable',mass_basis='unknown')


def test_absent_physical_measurements_do_not_create_conversions():
    model=MaterialSpecification(name='unmeasured')
    for method,args in ((model.wet_to_dry_mass,(Q_(1,'kg'),)),(model.dry_to_wet_mass,(Q_(1,'kg'),)),
        (model.mass_at_moisture,(Q_(1,'kg'),D('.2'))),(model.volume_to_mass,(Q_(1,'m^3'),)),
        (model.mass_to_volume,(Q_(1,'kg'),)),(model.as_heat_content,())):
        with pytest.raises(MissingAssayError): method(*args)
    with pytest.raises(MissingAssayError): model.recovery_engine


def test_measured_heat_adapter_preserves_original_and_fills_density_only_when_missing():
    model=physical()
    supplied=model.as_heat_content(gcv=Q_(D(20),'MJ/kg'),ncv=Q_(D(18),'MJ/kg'))
    assert supplied.density==model.density
    heat=HeatContentAssay(gcv=Q_(D(20),'MJ/kg'),ncv=Q_(D(18),'MJ/kg'))
    adapted=physical(heat_content=heat).as_heat_content(name='adapted sample')
    assert heat.density is None and adapted.density==model.density and adapted.name=='adapted sample'


@pytest.mark.parametrize('changes,error',[({'composition':object()},TypeError),({'heat_content':object()},TypeError),
    ({'density':Q_(0,'kg/m^3')},ValueError),({'name':''},ValueError)])
def test_physical_specification_rejects_invalid_measurements_and_types(changes,error):
    with pytest.raises(error): physical(**changes)
