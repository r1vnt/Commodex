"""Processing balances, explicit loss boundaries and energy-process contracts."""
import commodex.core.units.processing as _domain_processing
from dataclasses import replace
from decimal import Decimal as D
import pytest
import commodex.core.units as u
from commodex.core.units import processing as p


def process():
    return _domain_processing.ProcessingSpecification('feed',{'oil':D('.4'),'meal':D('.5')},{'oil':D('.8')},{'waste':D('.1')})


@pytest.mark.parametrize('changes,error', [
    ({'output_yields':[]},TypeError),({'recovery_rates':[]},TypeError),({'process_losses':[]},TypeError),
    ({'output_yields':{'oil':D('.1'),' oil ':D('.1')}},ValueError),
    ({'recovery_rates':{'oil':D('.1'),' oil ':D('.1')}},ValueError),
    ({'process_losses':{'loss':D('.1'),' loss ':D('.1')}},ValueError),
    ({'output_yields':{'oil':D(1)}},ValueError),
])
def test_processing_specs_validate_shape_duplicate_keys_and_feed_balance(changes,error):
    with pytest.raises(error): replace(process(),**changes)


def test_processing_outputs_recovery_and_price_margin_have_independent_oracles():
    model = process()
    assert model.total_output_yield == D('.9') and model.total_process_loss == D('.1')
    assert model.unaccounted_mass_fraction == 0
    outputs = model.all_outputs(u.Q_(D(100),'kg'))
    assert outputs['oil'].magnitude == 32 and outputs['meal'].magnitude == 50
    assert model.input_to_output(u.Q_(D(100),'kg'),'oil',apply_recovery=False).magnitude == 40
    assert model.output_to_input(outputs['oil'],'oil').magnitude == 100
    assert hash(model) == hash(process())
    prices = {'oil':u.Q_(D(100),'USD/mt'),'meal':u.Q_(D(200),'USD/mt')}
    assert model.gross_processing_worth(prices).magnitude == 132
    assert model.processing_margin(u.Q_(D(90),'USD/mt'),prices).magnitude == 42
    assert model.processing_margin(u.Q_(D(90),'USD/mt'),prices,processing_cost=u.Q_(D(2),'USD/mt')).magnitude == 40
    composition = u.MaterialComposition(components={'oil':D('.4')})
    recovered = model.recovered_component_mass(u.Q_(D(100),'kg'),composition,'oil',target_unit='kg')
    assert recovered.magnitude == 32
    with pytest.raises(KeyError): model.effective_yield('missing')
    with pytest.raises(KeyError): model.recovered_component_mass(u.Q_(1,'kg'),composition,'missing')
    with pytest.raises(ValueError): replace(model,output_yields={'oil':D(0)}).output_to_input(u.Q_(1,'kg'),'oil')
    with pytest.raises(ValueError): replace(model,output_yields={}).gross_processing_worth({})
    with pytest.raises(ValueError): model.gross_processing_worth(prices,target_unit='USD/m^3')
    with pytest.raises(KeyError): model.gross_processing_worth({})
    with pytest.raises(TypeError): model.blend_with(None,self_input_fraction=.5)
    # Non-product recovery factors and zero-yield co-products retain explicit
    # recovery metadata without inventing positive recovered production.
    zero = _domain_processing.ProcessingSpecification('other',{'oil':D(0)},{'oil':D('.5'),'trace':D('.2')})
    blend = zero.blend_with(zero,self_input_fraction=D('.5'))
    assert blend.effective_yield('oil') == 0 and blend.recovery_rates['trace'] == D('.2')


def test_storage_capacity_and_explicit_hold_loss_requirements():
    model = p.EnergyStorageSpecification(name='battery',charge_efficiency=u.Q_(D('.9'),''),discharge_efficiency=D('.8'),capacity=u.Q_(D(5),'MWh'))
    with pytest.raises(ValueError): replace(model,charge_efficiency=0)
    with pytest.raises(ValueError): model.stored_energy(u.Q_(D(6),'MWh'))
    with pytest.raises(ValueError): model.output_energy(u.Q_(1,'MWh'),duration=u.Q_(1,'hour'))
    with pytest.raises(ValueError): replace(model,standing_loss_fraction_per_hour=D('.1')).output_energy(u.Q_(1,'MWh'))
    assert model.output_energy(u.Q_(D(1),'MWh'),duration=u.Q_(0,'hour')).magnitude == D('.72')
    assert replace(model,standing_loss_fraction_per_hour=D('.1')).output_energy(u.Q_(D(1),'MWh'),duration=u.Q_(2,'hour')).magnitude == D('.5832')


def test_energy_and_parasitic_domain_validation():
    with pytest.raises(TypeError): p.net_generation(1,parasitic_fraction=.1)
    with pytest.raises(ValueError): p.net_generation(u.Q_(-1,'MWh'),parasitic_fraction=.1)
    with pytest.raises(ValueError): p.net_generation(u.Q_(1,'kg'),parasitic_fraction=.1)
    for options in ({},{'parasitic_fraction':.1,'parasitic_load':u.Q_(1,'MWh')},{'parasitic_fraction':2},{'parasitic_load':u.Q_(2,'MWh_e')}):
        with pytest.raises(ValueError): p.net_generation(u.Q_(1,'MWh_e'),**options)
    with pytest.raises(ValueError): p.gross_generation(u.Q_(1,'MWh_e'))
    with pytest.raises(ValueError): p.gross_generation(u.Q_(1,'MWh_e'),parasitic_fraction=1)
    with pytest.raises(ValueError): _domain_processing.CHPSpecification(.6,.5,'lhv')
    chp = _domain_processing.CHPSpecification(.3,.4,'lhv')
    with pytest.raises(ValueError): chp.outputs(u.Q_(1,'MWh_th'),fuel_basis='hhv')
    with pytest.raises(ValueError): chp.outputs(u.Q_(0,'MWh_th'),fuel_basis='lhv')
    with pytest.raises(ValueError): _domain_processing.HeatPumpSpecification(0)


def hydrogen_heat():
    return u.HeatContentAssay(gcv=u.Q_(D(142),'MJ/kg'),ncv=u.Q_(D(120),'MJ/kg'))


def test_electrolysis_mass_and_total_energy_boundaries():
    model = _domain_processing.ElectrolysisSpecification(u.Q_(D(50),'kWh_e/kg'),'test system',u.Q_(D(5),'kWh_th/kg'))
    assert model.hydrogen_output(u.Q_(D(1),'MWh_e')).to('kg').magnitude == 20
    assert model.electricity_required(u.Q_(D(20),'kg')).to('MWh_e').magnitude == 1
    assert abs(model.efficiency(hydrogen_heat_content=hydrogen_heat(),basis='lhv',include_heat_input=True) - D(120)/D('3.6')/55) < D('1e-15')
    with pytest.raises(ValueError): replace(model,electricity_per_kg_h2=u.Q_(0,'kWh/kg'))
    with pytest.raises(TypeError): model.electricity_required(1)
    for quantity in (u.Q_(-1,'kg'),u.Q_(1,'m^3')):
        with pytest.raises(ValueError): model.electricity_required(quantity)
    with pytest.raises(ValueError): replace(model,additional_heat_per_kg_h2=None).efficiency(hydrogen_heat_content=hydrogen_heat(),basis='lhv',include_heat_input=True)
    with pytest.raises(TypeError): model.efficiency(hydrogen_heat_content=None,basis='lhv')
    recovered = replace(hydrogen_heat(),energy_role='recovered_hydrogen')
    with pytest.raises(TypeError): model.efficiency(hydrogen_heat_content=recovered,basis='lhv')
    for changes,error in [({'hydrogen_heat_content':None},TypeError),({'carrier_heat_content':1},TypeError),
                          ({'hydrogen_heat_content':recovered},ValueError),({'carrier_heat_content':recovered},ValueError)]:
        arguments = {'hydrogen_mass_fraction':.2,'recovery_fraction':.8,'hydrogen_heat_content':hydrogen_heat(),
                     'cracking_energy_per_kg_carrier':u.Q_(1,'MJ/kg'),**changes}
        with pytest.raises(error): _domain_processing.HydrogenCrackingSpecification(**arguments)


def test_loss_chains_are_sequential_and_require_named_distinct_stages():
    stages = [p.EnergyLoss('transport',D('.1')),p.EnergyLoss('storage',D('.2'))]
    result = p.apply_energy_losses(u.Q_(D(100),'MWh_th'),stages)
    assert result.delivered_energy.magnitude == 72
    assert [loss.magnitude for name,loss in result.stage_losses] == [10,18]
    assert p.energy_before_losses(result.delivered_energy,stages).magnitude == 100
    with pytest.raises(TypeError): p.apply_energy_losses(u.Q_(1,'MWh'),[.1])
    with pytest.raises(ValueError): p.apply_energy_losses(u.Q_(1,'MWh'),[stages[0],stages[0]])
    with pytest.raises(ValueError): p.energy_before_losses(u.Q_(1,'MWh'),[p.EnergyLoss('all',1)])


def test_generation_rejects_untyped_or_nonenergy_endpoints_and_fx_shortcuts():
    generation = _domain_processing.GenerationProcess(efficiency=D('.4'))
    with pytest.raises(ValueError): _domain_processing.GenerationProcess(efficiency=.4,output_basis='unknown')
    with pytest.raises(TypeError): generation.convert(1,'MWh_e')
    for quantity,target in [(u.Q_(1,'MWh'),'MWh'),(u.Q_(1,'kg'),'MWh_e'),
                            (u.Q_(1,'USD/MWh_th'),'EUR/MWh_e'),(u.Q_(1,'USD/kg'),'USD/MWh_e')]:
        with pytest.raises(ValueError): generation.convert(quantity,target)
